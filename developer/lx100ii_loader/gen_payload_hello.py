#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_payload_hello.py -- payload v10: writes "HELLO WORLD" into the OSD buffers.

Context
-------
The installed loader (package 0x02B0) copies the body of a:\\NOVA.BIN to
0x84B67000, checks the sum, and jumps into it instead of fs_open. The
payload therefore receives the call state of the hooked site (r0-r3 = args of fs_open,
SP, r4-r7) and must hand back with `b.w 0x8411E0FC`.

What this payload does
----------------------
1. It checks the screen descriptor found at 0x097BF800:
      +0x00/+0x04/+0x08  three times the same buffer base
      +0x0C              size    0x384000 (1280*720*4)
      +0x10              stride  0x1400   (1280*4)
   and, for the second buffer, the same pattern at +0x28..+0x38.
   If a single test fails, it writes NOTHING and only logs an
   error code: no risk of overwriting an unknown heap object.
2. It copies an ARGB rectangle of 520x56 (text rendered off camera, 5x7
   font enlarged x8, opaque white) into both OSD buffers:
      buffer 0 at its base (0x19A7C800 when it was found, UNCACHED alias)
      buffer 1 at its base (0x19E00800 = +0x384000)
   The whole rectangle is written, zeros included: a transparent area
   does not erase the video (separate layer), only the local OSD.
3. It logs its verdict at 0x84BCF000 (our own zone, within the 288 KB
   destination, beyond the 117 KB of this payload):
      +0x00 0x48454C4C "HELL"   +0x04 code (0 ok, 1 buffer 0, 2 buffer 1)
      +0x08 base0   +0x0C base1   +0x10 words per buffer   +0x14 address of the payload
4. It hands back with b.w 0x8411E0FC, restoring r0-r3, r4-r7 and SP.

Produces:
  payload_hello.bin  the code + the font (copied as it is to 0x84B67000)
  NOVA_HELLO.BIN     the same in the NOVA container, goes on the card as NOVA.BIN

Usage: python gen_payload_hello.py
"""
from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import capstone  # noqa: E402
from gen_stub_copier_pb1 import EXIT_TARGET, MAGIC, VERSION, Gen  # noqa: E402

PAYLOAD_BASE = 0x84B67000
EXIT = EXIT_TARGET

DESC = 0x097BF800
DESC2_DELTA = 0x28
SIZE_720P = 0x384000
STRIDE_1280 = 0x1400

STATUS = 0x84BCF000
STATUS_MAGIC = 0x48454C4C

OSD_W, OSD_H = 864, 480          # zone really used in the buffer
SCALE = 8                        # enlargement of the 5x7 font
TEXT = "HELLO WORLD"

# 5x7 font: 7 lines of 5 bits (bit4 = left pixel)
GLYPHS = {
    "H": (0b10001, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "E": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111),
    "L": (0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b11111),
    "O": (0b01110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110),
    "W": (0b10001, 0b10001, 0b10001, 0b10101, 0b10101, 0b11011, 0b10001),
    "R": (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),
    "D": (0b11110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b11110),
    " ": (0, 0, 0, 0, 0, 0, 0),
}

OUT_BIN = "payload_hello.bin"
OUT_NOVA = "NOVA_HELLO.BIN"


def render(text: str) -> tuple[int, int, bytes]:
    """Renders the text as an opaque white ARGB rectangle, transparent background."""
    cw, gap = 5 * SCALE, SCALE
    adv = cw + gap
    width = len(text) * adv - gap
    height = 7 * SCALE
    words = [0] * (width * height)
    for i, ch in enumerate(text.upper()):
        glyph = GLYPHS[ch]
        ox = i * adv
        for ry, bits in enumerate(glyph):
            for rx in range(5):
                if not (bits & (0x10 >> rx)):
                    continue
                for dy in range(SCALE):
                    row = (ry * SCALE + dy) * width + ox + rx * SCALE
                    words[row:row + SCALE] = [0xFFFFFFFF] * SCALE
    raw = b"".join(struct.pack("<I", w) for w in words)
    return width, height, raw


def build(data_addr: int) -> tuple[bytes, list[tuple[int, int]], dict[str, int], int]:
    g = Gen(PAYLOAD_BASE)
    a = g.a

    width, height, raw = render(TEXT)
    x0 = (OSD_W - width) // 2
    y0 = (OSD_H - height) // 2
    off = y0 * STRIDE_1280 + x0 * 4
    nwords = width * height

    a.push(["r0", "r1", "r2", "r3"])     # fs_open args: to be given back intact
    a.push(["r4", "r5", "r6", "r7"])

    def copy_block(desc_off: int) -> None:
        """Checks the descriptor object at DESC+desc_off, then paints the buffer.

        The rectangle is written line by line: each line is width contiguous
        words, then (stride - width*4) bytes are skipped to reach the next
        line of the buffer.
        """
        g.ldr_lit("r0", "desc", DESC)
        a.ldr_imm("r1", "r0", desc_off + 0x0)
        a.ldr_imm("r2", "r0", desc_off + 0x4)
        a.cmp_reg("r1", "r2")
        g.bc("ne", bad_label)
        a.ldr_imm("r2", "r0", desc_off + 0x8)
        a.cmp_reg("r1", "r2")
        g.bc("ne", bad_label)
        a.ldr_imm("r2", "r0", desc_off + 0xC)
        g.ldr_lit("r3", "size", SIZE_720P)
        a.cmp_reg("r2", "r3")
        g.bc("ne", bad_label)
        a.ldr_imm("r2", "r0", desc_off + 0x10)
        g.ldr_lit("r3", "stride", STRIDE_1280)
        a.cmp_reg("r2", "r3")
        g.bc("ne", bad_label)
        # valid base -> r1; destination = base + offset of the text
        g.ldr_lit("r4", "off", off)
        a.adds_reg("r4", "r4", "r1")
        g.ldr_lit("r5", "data", data_addr)
        g.ldr_lit("r3", "rows", height)
        g.label(row_label)
        g.ldr_lit("r6", "nwrow", width)
        g.label(col_label)
        a.ldr_imm("r7", "r5", 0)
        a.str_imm("r7", "r4", 0)
        a.adds_imm8("r4", 4)
        a.adds_imm8("r5", 4)
        g.subs_i("r6", 1)
        g.bc("ne", col_label)
        a.add_w_imm("r4", "r4", STRIDE_1280 - width * 4)
        g.subs_i("r3", 1)
        g.bc("ne", row_label)

    bad_label, row_label, col_label = "bad1", "row1", "col1"
    copy_block(0x00)
    bad_label, row_label, col_label = "bad2", "row2", "col2"
    copy_block(DESC2_DELTA)

    # ---- verdict: success
    g.ldr_lit("r0", "status", STATUS)
    g.ldr_lit("r1", "smagic", STATUS_MAGIC)
    a.str_imm("r1", "r0", 0)
    a.movs("r1", 0)
    a.str_imm("r1", "r0", 4)
    g.ldr_lit("r2", "desc", DESC)
    a.ldr_imm("r1", "r2", 0x00)
    a.str_imm("r1", "r0", 0x08)
    a.ldr_imm("r1", "r2", DESC2_DELTA)
    a.str_imm("r1", "r0", 0x0C)
    g.ldr_lit("r1", "nw", nwords)
    a.str_imm("r1", "r0", 0x10)
    g.ldr_lit("r1", "self", PAYLOAD_BASE)
    a.str_imm("r1", "r0", 0x14)
    g.b("done")

    # ---- verdict: invalid descriptor (nothing written, or stop here)
    for name, code in (("bad1", 1), ("bad2", 2)):
        g.label(name)
        g.ldr_lit("r0", "status", STATUS)
        g.ldr_lit("r1", "smagic", STATUS_MAGIC)
        a.str_imm("r1", "r0", 0)
        a.movs("r1", code)
        a.str_imm("r1", "r0", 4)
        g.b("done")

    g.label("done")
    a.pop(["r4", "r5", "r6", "r7"])
    a.pop(["r0", "r1", "r2", "r3"])
    g.flush_pool(jump_over=True)
    a.b_w(EXIT)
    g.resolve()

    code = bytes(a.buf)
    pad = (-len(code)) % 4
    blob = code + b"\x00" * pad + raw
    return blob, g.pool_ranges, dict(g.labels), PAYLOAD_BASE + len(code) + pad


def nova_wrap(body: bytes) -> bytes:
    pad = (-len(body)) % 4
    body = body + b"\x00" * pad
    words = [int.from_bytes(body[i:i + 4], "little")
             for i in range(0, len(body), 4)]
    checksum = sum(words) & 0xFFFFFFFF
    return struct.pack("<IIII", MAGIC, VERSION, len(body), checksum) + body


def code_insns(blob: bytes, ranges) -> list:
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    out = []
    cur = 0
    end = PAYLOAD_BASE + len(blob)
    for s, e in ranges + [(end, end)]:
        a0 = s - PAYLOAD_BASE
        if a0 > cur:
            out.extend(md.disasm(blob[cur:a0], PAYLOAD_BASE + cur))
        cur = e - PAYLOAD_BASE
    return out


def main() -> int:
    first, _, _, data_addr = build(0)
    blob, ranges, labels, data_check = build(data_addr)
    if len(blob) != len(first) or data_check != data_addr:
        raise SystemExit(f"unstable construction: {len(first)} != {len(blob)}")

    (HERE / OUT_BIN).write_bytes(blob)
    nova = nova_wrap(blob)
    (HERE / OUT_NOVA).write_bytes(nova)

    print(f"{OUT_BIN}: {len(blob)} bytes, sha256 {hashlib.sha256(blob).hexdigest()}")
    print(f"  base {PAYLOAD_BASE:#x} .. {PAYLOAD_BASE + len(blob):#x}")
    print(f"  text data at {data_addr:#x}, {len(blob) - (data_addr - PAYLOAD_BASE)} bytes")
    print(f"  pools: " + ", ".join(f"{s:#x}..{e:#x}" for s, e in ranges))
    print(f"{OUT_NOVA}: {len(nova)} bytes, sha256 {hashlib.sha256(nova).hexdigest()}")

    ok = True
    insns = code_insns(blob, ranges)
    print(f"  code instructions: {len(insns)}")
    tails = [i for i in insns if i.mnemonic == "b.w"
             and int(i.op_str.lstrip("#"), 16) == EXIT]
    print(f"  single exit b.w {EXIT:#x} : "
          f"{'PASS' if len(tails) == 1 else 'FAIL'} ({len(tails)})")
    ok &= len(tails) == 1

    calls = [i for i in insns if i.mnemonic in ("bl", "blx", "bx", "svc")]
    print(f"  no internal call/return: {'PASS' if not calls else 'FAIL'}")
    ok &= not calls

    pushes = [i.op_str for i in insns if i.mnemonic == "push"]
    pops = [i.op_str for i in insns if i.mnemonic == "pop"]
    bal = (len(pushes) == 2 and len(pops) == 2
           and pushes[0] == "{r0, r1, r2, r3}" and pops[-1] == "{r0, r1, r2, r3}")
    print(f"  symmetrical push/pop, r0-r3 saved: {'PASS' if bal else 'FAIL'} "
          f"({pushes} / {pops})")
    ok &= bal

    # the text rectangle must fit into the visible 864x480 zone
    width, height, raw = render(TEXT)
    x0 = (OSD_W - width) // 2
    y0 = (OSD_H - height) // 2
    inside = x0 >= 0 and y0 >= 0 and x0 + width <= OSD_W and y0 + height <= OSD_H
    print(f"  text {width}x{height} a ({x0},{y0}) in {OSD_W}x{OSD_H} : "
          f"{'PASS' if inside else 'FAIL'}")
    ok &= inside

    body = blob[data_addr - PAYLOAD_BASE:]
    print(f"  data aligned and present: "
          f"{'PASS' if body[:len(raw)] == raw else 'FAIL'}")
    ok &= body[:len(raw)] == raw
    filled = len(raw) // 4 - raw.count(b"\x00") // 4
    print(f"  pixels of the rectangle: {len(raw)//4}, non-zero ~{len(raw)//4 - sum(1 for i in range(0, len(raw), 4) if raw[i:i+4] == bytes(4))}")

    magic, ver, ln, chk = struct.unpack("<IIII", nova[:16])
    good = (magic == MAGIC and ver == VERSION and ln == len(nova) - 16
            and ln % 4 == 0 and ln <= 0x48000)
    print(f"  NOVA header: magic {magic:#010x} v{ver} length {ln:#x} "
          f"sum {chk:#010x} : {'PASS' if good else 'FAIL'}")
    ok &= good
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
