#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_payload_stage2.py -- second stage loader: a:\\NOVA2.BIN.

Stub 0x02B0 limits NOVA.BIN to 0x48000 bytes. This payload, started by it,
loads a second file near the end of program.bin (0xFF filling):

  zone   0x8463E000 .. 0x84790000 (1,384,448 bytes), header included
  entry  0x8463E010 (Thumb, ordinary C function: void f(void))

The stub ends before the zone: file object 0x8463DE40..0x8463DE5B, log
0x8463DF00..0x8463DF5B. The object is free (the stub closed it) and is reused.

NOVA2.BIN: 16 header bytes, then the body, copied to the zone as they are
  +0 magic "NVS2"  +4 version 1  +8 body length (multiple of 4)
  +C sum of the body's words
The header copied at the start of the zone is also the ownership mark.

Sequence: open, check the header, check the zone, copy in blocks of
16 KB through the media buffer, close, compare the sum, clean the caches through both
aliases, read back through the LOW alias (so DRAM, not our cache lines),
call the entry. Any failure closes the file, sets what was written back to 0xFF
and lets the camera start. Single exit: b.w 0x8411E0FC.

Warm restart (the zone holds our previous image)
------------------------------------------------
  valid mark AND intact body sum: nothing was written into it since
    -> erased to 0xFF, then the normal path;
  valid mark but wrong sum: data changed by the second stage cannot be told
    from a write by the firmware -> REFUSED (code 6).
  Consequence: the second stage must not modify its image in place, otherwise
  a warm restart that does not reload the zone starts without it.

Second pass in the SAME start: the "done" flag is inside this payload, which the stub
copies again from the card at each start. If it is 1, the second stage is in
place and maybe hooked: the pass is counted and nothing is touched.

Status 0x84BCF100 (in the same KB as PERSIST/TOGGLE, no overlap)
----------------------------------------------------------------
  +00 magic 0x53544732 "STG2"
  +04 code: 0 loaded, called, returned; 1 loading; 2 entry
      called, not returned; 3 open refused; 4 invalid header;
      5 too long; 6 zone not empty; 7 truncated file or count not a multiple
      of 4; 8 read error; 9 wrong file sum; 10 wrong read-back
  +08 body length            +0C expected sum       +10 sum read back
  +14 first non-empty address (0: none)             +18 passes
  +1C last return of fs_open / fs_read              +20 return of fs_close
  +24 previous image: 0 none, 1 intact and erased, 2 modified
  +28 duration in system ticks, up to the call of the entry or the failure
  +40..+4F reserved for the test second stage

Produces: payload_stage2.bin, NOVA_STAGE2.BIN (goes on the card as NOVA.BIN) and
NOVA2_TEST.BIN (goes on the card as NOVA2.BIN).

Usage: python gen_payload_stage2.py
"""
from __future__ import annotations

import hashlib
import struct
import sys

import gen_payload_hello as gh
import gen_payload_persist as gp
from gen_stub_copier_pb1 import (CHUNK, FILE_OBJ, FS_CLOSE, FS_OPEN, FS_READ,
                                 MEDIA_BUF, Gen)

ZONE, ZONE_END = 0x8463E000, 0x84790000
HDR = 16
PAGE = 0x1000
ENTRY = ZONE + HDR
MAX_BODY = ZONE_END - ENTRY
MAGIC2 = int.from_bytes(b"NVS2", "little")
VERSION2 = 1
PATH2 = b"a:\\NOVA2.BIN\0"
SYS_TICKS = 0x05E74160

STATUS = 0x84BCF100
STATUS_MAGIC = 0x53544732
(CODE, LEN, SUM, READBACK, FIRST, PASSES, FSRET, CLOSERET, OLD,
 TICKS) = range(0x04, 0x2C, 4)
OK, LOADING, CALLED, E_OPEN, E_HDR, E_LONG, E_ZONE, E_SHORT, E_READ, E_SUM, E_COPY = range(11)

MARK = STATUS + 0x40             # written by the test second stage
MARK_VALUE = 0x32454741          # "AGE2"
TEST_BODY = 0x110000

OUT_BIN = "payload_stage2.bin"
OUT_NOVA = "NOVA_STAGE2.BIN"
OUT_TEST = "NOVA2_TEST.BIN"


def wrap2(body: bytes) -> bytes:
    return struct.pack("<II", MAGIC2, VERSION2) + gh.nova_wrap(body)[8:]


def build(at: dict[str, int], _data: int) -> Gen:
    g = Gen(gh.PAYLOAD_BASE)
    a = g.a

    def fail_if(cond: str, code: int) -> None:
        g.bc(cond, f"e{code}")

    def lap() -> None:                                # destroys r0-r2
        g.ldr_lit("r0", "ticks", SYS_TICKS)
        a.ldr_imm("r0", "r0", 0)
        a.ldr_imm("r1", "r4", TICKS)
        g.subs_r("r0", "r0", "r1")
        a.str_imm("r0", "r4", TICKS)

    def close() -> None:
        g.ldr_lit("r0", "fobj", FILE_OBJ)
        g.ldr_lit("r3", "fs_close", FS_CLOSE | 1)
        a.blx_reg("r3")
        a.str_imm("r0", "r4", CLOSERET)

    # r4 = status, r5 = destination, r6 = remaining (0: header not read yet),
    # r7 = sum. r0-r3 and r12 survive NO fs call.
    gp.save(g)
    g.ldr_lit("r4", "status", STATUS)
    a.ldr_imm("r1", "r4", 0)
    g.ldr_lit("r2", "magic", STATUS_MAGIC)
    a.cmp_reg("r1", "r2")
    g.bc("eq", "known")
    a.str_imm("r2", "r4", 0)
    a.movs("r1", 0)
    a.str_imm("r1", "r4", PASSES)
    g.label("known")
    gp.bump(g, PASSES)
    g.ldr_lit("r5", "done", at["done"])
    a.ldr_imm("r1", "r5", 0)
    a.cmp_imm("r1", 0)
    g.bc("ne", "exit")
    a.movs("r1", LOADING)
    a.str_imm("r1", "r5", 0)
    a.str_imm("r1", "r4", CODE)
    a.movs("r1", 0)
    for off in (LEN, SUM, READBACK, FIRST, CLOSERET, OLD):
        a.str_imm("r1", "r4", off)
    g.ldr_lit("r0", "ticks", SYS_TICKS)
    a.ldr_imm("r0", "r0", 0)
    a.str_imm("r0", "r4", TICKS)

    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r1", "path2", at["path2"])
    a.movs("r2", 2)
    a.movs("r3", 0)
    g.ldr_lit("r5", "fs_open", FS_OPEN | 1)
    a.blx_reg("r5")
    g.ldr_lit("r5", "zone", ZONE)
    a.movs("r6", 0)
    a.str_imm("r0", "r4", FSRET)
    a.cmp_imm("r0", 0)
    fail_if("ne", E_OPEN)

    g.label("next")
    g.ldr_lit("r0", "fobj", FILE_OBJ)
    g.ldr_lit("r1", "media", MEDIA_BUF)
    g.ldr_lit("r2", "chunk", CHUNK)
    g.ldr_lit("r3", "fs_read", FS_READ | 1)
    a.blx_reg("r3")
    a.str_imm("r0", "r4", FSRET)
    g.ldr_lit("r1", "chunk", CHUNK)
    a.cmp_reg("r0", "r1")
    fail_if("hi", E_READ)                             # any error code > 16 KB
    a.cmp_imm("r6", 0)
    g.bc("ne", "copy")

    # ---- first block: header
    a.cmp_imm("r0", HDR)
    fail_if("lo", E_SHORT)
    g.ldr_lit("r2", "media", MEDIA_BUF)
    a.ldr_imm("r0", "r2", 0)
    g.ldr_lit("r1", "magic2", MAGIC2)
    a.cmp_reg("r0", "r1")
    fail_if("ne", E_HDR)
    a.ldr_imm("r0", "r2", 4)
    a.cmp_imm("r0", VERSION2)
    fail_if("ne", E_HDR)
    a.ldr_imm("r6", "r2", 8)
    a.str_imm("r6", "r4", LEN)
    a.ldr_imm("r0", "r2", 12)
    a.str_imm("r0", "r4", SUM)
    a.cmp_imm("r6", 0)
    fail_if("eq", E_HDR)
    g.lsls("r0", "r6", 30)
    fail_if("ne", E_HDR)
    g.ldr_lit("r0", "max", MAX_BODY)
    a.cmp_reg("r6", "r0")
    fail_if("hi", E_LONG)
    a.adds_imm8("r6", HDR)
    g.flush_pool()

    # ---- previous image? Read through the low alias, the firmware's.
    g.ldr_lit("r5", "zone_low", ZONE & gp.LOW)
    a.ldr_imm("r0", "r5", 0)
    g.ldr_lit("r1", "magic2", MAGIC2)
    a.cmp_reg("r0", "r1")
    g.bc("ne", "blank")
    a.ldr_imm("r0", "r5", 4)
    a.cmp_imm("r0", VERSION2)
    g.bc("ne", "blank")
    a.ldr_imm("r7", "r5", 8)
    a.cmp_imm("r7", 0)
    g.bc("eq", "blank")
    g.lsls("r0", "r7", 30)
    g.bc("ne", "blank")
    g.ldr_lit("r0", "max", MAX_BODY)
    a.cmp_reg("r7", "r0")
    g.bc("hi", "blank")
    a.movs("r0", 2)
    a.str_imm("r0", "r4", OLD)
    a.add_w_imm("r0", "r5", HDR)
    a.mov("r1", "r7")
    gp.call(g, at["sum"])
    a.ldr_imm("r0", "r5", 12)
    a.cmp_reg("r0", "r2")
    g.bc("ne", "blank")
    a.movs("r0", 1)
    a.str_imm("r0", "r4", OLD)
    g.ldr_lit("r5", "entry", ENTRY)
    a.adds_reg("r5", "r5", "r7")
    gp.call(g, at["erase"])

    # ---- everything about to be written must be 0xFF
    g.label("blank")
    g.ldr_lit("r5", "zone", ZONE)
    g.ldr_lit("r0", "zone_low", ZONE & gp.LOW)
    a.mov("r1", "r6")
    g.label("blank_loop")
    a.ldr_imm("r2", "r0", 0)
    a.adds_imm8("r2", 1)
    g.bc("ne", "dirty")
    a.adds_imm8("r0", 4)
    g.subs_i("r1", 4)
    g.bc("ne", "blank_loop")

    a.movs("r7", 0)                                   # sum of the body only:
    g.ldr_lit("r2", "media", MEDIA_BUF)               # the header is taken off beforehand
    for off in range(0, HDR, 4):
        a.ldr_imm("r0", "r2", off)
        g.subs_r("r7", "r7", "r0")

    # ---- one block: limited to what remains, then copy and sum
    g.label("copy")
    a.ldr_imm("r0", "r4", FSRET)
    a.cmp_imm("r0", 0)
    fail_if("eq", E_SHORT)
    a.cmp_reg("r0", "r6")
    g.bc("ls", "fits")
    a.mov("r0", "r6")
    g.label("fits")
    g.lsls("r1", "r0", 30)
    fail_if("ne", E_SHORT)
    g.subs_r("r6", "r6", "r0")
    g.ldr_lit("r2", "media", MEDIA_BUF)
    g.label("word")
    a.ldr_imm("r1", "r2", 0)
    a.adds_reg("r7", "r7", "r1")
    a.str_imm("r1", "r5", 0)
    a.adds_imm8("r2", 4)
    a.adds_imm8("r5", 4)
    g.subs_i("r0", 4)
    g.bc("ne", "word")
    a.cmp_imm("r6", 0)
    g.bc("ne", "next")

    # ---- check, then call
    close()
    a.ldr_imm("r0", "r4", SUM)
    a.cmp_reg("r0", "r7")
    fail_if("ne", E_SUM)
    gp.call(g, at["flush"])
    g.ldr_lit("r0", "entry_low", ENTRY & gp.LOW)
    a.ldr_imm("r1", "r4", LEN)
    gp.call(g, at["sum"])
    a.str_imm("r2", "r4", READBACK)
    a.cmp_reg("r2", "r7")
    fail_if("ne", E_COPY)
    gp.maintain(g, [])                                # instruction caches, 4 CPUs
    lap()
    a.movs("r0", CALLED)
    a.str_imm("r0", "r4", CODE)
    g.ldr_lit("r3", "entry_thumb", ENTRY | 1)
    a.blx_reg("r3")
    a.movs("r0", OK)
    a.str_imm("r0", "r4", CODE)
    g.label("exit")
    gp.restore(g)
    a.b_w(gh.EXIT)
    g.flush_pool(jump_over=False)

    # ---- failures; r5 - ZONE = bytes written
    g.label("dirty")
    g.ldr_lit("r1", "high", 0x80000000)
    a.adds_reg("r0", "r0", "r1")
    a.str_imm("r0", "r4", FIRST)
    g.b(f"e{E_ZONE}")
    for code in (E_HDR, E_LONG, E_ZONE, E_SHORT, E_READ):
        g.label(f"e{code}")
        a.movs("r7", code)
        g.b("fail_close")
    for code in (E_OPEN, E_SUM, E_COPY):              # never opened or already closed
        g.label(f"e{code}")
        a.movs("r7", code)
        g.b("fail")
    g.label("fail_close")
    close()
    g.label("fail")
    g.ldr_lit("r0", "zone", ZONE)
    a.cmp_reg("r0", "r5")
    g.bc("eq", "untouched")
    gp.call(g, at["erase"])
    g.label("untouched")
    lap()
    a.str_imm("r7", "r4", CODE)
    g.b("exit")

    # ---- erase: 0xFF over [ZONE, r5), then flush
    g.label("erase")
    g.ldr_lit("r0", "zone", ZONE)
    a.movs("r1", 0)
    g.subs_i("r1", 1)
    g.label("erase_loop")
    a.str_imm("r1", "r0", 0)
    a.adds_imm8("r0", 4)
    a.cmp_reg("r0", "r5")
    g.bc("ne", "erase_loop")
    # ---- flush: clean+invalidate [ZONE, r5) through both aliases, page by page as
    # the firmware's routine masks interrupts for as long as it works
    g.label("flush")
    a.push(["r4", "r6", "r7", "lr"])
    for name, base in (("zone", ZONE), ("zone_low", ZONE & gp.LOW)):
        g.ldr_lit("r4", name, base)
        g.ldr_lit("r0", "zone", ZONE)
        g.subs_r("r6", "r5", "r0")
        a.adds_reg("r6", "r6", "r4")
        g.label(f"flush_{name}")
        a.mov("r0", "r4")
        g.ldr_lit("r1", "page", PAGE)
        a.adds_reg("r4", "r4", "r1")
        g.ldr_lit("r3", "clean", gp.CACHE_CLEAN)
        a.blx_reg("r3")
        a.cmp_reg("r4", "r6")
        g.bc("lo", f"flush_{name}")
    a._emit(struct.pack("<H", 0xBDD0), "pop {r4, r6, r7, pc}")
    # ---- sum: r0 = start, r1 = bytes (> 0) -> r2; destroys r3
    g.label("sum")
    a.movs("r2", 0)
    g.label("sum_loop")
    a.ldr_imm("r3", "r0", 0)
    a.adds_reg("r2", "r2", "r3")
    a.adds_imm8("r0", 4)
    g.subs_i("r1", 4)
    g.bc("ne", "sum_loop")
    a._emit(struct.pack("<H", 0x4770), "bx lr")
    g.flush_pool(jump_over=False)

    start = g.pc()
    g.label("done")
    a.buf += bytes(4)
    g.label("path2")
    a.buf += PATH2 + bytes(-len(PATH2) % 4)
    g.pool_ranges.append((start, g.pc()))
    g.resolve()
    return g


def pattern(addr: int) -> int:
    return addr ^ 0x5A5A5A5A


def build_test() -> bytes:
    """Test second stage: entry at the start, function at the very end."""
    end = ENTRY + TEST_BODY - 4
    g = Gen(ENTRY)
    a = g.a
    a.push(["r4", "lr"])
    gp.call(g, end)
    g.ldr_lit("r1", "mark", MARK)
    g.ldr_lit("r2", "value", MARK_VALUE)
    a.str_imm("r2", "r1", 0)
    a.str_imm("r0", "r1", 4)                          # address seen by the end function
    a._emit(struct.pack("<H", 0xBD10), "pop {r4, pc}")
    g.flush_pool(jump_over=False)
    body = bytearray(a.buf)
    body += b"".join(struct.pack("<I", pattern(p)) for p in range(ENTRY + len(body), end, 4))
    body += bytes.fromhex("78467047")                 # mov r0, pc ; bx lr -> end + 4
    return wrap2(bytes(body))


def main() -> int:
    blob, g = gp.assemble(build)
    files = {OUT_BIN: blob, OUT_NOVA: gh.nova_wrap(blob), OUT_TEST: build_test()}
    for name, data in files.items():
        (gp.HERE / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")

    inside = range(gh.PAYLOAD_BASE, gh.PAYLOAD_BASE + len(blob))
    insns = gh.code_insns(blob, g.pool_ranges)
    out = [i.op_str for i in insns if i.mnemonic[0] == "b" and i.op_str.startswith("#")
           and int(i.op_str[1:], 16) not in inside]
    ok = True
    for name, cond in (
            ("single external exit b.w 0x8411E0FC", out == [f"#{gh.EXIT:#x}"]),
            ("payload aligned and below the ceiling of the stub", len(blob) % 4 == 0 and len(blob) <= 0x48000),
            ("zone after the file object and the log of the stub", ZONE >= 0x8463DF5C),
            ("test second stage inside the zone", ZONE + len(files[OUT_TEST]) <= ZONE_END)):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        ok &= cond
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
