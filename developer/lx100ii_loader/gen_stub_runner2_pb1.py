#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_stub_runner2_pb1.py -- v9: v8 + cache maintenance before the jump.

The loader copies the body of a:\\NOVA.BIN to 0x84B67000, checks the sum,
and only on SUCCESS restores the call state of the hook (args r0-r3,
SP, [sp]/[sp+4], r4-r7) and jumps to 0x84B67000 instead of the fs_open service.
The failure paths keep the direct tail call to 0x8411E0FC: an unchecked
payload is never run.

v9 fixes the cause of the boot loop seen with v8: the copied code had
just been written by the CPU, so it was still in the data cache while
instruction fetch reads memory (0xFF -> invalid instruction -> fault ->
reset loop). Before the jump, the firmware's own two routines are
called:
    CACHE_CLEAN  = 0x842D0340  (r0 = start, r1 = length) clean+invalidate D
    CACHE_ICACHE = 0x842D0568  (no argument) invalidate I-cache + BPIALL
They are ARM code (even addresses): called by blx.

Contract of the payload (unchanged): it receives exactly the state of a
postboot2 site (r0-r3 = arguments of fs_open, SP of the site, [sp]/[sp+4], r4-r7) and
must hand back with `b.w 0x8411E0FC`, keeping r0-r3, SP and r4-r7.

Same as v7d5 (destination 0x84B67000, ceiling 0x48000), plus the jump.

Usage: python gen_stub_runner2_pb1.py
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import capstone  # noqa: E402
import gen_stub_copier_pb1 as _base  # noqa: E402

from gen_stub_copier_pb1 import (  # noqa: E402,F401
    STUB_BASE, STUB_ADDR_END, EXIT_TARGET, FILE_OBJ,
    FS_OPEN, FS_READ, FS_CLOSE, MEDIA_BUF, CHUNK, MAGIC, VERSION, PATH,
    V_OK, V_HDR, V_SUMS, V_READ, V_COPY, V_CAP, V_BUSY,
    MARKER, ONESHOT, ATTEMPTS, LAST_OPEN, LAST_READ, SITEL, MAX_ATTEMPTS,
    J_STAGE, J_OPENRET, J_RDHDR, J_HDRMAGIC, J_HDRVER, J_HDRLEN, J_HDRSUM,
    J_CHUNKS, J_RDTOTAL, J_SUMSRC, J_SUMDST, J_LASTREAD, J_LASTREQ,
    J_CLOSERET, J_DSTEND,
)

DST_BASE = 0x84B67000
PAYLOAD_ENTRY = DST_BASE
CACHE_CLEAN = 0x842D0340
CACHE_ICACHE = 0x842D0568
MAX_LEN = 0x48000
OUT_NAME = "stub_runner2_pb1.bin"


def build():
    old = (_base.DST_BASE, _base.MAX_LEN, _base.PAYLOAD_ENTRY,
           _base.CACHE_CLEAN, _base.CACHE_ICACHE)
    _base.DST_BASE = DST_BASE
    _base.MAX_LEN = MAX_LEN
    _base.PAYLOAD_ENTRY = PAYLOAD_ENTRY
    _base.CACHE_CLEAN = CACHE_CLEAN
    _base.CACHE_ICACHE = CACHE_ICACHE
    try:
        return _base.build()
    finally:
        (_base.DST_BASE, _base.MAX_LEN, _base.PAYLOAD_ENTRY,
         _base.CACHE_CLEAN, _base.CACHE_ICACHE) = old


def code_insns(blob, ranges):
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    out = []
    cur = 0
    for s, e in ranges + [(STUB_BASE + len(blob), STUB_BASE + len(blob))]:
        a0 = s - STUB_BASE
        if a0 > cur:
            out.extend(md.disasm(blob[cur:a0], STUB_BASE + cur))
        cur = e - STUB_BASE
    return out


def main() -> int:
    blob, ranges, labels = build()
    out = HERE / OUT_NAME
    out.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    (HERE / OUT_NAME.replace(".bin", ".sha256")).write_text(sha + "\n",
                                                           encoding="ascii")
    print(f"{OUT_NAME}: {len(blob)} bytes, sha256 {sha}")
    print(f"  base {STUB_BASE:#x} .. {STUB_BASE + len(blob):#x} "
          f"(postboot1 margin: {STUB_ADDR_END - STUB_BASE - len(blob):#x} bytes)")
    print(f"  destination / entry of the payload: {DST_BASE:#x}")

    ok = True
    insns = code_insns(blob, ranges)
    for nm, tgt in (("fs_open (failures)", EXIT_TARGET),
                    ("payload (success)", PAYLOAD_ENTRY)):
        n = [i for i in insns if i.mnemonic == "b.w"
             and int(i.op_str.lstrip("#"), 16) == tgt]
        print(f"  tail-call b.w -> {tgt:#x} ({nm}) : "
              f"{'PASS' if len(n) == 1 else 'FAIL'} ({len(n)})")
        ok &= len(n) == 1

    blx = [i for i in insns if i.mnemonic in ("blx", "bx")]
    print(f"  {len(blx)} blx/bx, all on r5: "
          f"{'PASS' if all(i.op_str == 'r5' for i in blx) else 'FAIL'}")
    ok &= all(i.op_str == "r5" for i in blx)


    words = [int.from_bytes(blob[i:i + 4], "little")
             for i in range(0, len(blob) - 3, 4)]
    print(f"  literal {DST_BASE:#x} (destination) present "
          f"{words.count(DST_BASE)} times (>=1 expected): "
          f"{'PASS' if words.count(DST_BASE) >= 1 else 'FAIL'}")
    ok &= words.count(DST_BASE) >= 1
    print(f"  ceiling {MAX_LEN:#x} present: "
          f"{'PASS' if words.count(MAX_LEN) == 1 else 'FAIL'}")
    ok &= words.count(MAX_LEN) == 1
    inside = DST_BASE + MAX_LEN <= STUB_ADDR_END
    print(f"  destination + ceiling <= {STUB_ADDR_END:#x} : "
          f"{'PASS' if inside else 'FAIL'}")
    ok &= inside

    # both cache routines must be in the pool (even addresses)
    for nm, v in (("CACHE_CLEAN", CACHE_CLEAN), ("CACHE_ICACHE", CACHE_ICACHE)):
        n = words.count(v)
        even = v % 2 == 0
        print(f"  literal {nm} ({v:#x}) present {n} times, address "
              f"{'even (ARM)' if even else 'IMPAIRE'} : "
              f"{'PASS' if n == 1 and even else 'FAIL'}")
        ok &= n == 1 and even
    check_arm = 0x842D0340 <= CACHE_CLEAN < 0x84790000
    check_arm &= 0x842D0340 <= CACHE_ICACHE < 0x84790000
    print(f"  routines inside program (0x83E30000..0x84790000): "
          f"{'PASS' if check_arm else 'FAIL'}")
    ok &= check_arm

    # the jump to the payload must be reachable ONLY after success:
    # the RUN label is right before the b.w to the payload, and the only
    # branch to it is `b.eq RUN` on the verdict.
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    prep = labels["SUCCESS_PREP"]
    to_prep = [i for i in insns if i.mnemonic in ("beq.w", "beq")
               and int(i.op_str.lstrip("#"), 16) == prep]
    print(f"  SUCCESS_PREP targeted by a single b.eq (verdict): "
          f"{'PASS' if len(to_prep) == 1 else 'FAIL'} ({len(to_prep)})")
    ok &= len(to_prep) == 1
    run = labels["RUN"]
    to_run = [i for i in insns if i.mnemonic.startswith("b")
              and i.op_str.startswith("#")
              and int(i.op_str.lstrip("#"), 16) == run]
    print(f"  RUN reached by unconditional jumps only: "
          f"{'PASS' if len(to_run) == 1 and to_run[0].mnemonic == 'b.w' else 'FAIL'}"
          f" ({len(to_run)})")
    ok &= len(to_run) == 1 and to_run[0].mnemonic == "b.w"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
