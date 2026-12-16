#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_stub_copier_pb1.py -- v7a (0x01D0): COPIER without the jump.

Purpose
-------
v6 (0x01B0) proved that the blob can open a:\\TEST.BIN and read its
bytes into a buffer of the media zone (0x1DA00000). v7a goes one step
further, still WITHOUT running any code from the card:

  1. one-shot guard (0x8463DF04 == 1 -> leave at once);
  2. open a:\\NOVA.BIN (low-level fs_open 0x8408C01C);
  3. read a first block (0x4000 bytes) into 0x1DA00000; the 16-byte header
     is checked there: magic "NOVA", version 1, length (multiple
     of 4, <= 0x80000), declared sum;
  4. loop: each block read into 0x1DA00000 is copied word by word to
     0x84700000 (.data cave, found to be 0xFF), the sum of the source words is
     added up on the way; partial reads are accepted; ends on a read
     error or count == 0 -> short read;
  5. fs_close, then checks: source sum == declared sum, otherwise
     0xAAA0B003; sum read back from the DESTINATION == source sum, otherwise
     0xAAA0B005 (bad copy);
  6. verdict 0x55555555 if everything matches;
  7. exit: usual contract of the hook (r0-r3, r4-r7, SP, lr restored,
     tail call b.w 0x8411E0FC). NO jump to the destination.

Details that matter
-------------------
* fs_read may return a PARTIAL count (multiple of 4): what was received is
  copied, then more is requested. A count of 0 or not a multiple of 4 before
  the declared end = short read (0xAAA0B004, final).
* A return value > requested length (0x4000, 16 KB) is a positive ERROR
  CODE from inside fs_read (0xA401, 0xA407, 0xB001, 0x8000000B...):
  logged at 0x8463DF10, file closed, one-shot flag back to 0,
  new attempt at the next call (like v6). Ceiling of 0x1000 attempts
  -> 0xAAA0B00F. Why 16 KB and not 64 KB: with a request of 0x10000,
  code 0xA407 (41991) would be SMALLER than the request and would
  pass for a valid count (bug caught by the v7a harness).
* Open refused: same retry logic, without fs_close (object
  never opened).
* Final failure (header, sum, short read, copy): the flag stays
  at 1 (no new attempt: the card's content is at fault).
* Stack: push {r0-r3} + push {r4-r7, lr} + sub sp,#4 -> 8-byte alignment for
  the blx, SP given back exactly as it was on entry.

Log (0x8463DF20..0x8463DF5F), besides the v6 addresses:
  +0x00 J_STAGE   0 = start, 1 = opened, 2 = header ok, 3 = copied,
                  4 = checked
  +0x04 J_OPENRET last return of fs_open (0 = success)
  +0x08 J_RDHDR   count of the first fs_read (header + start of the body)
  +0x0C J_HDRMAGIC first word read (must be 0x41564F4E "NOVA")
  +0x10 J_HDRVER  second word read (must be 1)
  +0x14 J_HDRLEN  declared length (body, bytes)
  +0x18 J_HDRSUM  declared sum
  +0x1C J_CHUNKS  number of blocks copied
  +0x20 J_RDTOTAL body bytes copied
  +0x24 J_SUMSRC  sum of the source words (computed while copying)
  +0x28 J_SUMDST  sum of the words read back from 0x84700000
  +0x2C J_LASTREAD last return of fs_read
  +0x30 J_LASTREQ requested length (0x4000)
  +0x34 J_CLOSERET last return of fs_close
  +0x38 J_DSTEND  end pointer written (0x84700000 + length expected)

Verdicts (0x8463DF00):
  0x55555555 success (copy matches)
  0xAAA0B002 invalid header (magic / version / length)
  0xAAA0B003 source sum != declared sum
  0xAAA0B004 short or unaligned read
  0xAAA0B005 bad copy (destination sum != source sum)
  0xAAA0B00F too many attempts
  0x11111111 attempt running (or failed, will be retried)

Usage: python gen_stub_copier_pb1.py
"""
from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import capstone  # noqa: E402
from gx9_loader_blob import Asm  # noqa: E402
import gx9_loader_blob as _glb  # noqa: E402

if not hasattr(_glb, "_rn_lo"):
    _glb._rn_lo = _glb._rm_lo

# --- package parameters ----------------------------------------------------
STUB_BASE   = 0x84B66000       # 0xFF filling of postboot1 (offset 0x3D6000)
STUB_ADDR_END = 0x84BD0000     # end of the postboot1 component
EXIT_TARGET = 0x8411E0FC       # fs_open service called by the postboot2 sites
FILE_OBJ    = 0x8463DE40       # fs_file object (.data cave, outside the blob)

FS_OPEN  = 0x8408C01C
FS_READ  = 0x8408C1DA
FS_CLOSE = 0x8408C1B0

MEDIA_BUF = 0x1DA00000         # media buffer proven by v5/v6
DST_BASE  = 0x84700000         # destination (.data cave, 0xFF in flash)
# 16 KB per fs_read. Why not 64 KB: the positive error codes from
# inside fs_read go up to 0xA4xx / 0xB0xx; with a request of 0x10000
# a code such as 0xA407 (41991) would be SMALLER than the request and
# pass for a valid count. With 0x4000 (16384), any return value
# above the request is certainly an error code (the smallest
# known code, 0xA401 = 41985, stays above).
CHUNK     = 0x4000             # 16 KB per fs_read (see above)
MAX_LEN   = 0x80000            # 512 KB: ceiling of the loader
MAGIC     = 0x41564F4E         # "NOVA" (LE)
VERSION   = 1
PATH      = "a:\\NOVA.BIN"

# --- verdicts ---------------------------------------------------------------
V_OK    = 0x55555555
V_HDR   = 0xAAA0B002
V_SUMS  = 0xAAA0B003
V_READ  = 0xAAA0B004
V_COPY  = 0xAAA0B005
V_CAP   = 0xAAA0B00F
V_BUSY  = 0x11111111

# --- addresses shared with v4/v6 (same dump tools) -------------------------
MARKER     = 0x8463DF00
ONESHOT    = 0x8463DF04
ATTEMPTS   = 0x8463DF08
LAST_OPEN  = 0x8463DF0C
LAST_READ  = 0x8463DF10
SITEL      = 0x8463DF14
MAX_ATTEMPTS = 0x1000

# --- v7 log -----------------------------------------------------------------
J_STAGE    = 0x8463DF20
J_OPENRET  = 0x8463DF24
J_RDHDR    = 0x8463DF28
J_HDRMAGIC = 0x8463DF2C
J_HDRVER   = 0x8463DF30
J_HDRLEN   = 0x8463DF34
J_HDRSUM   = 0x8463DF38
J_CHUNKS   = 0x8463DF3C
J_RDTOTAL  = 0x8463DF40
J_SUMSRC   = 0x8463DF44
J_SUMDST   = 0x8463DF48
J_LASTREAD = 0x8463DF4C
J_LASTREQ  = 0x8463DF50
J_CLOSERET = 0x8463DF54
J_DSTEND   = 0x8463DF58

OUT_NAME = "stub_copier_pb1.bin"
PAYLOAD_ENTRY = None            # v8: if not None, success jumps to this address
                                #      (instead of the fs_open tail call); failures
                                #      keep the fs_open tail call.
CACHE_CLEAN = None              # v9: address (ARM) of the firmware's own routine
                                #      "clean+invalidate D-cache by address"
                                #      signature r0 = start, r1 = length.
CACHE_ICACHE = None             # v9: address (ARM) of the firmware's own routine
                                #      "invalidate I-cache + BPIALL", no argument.

CONDS = {"eq": 0x0, "ne": 0x1, "cs": 0x2, "hs": 0x2, "cc": 0x3, "lo": 0x3, "mi": 0x4,
         "pl": 0x5, "vs": 0x6, "vc": 0x7, "hi": 0x8, "ls": 0x9,
         "ge": 0xA, "lt": 0xB, "gt": 0xC, "le": 0xD}


class Gen:
    """Asm + labels + literals (+ intermediate pools)."""

    def __init__(self, base: int) -> None:
        self.base = base
        self.a = Asm(base)
        self.md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
        self.labels: dict[str, int] = {}
        self.fix: list[tuple[int, str, str]] = []
        self.slots: list[tuple[int, str, str]] = []
        self.pool: list[str] = []
        self.val: dict[str, int | None] = {}
        self.npool = 0
        self.pool_ranges: list[tuple[int, int]] = []

    # ---- position / labels -----------------------------------------------
    def pc(self) -> int:
        return self.base + self.a.code_len()

    def label(self, name: str) -> None:
        if name in self.labels:
            raise SystemExit(f"duplicate label: {name}")
        self.labels[name] = self.pc()

    def _branch(self, cond: str, name: str) -> None:
        at = self.a.code_len()
        self.a.buf += bytes(4)
        self.fix.append((at, cond, name))

    def b(self, name: str) -> None:
        self._branch("al", name)

    def bc(self, cond: str, name: str) -> None:
        self._branch(cond, name)

    # ---- literals ----------------------------------------------------------
    def lit(self, name: str, value: int | None = None) -> None:
        if name in self.val and self.val[name] != value:
            raise SystemExit(f"literal {name} declared again: "
                             f"{self.val[name]} != {value}")
        self.val[name] = value

    def ldr_lit(self, rd: str, name: str, value: int | None = None) -> None:
        if name not in self.val:
            if value is None and name != "path":
                raise SystemExit(f"literal {name} without a value")
            self.val[name] = value
        elif value is not None and self.val[name] != value:
            raise SystemExit(f"literal {name} : {self.val[name]} != {value}")
        if self.val[name] is None and name != "path":
            raise SystemExit(f"literal {name} used without a value")
        if name not in self.pool:
            self.pool.append(name)
        at = self.a.code_len()
        self.a.buf += b"\x00\x00"
        self.slots.append((at, rd, name))

    def flush_pool(self, jump_over: bool = True) -> None:
        """Writes the literals used since the last flush, then
        resumes execution after them (unconditional jump)."""
        if not self.slots:
            return
        after = f"__afterpool{self.npool}"
        self.npool += 1
        if jump_over:
            self.b(after)
        while self.a.code_len() % 4:
            self.a.buf += b"\x00"
        pool_start = self.pc()
        addrs: dict[str, int] = {}
        path_addr = None
        if "path" in self.pool:
            path_addr = self.pc()
            raw = PATH.encode() + b"\x00"
            raw += b"\x00" * ((4 - len(raw) % 4) % 4)
            self.a.buf += raw
        for name in self.pool:
            while self.a.code_len() % 4:
                self.a.buf += b"\x00"
            addrs[name] = self.pc()
            value = path_addr if name == "path" else self.val[name]
            self.a.buf += struct.pack("<I", value)
        pool_end = self.pc()
        self.pool_ranges.append((pool_start, pool_end))
        for at, rd, name in self.slots:
            pc = (self.base + at + 4) & ~3
            disp = addrs[name] - pc
            if disp < 0 or disp > 1020 or disp % 4:
                raise SystemExit(f"pool out of reach: ldr {rd}, {name} @ "
                                 f"{self.base + at:#x} -> {addrs[name]:#x} "
                                 f"(disp {disp:#x})")
            struct.pack_into("<H", self.a.buf, at,
                             0x4800 | (int(rd[1:]) << 8) | (disp // 4))
        self.slots.clear()
        self.pool.clear()
        if jump_over:
            self.label(after)

    # ---- extra encodings (checked by _emit) -------------------------------
    def lsls(self, rd: str, rm: str, imm5: int) -> None:
        r, m = int(rd[1:]), int(rm[1:])
        self.a._emit(struct.pack("<H", 0x0000 | ((imm5 & 31) << 6)
                                 | (m << 3) | r),
                     f"lsls {rd}, {rm}, #{hex(imm5)}")

    def lsrs(self, rd: str, rm: str, imm5: int) -> None:
        r, m = int(rd[1:]), int(rm[1:])
        self.a._emit(struct.pack("<H", 0x0800 | ((imm5 & 31) << 6)
                                 | (m << 3) | r),
                     f"lsrs {rd}, {rm}, #{hex(imm5)}")

    def subs_i(self, rd: str, imm8: int) -> None:
        r = int(rd[1:])
        self.a._emit(struct.pack("<H", 0x3800 | (r << 8) | (imm8 & 0xFF)),
                     f"subs {rd}, #{hex(imm8)}")

    def subs_r(self, rd: str, rn: str, rm: str) -> None:
        d, n, m = int(rd[1:]), int(rn[1:]), int(rm[1:])
        self.a._emit(struct.pack("<H", 0x1A00 | (m << 6) | (n << 3) | d),
                     f"subs {rd}, {rn}, {rm}")

    # ---- branch resolution ------------------------------------------------
    def resolve(self) -> None:
        for off, cond, name in self.fix:
            if name not in self.labels:
                raise SystemExit(f"label not found: {name}")
            target = self.labels[name]
            at = self.base + off
            delta = target - (at + 4)
            if delta % 2:
                raise SystemExit(f"odd branch: {at:#x} -> {target:#x}")
            want = f"#0x{target:x}"
            raw = None
            if cond == "al":
                sgn = (delta >> 24) & 1
                i1 = (delta >> 23) & 1
                i2 = (delta >> 22) & 1
                imm10 = (delta >> 12) & 0x3FF
                imm11 = (delta >> 1) & 0x7FF
                j1 = 1 - (i1 ^ sgn)
                j2 = 1 - (i2 ^ sgn)
                cand = struct.pack("<HH", 0xF000 | (sgn << 10) | imm10,
                                   0x8000 | (j1 << 13) | (1 << 12)
                                   | (j2 << 11) | imm11)
                got = next(self.md.disasm(cand, at), None)
                if got is not None and got.mnemonic == "b.w" \
                        and got.op_str == want:
                    raw = cand
            else:
                c = CONDS[cond]
                a21 = delta & 0x1FFFFF
                imm6 = (a21 >> 12) & 0x3F
                imm11 = (a21 >> 1) & 0x7FF
                for S in (0, 1):
                    for J1 in (0, 1):
                        for J2 in (0, 1):
                            hw1 = 0xF000 | (S << 10) | (c << 6) | imm6
                            hw2 = 0x8000 | (J1 << 13) | (J2 << 11) | imm11
                            cand = struct.pack("<HH", hw1, hw2)
                            got = next(self.md.disasm(cand, at), None)
                            if got is not None and got.op_str == want \
                                    and got.mnemonic.startswith("b"):
                                raw = cand
                                break
                        if raw:
                            break
                    if raw:
                        break
            if raw is None:
                raise SystemExit(f"encoding failed b.{cond} : {at:#x} -> "
                                 f"{target:#x}")
            self.a.buf[off:off + 4] = raw


def build() -> bytes:
    g = Gen(STUB_BASE)
    a = g.a

    # ---------------------------------------------------------------- entry
    a.push(["r0", "r1", "r2", "r3"])
    a.push(["r4", "r5", "r6", "r7", "lr"])
    a.sub_sp(4)

    # ---------------------------------------------------------------- guard
    g.ldr_lit("r5", "oneshot", ONESHOT)
    a.ldr_imm("r5", "r5", 0)
    a.cmp_imm("r5", 1)
    g.bc("eq", "EXIT")
    g.ldr_lit("r5", "oneshot", ONESHOT)
    a.movs("r0", 1)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "attempts", ATTEMPTS)
    a.ldr_imm("r0", "r5", 0)
    a.adds_imm8("r0", 1)
    a.str_imm("r0", "r5", 0)
    a.mov("r1", "lr")
    g.ldr_lit("r5", "sitelog", SITEL)
    a.str_imm("r1", "r5", 0)
    g.ldr_lit("r4", "marker", MARKER)
    g.ldr_lit("r0", "busy", V_BUSY)
    a.str_imm("r0", "r4", 0)
    g.ldr_lit("r5", "J_STAGE", J_STAGE)
    a.movs("r0", 0)
    a.str_imm("r0", "r5", 0)

    # ---------------------------------------------------------------- open
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r1", "path")
    a.movs("r2", 2)
    a.movs("r3", 0)
    g.ldr_lit("r5", "fs_open", FS_OPEN | 1)
    a.blx_reg("r5")
    g.ldr_lit("r4", "J_OPENRET", J_OPENRET)
    a.str_imm("r0", "r4", 0)
    a.cmp_imm("r0", 0)
    g.bc("ne", "SITE_OPEN")
    g.ldr_lit("r5", "J_STAGE", J_STAGE)
    a.movs("r0", 1)
    a.str_imm("r0", "r5", 0)

    # ------------------------------------------------------ first block (0x4000)
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r1", "media", MEDIA_BUF)
    g.ldr_lit("r2", "req", CHUNK)
    g.ldr_lit("r5", "fs_read", FS_READ | 1)
    a.blx_reg("r5")
    a.mov("r4", "r0")
    g.ldr_lit("r5", "J_LASTREAD", J_LASTREAD)
    a.str_imm("r4", "r5", 0)
    g.ldr_lit("r1", "req", CHUNK)
    a.cmp_reg("r4", "r1")
    g.bc("hi", "SITE_READ")
    g.ldr_lit("r5", "J_RDHDR", J_RDHDR)
    a.str_imm("r4", "r5", 0)
    a.cmp_imm("r4", 16)
    g.bc("lo", "HDR_BAD")

    # ---------------------------------------------------------- NOVA header
    # NOTE: r4 holds the count of the first fs_read until the copy; the
    # log writes of the header go through r3 (do not touch r4).
    g.ldr_lit("r5", "media", MEDIA_BUF)
    a.ldr_imm("r0", "r5", 0)
    g.ldr_lit("r3", "J_HDRMAGIC", J_HDRMAGIC)
    a.str_imm("r0", "r3", 0)
    g.ldr_lit("r1", "magic", MAGIC)
    a.cmp_reg("r0", "r1")
    g.bc("ne", "HDR_BAD")
    a.ldr_imm("r0", "r5", 4)
    g.ldr_lit("r3", "J_HDRVER", J_HDRVER)
    a.str_imm("r0", "r3", 0)
    a.cmp_imm("r0", VERSION)
    g.bc("ne", "HDR_BAD")
    a.ldr_imm("r1", "r5", 8)
    g.ldr_lit("r3", "J_HDRLEN", J_HDRLEN)
    a.str_imm("r1", "r3", 0)
    a.ldr_imm("r2", "r5", 12)
    g.ldr_lit("r3", "J_HDRSUM", J_HDRSUM)
    a.str_imm("r2", "r3", 0)
    a.cmp_imm("r1", 0)
    g.bc("eq", "HDR_BAD")
    g.ldr_lit("r0", "maxlen", MAX_LEN)
    a.cmp_reg("r1", "r0")
    g.bc("hi", "HDR_BAD")
    g.lsls("r0", "r1", 30)
    a.cmp_imm("r0", 0)
    g.bc("ne", "HDR_BAD")
    g.ldr_lit("r5", "J_STAGE", J_STAGE)
    a.movs("r0", 2)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "J_LASTREQ", J_LASTREQ)
    g.ldr_lit("r0", "req", CHUNK)
    a.str_imm("r0", "r5", 0)

    # ---- pool 1 (literals of the guard, the open and the header) ----------
    g.flush_pool(jump_over=True)

    # ---------------------------------------------------------- copy (r6/r7)
    # state: r1 = checked length; r4 = count of the first block (>= 16)
    a.mov("r6", "r1")           # remaining = length
    a.movs("r7", 0)             # source sum = 0
    g.ldr_lit("r3", "dst", DST_BASE)
    g.ldr_lit("r2", "media16", MEDIA_BUF + 16)
    g.subs_i("r4", 16)          # available = count - 16
    a.cmp_reg("r4", "r6")
    g.bc("ls", "CLAMP1_DONE")
    a.mov("r4", "r6")
    g.label("CLAMP1_DONE")
    g.lsls("r0", "r4", 30)
    a.cmp_imm("r0", 0)
    g.bc("ne", "SHORT_READ")
    g.lsrs("r1", "r4", 2)
    a.cmp_imm("r1", 0)
    g.bc("eq", "AFTER_WORDS")
    g.b("WORD_LOOP")

    g.label("WORD_LOOP")
    a.ldr_imm("r0", "r2", 0)
    a.adds_reg("r7", "r7", "r0")
    a.str_imm("r0", "r3", 0)
    a.adds_imm8("r2", 4)
    a.adds_imm8("r3", 4)
    g.subs_i("r1", 1)
    g.bc("ne", "WORD_LOOP")

    g.label("AFTER_WORDS")
    g.subs_r("r6", "r6", "r4")
    g.ldr_lit("r5", "J_RDTOTAL", J_RDTOTAL)
    a.ldr_imm("r0", "r5", 0)
    a.adds_reg("r0", "r0", "r4")
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "J_CHUNKS", J_CHUNKS)
    a.ldr_imm("r0", "r5", 0)
    a.adds_imm8("r0", 1)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "J_SUMSRC", J_SUMSRC)
    a.str_imm("r7", "r5", 0)
    a.cmp_imm("r6", 0)
    g.bc("eq", "COPY_DONE")

    # ------------------------------------------------------------ next block
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r1", "media", MEDIA_BUF)
    g.ldr_lit("r2", "req", CHUNK)
    g.ldr_lit("r5", "fs_read", FS_READ | 1)
    a.blx_reg("r5")
    a.mov("r4", "r0")
    g.ldr_lit("r5", "J_LASTREAD", J_LASTREAD)
    a.str_imm("r4", "r5", 0)
    g.ldr_lit("r1", "req", CHUNK)
    a.cmp_reg("r4", "r1")
    g.bc("hi", "SITE_READ")
    a.cmp_imm("r4", 0)
    g.bc("eq", "SHORT_READ")
    a.cmp_reg("r4", "r6")
    g.bc("ls", "CLAMP2_DONE")
    a.mov("r4", "r6")
    g.label("CLAMP2_DONE")
    g.lsls("r0", "r4", 30)
    a.cmp_imm("r0", 0)
    g.bc("ne", "SHORT_READ")

    # ---- r3 is CALLER-SAVED: the real fs_read destroys it (seen on the
    # camera: the last 16 bytes of the last block were written
    # elsewhere, and with 131 KB the following blocks went into a live
    # zone -> freeze). The pointer is computed again:
    #     dst = DST_BASE + (declared length - left to copy)
    g.ldr_lit("r0", "J_HDRLEN", J_HDRLEN)
    a.ldr_imm("r0", "r0", 0)
    g.subs_r("r0", "r0", "r6")
    g.ldr_lit("r3", "dst", DST_BASE)
    a.adds_reg("r3", "r3", "r0")

    g.ldr_lit("r2", "media", MEDIA_BUF)
    g.lsrs("r1", "r4", 2)
    a.cmp_imm("r1", 0)
    g.bc("eq", "AFTER_WORDS")
    g.b("WORD_LOOP")

    # ------------------------------------------------------------- checks
    g.label("COPY_DONE")
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r5", "fs_close", FS_CLOSE | 1)
    a.blx_reg("r5")
    g.ldr_lit("r5", "J_CLOSERET", J_CLOSERET)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "J_SUMSRC", J_SUMSRC)
    a.str_imm("r7", "r5", 0)
    g.ldr_lit("r5", "J_STAGE", J_STAGE)
    a.movs("r0", 3)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r5", "J_HDRSUM", J_HDRSUM)
    a.ldr_imm("r0", "r5", 0)
    a.cmp_reg("r7", "r0")
    g.bc("ne", "SUM_BAD")
    g.ldr_lit("r5", "J_HDRLEN", J_HDRLEN)
    a.ldr_imm("r1", "r5", 0)
    g.lsrs("r1", "r1", 2)
    g.ldr_lit("r3", "dst", DST_BASE)
    a.movs("r2", 0)
    a.cmp_imm("r1", 0)
    g.bc("eq", "DST_DONE")
    g.label("DST_LOOP")
    a.ldr_imm("r0", "r3", 0)
    a.adds_reg("r2", "r2", "r0")
    a.adds_imm8("r3", 4)
    g.subs_i("r1", 1)
    g.bc("ne", "DST_LOOP")
    g.label("DST_DONE")
    g.ldr_lit("r5", "J_SUMDST", J_SUMDST)
    a.str_imm("r2", "r5", 0)
    g.ldr_lit("r5", "J_DSTEND", J_DSTEND)
    a.str_imm("r3", "r5", 0)
    a.cmp_reg("r2", "r7")
    g.bc("ne", "COPY_BAD")
    g.ldr_lit("r5", "J_STAGE", J_STAGE)
    a.movs("r0", 4)
    a.str_imm("r0", "r5", 0)
    g.ldr_lit("r6", "v_ok", V_OK)
    g.b("FINAL_NOCLOSE")

    # --------------------------------------------------------- failure paths
    g.label("HDR_BAD")
    g.ldr_lit("r6", "v_hdr", V_HDR)
    g.b("FINAL_CLOSE")
    g.label("SHORT_READ")
    g.ldr_lit("r6", "v_read", V_READ)
    g.b("FINAL_CLOSE")
    g.label("SUM_BAD")
    g.ldr_lit("r6", "v_sums", V_SUMS)
    g.b("FINAL_NOCLOSE")
    g.label("COPY_BAD")
    g.ldr_lit("r6", "v_copy", V_COPY)
    g.b("FINAL_NOCLOSE")

    g.label("FINAL_CLOSE")
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r5", "fs_close", FS_CLOSE | 1)
    a.blx_reg("r5")
    g.ldr_lit("r5", "J_CLOSERET", J_CLOSERET)
    a.str_imm("r0", "r5", 0)
    g.label("FINAL_NOCLOSE")
    g.ldr_lit("r4", "marker", MARKER)
    a.str_imm("r6", "r4", 0)
    if PAYLOAD_ENTRY is not None:
        # v8: ONLY success (verdict 0x55555555) jumps to the payload; the
        # failure paths keep the direct tail call to fs_open.
        g.ldr_lit("r0", "v_ok", V_OK)
        a.cmp_reg("r6", "r0")
        g.bc("eq", "SUCCESS_PREP" if CACHE_CLEAN is not None else "RUN")
    g.b("EXIT")

    g.label("SITE_OPEN")
    g.ldr_lit("r5", "lastopen", LAST_OPEN)
    a.str_imm("r0", "r5", 0)
    g.b("RETRY_NOCLOSE")
    g.label("SITE_READ")
    g.ldr_lit("r5", "lastread_err", LAST_READ)
    a.str_imm("r4", "r5", 0)
    g.b("RETRY_CLOSE")

    g.label("RETRY_CLOSE")
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r5", "fs_close", FS_CLOSE | 1)
    a.blx_reg("r5")
    g.label("RETRY_NOCLOSE")
    g.ldr_lit("r5", "attempts", ATTEMPTS)
    a.ldr_imm("r0", "r5", 0)
    g.ldr_lit("r1", "maxatt", MAX_ATTEMPTS)
    a.cmp_reg("r0", "r1")
    g.bc("hs", "CAP")
    g.ldr_lit("r5", "oneshot", ONESHOT)
    a.movs("r0", 0)
    a.str_imm("r0", "r5", 0)
    g.b("EXIT")
    g.label("CAP")
    g.ldr_lit("r6", "v_cap", V_CAP)
    g.b("FINAL_NOCLOSE")

    # ------------------------------------------------------------------ exit
    g.label("EXIT")
    a.add_sp(4)
    a.pop(["r4", "r5", "r6", "r7"])
    a.ldr_imm_w("lr", "sp", 0)
    a.add_sp(4)
    a.pop(["r0", "r1", "r2", "r3"])
    a.b_w(EXIT_TARGET)

    if PAYLOAD_ENTRY is not None and CACHE_CLEAN is not None:
        # v9: the copied code was just written by the CPU. On this ARM core,
        # these stores stay in the data cache while instruction fetch
        # reads memory: without maintenance, 0xFF gets executed -> fault ->
        # reset loop (seen on the camera). So the firmware's own two routines
        # are called:
        #   0x842D0340 (r0 = start, r1 = length) clean+invalidate D by MVA
        #   0x842D0568 ()                        invalidate I + BPIALL
        # They are ARM code: called by blx on an even address.
        # r0-r3 are overwritten, but RUN restores them from the stack afterwards.
        g.label("SUCCESS_PREP")
        g.ldr_lit("r1", "J_HDRLEN", J_HDRLEN)
        a.ldr_imm("r1", "r1", 0)
        g.ldr_lit("r0", "dst", DST_BASE)
        g.ldr_lit("r5", "cc_clean", CACHE_CLEAN)
        a.blx_reg("r5")
        g.ldr_lit("r5", "cc_icache", CACHE_ICACHE)
        a.blx_reg("r5")
        g.b("RUN")

    if PAYLOAD_ENTRY is not None:
        # v8: same call state as the hook (args r0-r3, SP, [sp]/[sp+4],
        # r4-r7), but jumps to the PAYLOAD instead of the fs_open service. The
        # payload must hand back with `b.w 0x8411E0FC`.
        g.label("RUN")
        a.add_sp(4)
        a.pop(["r4", "r5", "r6", "r7"])
        a.ldr_imm_w("lr", "sp", 0)
        a.add_sp(4)
        a.pop(["r0", "r1", "r2", "r3"])
        a.b_w(PAYLOAD_ENTRY)

    # ---- pool 2 + resolution ----------------------------------------------
    g.flush_pool(jump_over=False)
    g.resolve()
    return bytes(a.buf), g.pool_ranges, dict(g.labels)


def code_insns(blob: bytes, ranges: list[tuple[int, int]]):
    """Disassembles the CODE zones (without the literal pools)."""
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
    print(f"  pools: " + ", ".join(f"{s:#x}..{e:#x}" for s, e in ranges))
    for nm in ("EXIT", "WORD_LOOP", "COPY_DONE", "HDR_BAD", "SHORT_READ",
               "SITE_OPEN", "SITE_READ", "RETRY_CLOSE", "CAP"):
        print(f"  label {nm:10s} = {labels[nm]:#x}")

    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    ok = True
    insns = code_insns(blob, ranges)
    # 1. tail call to the fs_open service (exactly one b.w to the target)
    tails = [i for i in insns if i.mnemonic == "b.w"
             and int(i.op_str.lstrip("#"), 16) == EXIT_TARGET]
    tail_ok = len(tails) == 1
    print(f"  tail-call b.w -> {EXIT_TARGET:#x} : "
          f"{'PASS' if tail_ok else 'FAIL'} ({len(tails)} occurrence)")
    ok &= tail_ok
    # 2. blx only on a register loaded from the pool (no computed jump)
    blx = [i for i in insns if i.mnemonic in ("blx", "bx")]
    only_reg = all(i.op_str in ("r5", "lr") for i in blx)
    print(f"  {len(blx)} blx/bx, all on r5 or lr (no jump to the "
          f"destination): {'PASS' if only_reg else 'FAIL'}")
    ok &= only_reg
    # 3. every direct branch fits within +-16 MB
    far = []
    for i in insns:
        if i.mnemonic.startswith("b") and i.op_str.startswith("#"):
            d = int(i.op_str.lstrip("#"), 16) - (i.address + 4)
            if abs(d) > 0x1000000:
                far.append(i)
    print(f"  {len(far)} branch(es) out of reach: {'PASS' if not far else 'FAIL'}")
    ok &= not far
    # 4. constants present in the pool
    words = [int.from_bytes(blob[i:i + 4], "little")
             for i in range(0, len(blob) - 3, 4)]
    for nm, v in (("MEDIA_BUF", MEDIA_BUF), ("DST_BASE", DST_BASE),
                  ("MAGIC", MAGIC), ("MAX_LEN", MAX_LEN), ("EXIT target", None)):
        if v is None:
            continue
        n = words.count(v)
        good = n >= 1
        print(f"  pool: {nm} ({v:#x}) x{n} : {'PASS' if good else 'FAIL'}")
        ok &= good
    npath = blob.count(PATH.encode() + b"\x00")
    print(f"  pool: string {PATH!r} x{npath} : "
          f"{'PASS' if npath == 1 else 'FAIL'}")
    ok &= npath == 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
