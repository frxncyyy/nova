#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_payload_toggle.py -- the AF/AE LOCK key shows / hides "HELLO WORLD".

Takes gen_payload_persist.py (start-up, LCD filter, painting) and adds a
second hook. The words of BOTH sites are checked before any write.

Key site: `bl 0x83FCD002` at 0x83FCDA60
---------------------------------------
Only caller of 0x83FCD002, on the common path of the handler 0x83FCD9D2, after
the mask is written (r1 = 0x06171D54). r2 = type of message:
  0 = periodic message (about 10 ms): complete scan, fresh mask;
  1 = other message: may skip the scan, the key mask is then
      OLD. KEYHOOK ignores it, otherwise the debouncing would count the same
      reading twice.

KEYHOOK: two identical readings in a row validate a state. Valid release ->
armed; valid press AND armed -> toggles, disarms. Key held at start-up:
never armed, so nothing. The key is NOT swallowed.

Concurrency (key task / GUI task, possibly on different cores)
--------------------------------------------------------------
Each word has only ONE writer. `visible`: keys. `painted`: GUI. If the GUI read
visible = 1 and paints while the key erases, `painted` stays at 1 and
the next swap erases once. So the picture follows `visible` at the latest at
the next LCD swap. The key task only touches the buffers if the last
swap was for the LCD and if its record exists; otherwise only
`visible` changes. It never calls eglWaitClient.

Status 0x84BCF000 (+00..+20: as PERSIST, magic 0x5447474C "TGGL")
-----------------------------------------------------------------
  +04 extra codes: 4 unexpected key bl, 5 unexpected key code,
      6 different read-back of the key site
  +24 word found at the key site   +28 word read back through the low alias
  +2C visible                      +30 toggles
  +34 passes in KEYHOOK            +38 last fresh mask (0x400 at start)
  +3C armed                        +40 painted by the GUI
  +44 last swap = LCD              +48 buffers handled by the key
  +4C descriptors refused at the key

Produces: payload_toggle.bin and NOVA_TOGGLE.BIN (goes on the card as NOVA.BIN).

Usage: python gen_payload_toggle.py
"""
from __future__ import annotations

import sys

import gen_payload_hello as gh
import gen_payload_persist as gp
from gen_stub_copier_pb1 import Gen

KEY_SITE = 0x83FCDA60
KEY_WORD = 0xFACFF7FF            # bl 0x83fcd002
KEY_FUNC = 0x83FCD002
KEY_MASK = 0x06171D54
KEY_SIGS = (
    (KEY_SITE - 8, (0x46424945, 0x0050F101)),        # ldr r1, =mask ; mov r2, r8 ; add.w r0
    (KEY_SITE + 4, (0x24006AA8,)),
    (0x83FCDB70, (KEY_MASK,)),                       # literal of the ldr r1
    (KEY_FUNC - 2, (0xE92DBD10, 0x460447F0, 0x460D6B00, 0x81D4F8DF)),
)
KEY_BIT = 10                     # 0x400 = AF/AE LOCK

STATUS_MAGIC = 0x5447474C
VISIBLE, TOGGLES, POLLS, LAST = 0x2C, 0x30, 0x34, 0x38
ARMED, PAINTED, ON_LCD, KEY_BUFS = 0x3C, 0x40, 0x44, 0x48
INIT = {VISIBLE: 1, TOGGLES: 0, POLLS: 0, LAST: 1 << KEY_BIT, ARMED: 0,
        PAINTED: 0, ON_LCD: 0, KEY_BUFS: 0, KEY_BUFS + 4: 0, 0x24: 0, 0x28: 0}

OUT_BIN = "payload_toggle.bin"
OUT_NOVA = "NOVA_TOGGLE.BIN"


def hooks(at: dict[str, int]) -> list[gp.Hook]:
    return [gp.swap_hook(at["wrapper"]),
            gp.Hook(KEY_SITE, KEY_WORD, at["keyhook"], KEY_SIGS, (4, 5, 6), (0x24, 0x28))]


def put(g: Gen, off: int, value: int) -> None:
    g.a.movs("r1", value)
    g.a.str_imm("r1", "r4", off)


def jump_if_zero(g: Gen, off: int, label: str) -> None:
    g.a.ldr_imm("r1", "r4", off)
    g.a.cmp_imm("r1", 0)
    g.bc("eq", label)


def build(at: dict[str, int], data_addr: int) -> Gen:
    g = Gen(gh.PAYLOAD_BASE)
    a = g.a
    gp.boot(g, STATUS_MAGIC, hooks(at), data_addr - gh.PAYLOAD_BASE, INIT, code_first=True)

    g.label("wrapper")
    gp.save(g)
    g.ldr_lit("r4", "status", gp.STATUS)
    gp.bump(g, 0x10)
    gp.lcd_gate(g, "other")
    put(g, ON_LCD, 1)
    gp.call(g, gp.EGL_WAIT_CLIENT)
    jump_if_zero(g, VISIBLE, "hidden")                # read after the GPU wait
    put(g, PAINTED, 1)
    gp.call(g, at["paint"])
    g.b("out")
    g.label("hidden")
    jump_if_zero(g, PAINTED, "out")
    put(g, PAINTED, 0)
    gp.call(g, at["clear"])
    g.b("out")
    g.label("other")
    put(g, ON_LCD, 0)
    gp.bump(g, 0x1C)
    g.label("out")
    gp.restore(g)
    a.b_w(gp.FUNNEL)
    g.flush_pool(jump_over=False)

    g.label("keyhook")
    gp.save(g)
    g.ldr_lit("r4", "status", gp.STATUS)
    a.ldr_imm("r6", "r1", 0)                          # r1 = mask, checked argument
    gp.bump(g, POLLS)
    a.cmp_imm("r2", 0)
    g.bc("ne", "kout")
    a.ldr_imm("r5", "r4", LAST)
    a.str_imm("r6", "r4", LAST)
    for reg in ("r5", "r6"):
        g.lsls(reg, reg, 31 - KEY_BIT)
        g.lsrs(reg, reg, 31)
    a.cmp_reg("r5", "r6")
    g.bc("ne", "kout")
    a.cmp_imm("r6", 0)
    g.bc("ne", "pressed")
    put(g, ARMED, 1)
    g.b("kout")
    g.label("pressed")
    jump_if_zero(g, ARMED, "kout")
    put(g, ARMED, 0)
    gp.bump(g, TOGGLES)
    a.ldr_imm("r5", "r4", VISIBLE)
    g.subs_r("r5", "r6", "r5")                        # r6 = 1
    a.str_imm("r5", "r4", VISIBLE)
    gp.dsb(g)
    jump_if_zero(g, ON_LCD, "kout")
    g.ldr_lit("r1", "lcd_rec", gp.LCD_REC)
    a.ldr_imm("r1", "r1", 0)
    a.cmp_imm("r1", 0)
    g.bc("eq", "kout")
    a.adds_imm8("r4", KEY_BUFS - 0x14)                # counters of the key itself
    a.cmp_imm("r5", 0)
    g.bc("eq", "hide")
    gp.call(g, at["paint"])
    g.b("kout")
    g.label("hide")
    gp.call(g, at["clear"])
    g.label("kout")
    gp.restore(g)
    a.b_w(KEY_FUNC)
    g.flush_pool(jump_over=False)

    for name in ("paint", "clear"):                   # leaves: lr intact
        g.label(name)
        gp.buffers(g, data_addr, clear=name == "clear")
        a._emit(bytes.fromhex("7047"), "bx lr")
        g.flush_pool(jump_over=False)
    g.resolve()
    return g


def main() -> int:
    code, g = gp.assemble(build)
    want = ([("blx", "r7")] * 7 + [("b.w", f"#{gh.EXIT:#x}"),
            ("bl", f"#{gp.EGL_WAIT_CLIENT:#x}"), ("b.w", f"#{gp.FUNNEL:#x}"),
            ("b.w", f"#{KEY_FUNC:#x}"), ("bx", "lr"), ("bx", "lr")])
    return gp.finish(code, g, hooks(g.labels), want, OUT_BIN, OUT_NOVA)


if __name__ == "__main__":
    sys.exit(main())
