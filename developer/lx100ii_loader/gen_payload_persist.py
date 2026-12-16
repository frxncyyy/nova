#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_payload_persist.py -- persistent "HELLO WORLD" payload (buffer swap).

What the hello payload showed: the text appears, then the UI paints over it. Here it
is painted again just before each buffer swap of the LCD screen.

Start-up part (0x84B67000, jumped to once by stub 0x02B0)
---------------------------------------------------------
1. checks the word of the `bl` 0x847942A0 (only caller of the funnel) and 16
   bytes around the entry of the funnel 0x847A062E; any difference ->
   no write outside the status;
2. replaces this `bl` by `bl WRAPPER` in ONE aligned 32-bit store;
3. cache maintenance. The L1 table makes PA = VA: 0x04xxxxxx and 0x84xxxxxx
   are the same DRAM but two physical addresses, so two cache lines.
   The GUI runs through the low alias: both are cleaned. The core has 4 CPUs and
   0x842D0568 only invalidates the local CPU: ICIALLUIS + BPIALLIS are added;
4. reads the site back through the low alias, logs, leaves with b.w 0x8411E0FC.

WRAPPER (called by the GUI instead of the funnel, r0 = surface, r1 = idxp)
--------------------------------------------------------------------------
If r0 is the LCD surface: eglWaitClient (waits for the end of the GPU rendering), then for
each valid descriptor, writes only the NON-ZERO pixels of the text. In all
cases, restores r0-r7, SP and lr, then `b.w 0x847A062E`.

Status 0x84BCF000
-----------------
  +00 magic 0x50525354 "PRST"
  +04 code: 0 installed, 1 unexpected bl word, 2 unexpected funnel,
            3 different read-back through the low alias
  +08 word found at the site    +0C word read back through the low alias (codes 0 and 3)
  +10 calls of the wrapper      +14 buffers painted
  +18 descriptors refused       +1C calls for another surface than the LCD
  +20 address of the wrapper

Produces: payload_persist.bin and NOVA_PERSIST.BIN (goes on the card as NOVA.BIN).

Usage: python gen_payload_persist.py
"""
from __future__ import annotations

import hashlib
import struct
import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

import gen_payload_hello as gh
from gen_stub_copier_pb1 import Gen

HERE = Path(__file__).resolve().parent

SITE = 0x847942A0
SITE_WORD = 0xF9C5F00C           # bl 0x847a062e
FUNNEL = 0x847A062E
SIG_ADDR = FUNNEL - 2            # aligned reads
SIG = (0x4A4081FF, 0x3A14B570, 0x4605460C, 0x68504601)
EGL_WAIT_CLIENT = 0x847A2B1E
CACHE_CLEAN = 0x842D0340         # ARM: r0 = start, r1 = length
CACHE_ICACHE = 0x842D0568        # ARM: no argument
LOW = 0x7FFFFFFF                 # mask to the low alias

LCD_REC = 0x07FEC898 + 0x2C      # -> record; +4 = EGL surface

STATUS = gh.STATUS
STATUS_MAGIC = 0x50525354

OUT_BIN = "payload_persist.bin"
OUT_NOVA = "NOVA_PERSIST.BIN"

W, H, RAW = gh.render(gh.TEXT)
OFF = (gh.OSD_H - H) // 2 * gh.STRIDE_1280 + (gh.OSD_W - W) // 2 * 4


def bl_bytes(at: int, target: int) -> bytes:
    g = Gen(at)
    g.a.b_w(target)
    hw1, hw2 = struct.unpack("<HH", g.a.buf)
    raw = struct.pack("<HH", hw1, hw2 | 0x4000)      # b.w T4 -> bl T1
    got = next(g.md.disasm(raw, at))
    if (got.mnemonic, got.op_str) != ("bl", f"#{target:#x}"):
        raise SystemExit(f"bl encoding failed {at:#x} -> {target:#x}")
    return raw


def call(g: Gen, target: int) -> None:
    g.a._emit(bl_bytes(g.pc(), target), f"bl {target:#x}")


def save(g: Gen) -> None:
    g.a.push(["r3", "lr"])                            # r3: SP stays a multiple of 8
    g.a.push([f"r{i}" for i in range(8)])


def restore(g: Gen) -> None:
    g.a.pop([f"r{i}" for i in range(8)])
    g.a._emit(struct.pack("<HH", 0xE8BD, 0x4008), "pop.w {r3, lr}")


def dsb(g: Gen) -> None:
    g.a._emit(struct.pack("<HH", 0xF3BF, 0x8F4F), "dsb sy")


def bump(g: Gen, off: int) -> None:
    """Counter [r4+off] += 1; destroys r1."""
    g.a.ldr_imm("r1", "r4", off)
    g.a.adds_imm8("r1", 1)
    g.a.str_imm("r1", "r4", off)


class Hook(NamedTuple):
    """An aligned `bl` to hook, with what must be checked before."""
    site: int
    word: int                                         # original bl
    target: int
    sigs: tuple[tuple[int, tuple[int, ...]], ...]     # (aligned address, words)
    codes: tuple[int, int, int]                       # verdicts: bl, signature, read-back
    status: tuple[int, int]                           # offsets: word found, word read back


def maintain(g: Gen, ranges: list[tuple[int, int]]) -> None:
    """Cleans the ranges, then invalidates the instruction caches of the 4 CPUs."""
    a = g.a
    g.ldr_lit("r7", "clean", CACHE_CLEAN)
    for start, length in ranges:
        g.ldr_lit("r0", f"a{start:x}", start)
        g.ldr_lit("r1", f"len{start:x}", length)
        a.blx_reg("r7")
    g.ldr_lit("r7", "icache", CACHE_ICACHE)
    a.blx_reg("r7")
    a.movs("r0", 0)
    a._emit(struct.pack("<HH", 0xEE07, 0x0F11), "mcr p15, #0, r0, c7, c1, #0")
    a._emit(struct.pack("<HH", 0xEE07, 0x0FD1), "mcr p15, #0, r0, c7, c1, #6")
    dsb(g)
    a._emit(struct.pack("<HH", 0xF3BF, 0x8F6F), "isb sy")


def boot(g: Gen, magic: int, hooks: list[Hook], code_len: int,
         init: dict[int, int] | None = None, code_first: bool = False) -> None:
    """Checks ALL the sites, then hooks them all. init: offset -> value.

    code_first makes the code coherent BEFORE it becomes reachable.
    """
    a = g.a
    save(g)
    g.ldr_lit("r4", "status", STATUS)
    g.ldr_lit("r1", "magic", magic)
    a.str_imm("r1", "r4", 0x00)
    a.movs("r1", 0)
    for off in (0x0C, 0x10, 0x14, 0x18, 0x1C):
        a.str_imm("r1", "r4", off)
    for off, value in (init or {}).items():
        g.ldr_lit("r1", f"init{value:x}", value)
        a.str_imm("r1", "r4", off)
    g.ldr_lit("r1", "wrapper", hooks[0].target)
    a.str_imm("r1", "r4", 0x20)

    for h in hooks:
        g.ldr_lit("r5", f"a{h.site:x}", h.site)
        a.ldr_imm("r1", "r5", 0)
        a.str_imm("r1", "r4", h.status[0])
        a.movs("r6", h.codes[0])
        g.ldr_lit("r2", f"word{h.site:x}", h.word)
        a.cmp_reg("r1", "r2")
        g.bc("ne", "verdict")
        a.movs("r6", h.codes[1])
        for addr, words in h.sigs:
            g.ldr_lit("r0", f"a{addr:x}", addr)
            for i, word in enumerate(words):
                a.ldr_imm("r1", "r0", i * 4)
                g.ldr_lit("r2", f"sig{addr + i * 4:x}", word)
                a.cmp_reg("r1", "r2")
                g.bc("ne", "verdict")

    code = (gh.PAYLOAD_BASE & LOW, code_len)
    if code_first:
        maintain(g, [code])
    for h in hooks:
        if len(hooks) > 1:                            # otherwise r5 = this site
            g.ldr_lit("r5", f"a{h.site:x}", h.site)
        g.ldr_lit("r1", f"new{h.site:x}", new_word(h))
        a.str_imm("r1", "r5", 0)
    sites = [(base, 4) for h in hooks for base in (h.site, h.site & LOW)]
    maintain(g, sites if code_first else sites + [code])

    for h in hooks:
        g.ldr_lit("r0", f"a{h.site & LOW:x}", h.site & LOW)
        a.ldr_imm("r1", "r0", 0)
        a.str_imm("r1", "r4", h.status[1])
        g.ldr_lit("r2", f"new{h.site:x}", new_word(h))
        a.movs("r6", h.codes[2])
        a.cmp_reg("r1", "r2")
        g.bc("ne", "verdict")
    a.movs("r6", 0)
    g.label("verdict")
    a.str_imm("r6", "r4", 0x04)
    restore(g)
    a.b_w(gh.EXIT)
    g.flush_pool(jump_over=False)


def new_word(h: Hook) -> int:
    return struct.unpack("<I", bl_bytes(h.site, h.target))[0]


def lcd_gate(g: Gen, other: str) -> None:
    """Goes on if r0 is the LCD surface, otherwise jumps to `other`; destroys r1."""
    g.ldr_lit("r1", "lcd_rec", LCD_REC)
    g.a.ldr_imm("r1", "r1", 0)
    g.a.cmp_imm("r1", 0)
    g.bc("eq", other)
    g.a.ldr_imm("r1", "r1", 4)
    g.a.cmp_reg("r1", "r0")
    g.bc("ne", other)


def buffers(g: Gen, data_addr: int, clear: bool = False) -> None:
    """Paints (or erases) the text in each buffer whose descriptor is valid.

    Erasing only touches the pixels of the text that are still white. Counts at
    [r4+0x14] (buffers) and [r4+0x18] (refused); destroys r0-r3 and r5-r7.
    """
    a = g.a
    t = "clear_" if clear else ""
    g.ldr_lit("r6", "desc", gh.DESC)
    a.movs("r7", 2)
    g.label(t + "next")
    a.ldr_imm("r0", "r6", 0x00)
    for off in (0x04, 0x08):
        a.ldr_imm("r1", "r6", off)
        a.cmp_reg("r0", "r1")
        g.bc("ne", t + "bad")
    for off, name, value in ((0x0C, "size", gh.SIZE_720P),
                             (0x10, "stride", gh.STRIDE_1280)):
        a.ldr_imm("r1", "r6", off)
        g.ldr_lit("r2", name, value)
        a.cmp_reg("r1", "r2")
        g.bc("ne", t + "bad")
    g.lsrs("r1", "r0", 28)                            # uncached alias 0x1xxxxxxx
    a.cmp_imm("r1", 1)
    g.bc("ne", t + "bad")

    g.ldr_lit("r1", "off", OFF)
    a.adds_reg("r0", "r0", "r1")
    g.ldr_lit("r2", "data", data_addr)
    g.ldr_lit("r3", "rows", H)
    g.label(t + "row")
    g.ldr_lit("r5", "width", W)
    g.label(t + "col")
    a.ldr_imm("r1", "r2", 0)
    a.cmp_imm("r1", 0)
    g.bc("eq", t + "skip")
    if clear:
        a.ldr_imm("r1", "r0", 0)
        a.adds_imm8("r1", 1)                          # 0xFFFFFFFF + 1 = 0
        g.bc("ne", t + "skip")
    a.str_imm("r1", "r0", 0)
    g.label(t + "skip")
    a.adds_imm8("r0", 4)
    a.adds_imm8("r2", 4)
    g.subs_i("r5", 1)
    g.bc("ne", t + "col")
    a.add_w_imm("r0", "r0", gh.STRIDE_1280 - W * 4)
    g.subs_i("r3", 1)
    g.bc("ne", t + "row")
    bump(g, 0x14)
    g.b(t + "cont")
    g.label(t + "bad")
    bump(g, 0x18)
    g.label(t + "cont")
    a.adds_imm8("r6", gh.DESC2_DELTA)
    g.subs_i("r7", 1)
    g.bc("ne", t + "next")
    dsb(g)                                            # pixels in DRAM before going on


def swap_hook(target: int) -> Hook:
    return Hook(SITE, SITE_WORD, target, ((SIG_ADDR, SIG),), (1, 2, 3), (0x08, 0x0C))


def build(at: dict[str, int], data_addr: int) -> Gen:
    g = Gen(gh.PAYLOAD_BASE)
    boot(g, STATUS_MAGIC, [swap_hook(at["wrapper"])], data_addr - gh.PAYLOAD_BASE)

    g.label("wrapper")
    save(g)
    g.ldr_lit("r4", "status", STATUS)
    bump(g, 0x10)
    lcd_gate(g, "other")
    call(g, EGL_WAIT_CLIENT)
    buffers(g, data_addr)
    g.b("out")
    g.label("other")
    bump(g, 0x1C)
    g.label("out")
    restore(g)
    g.a.b_w(FUNNEL)
    g.flush_pool(jump_over=False)
    g.resolve()
    return g


def assemble(build) -> tuple[bytes, Gen]:
    """Two passes: the first one fixes the addresses of the labels and of the text."""
    g = build(defaultdict(lambda: gh.PAYLOAD_BASE), gh.PAYLOAD_BASE)
    labels, size = dict(g.labels), len(g.a.buf)
    g = build(labels, gh.PAYLOAD_BASE + size)
    if (dict(g.labels), len(g.a.buf)) != (labels, size):
        raise SystemExit("unstable construction")
    return bytes(g.a.buf), g


def finish(code: bytes, g: Gen, hooks: list[Hook], want: list[tuple[str, str]],
           out_bin: str, out_nova: str) -> int:
    """Writes both files; want = expected external calls and jumps."""
    blob = code + RAW
    nova = gh.nova_wrap(blob)
    (HERE / out_bin).write_bytes(blob)
    (HERE / out_nova).write_bytes(nova)
    for name, data in ((out_bin, blob), (out_nova, nova)):
        print(f"{name}: {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    print(f"  text {gh.PAYLOAD_BASE + len(code):#x}, code {len(code)} bytes")
    for h in hooks:
        print(f"  site {h.site:#x} : {h.word:#010x} -> {new_word(h):#010x} (bl {h.target:#x})")

    def external(i) -> bool:
        if i.mnemonic in ("bl", "b.w"):
            return not 0 <= int(i.op_str[1:], 16) - gh.PAYLOAD_BASE < len(code)
        return i.mnemonic in ("blx", "bx", "svc")

    jumps = [(i.mnemonic, i.op_str) for i in gh.code_insns(code, g.pool_ranges)
             if external(i)]
    ok = True
    for name, cond in (
            ("exact exits and external calls", jumps == want),
            ("data aligned", len(code) % 4 == 0),
            ("body below the status and the 0x48000 ceiling",
             gh.PAYLOAD_BASE + len(blob) <= STATUS and len(blob) <= 0x48000)):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        ok &= cond
    return 0 if ok else 1


def main() -> int:
    code, g = assemble(build)
    want = ([("blx", "r7")] * 4 + [("b.w", f"#{gh.EXIT:#x}"),
            ("bl", f"#{EGL_WAIT_CLIENT:#x}"), ("b.w", f"#{FUNNEL:#x}")])
    return finish(code, g, [swap_hook(g.labels["wrapper"])], want, OUT_BIN, OUT_NOVA)


if __name__ == "__main__":
    sys.exit(main())
