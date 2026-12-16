#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_payload_toggle_unicorn.py -- harness of the AF/AE LOCK toggle.

Uses the simulated camera of test_payload_persist_unicorn.py. In addition, runs
the REAL key handler 0x83FCD9D2 (so the replaced `bl` 0x83FCDA60) and
its real memcpy. Simulated: the hardware scan 0x83FCD68E (writes the mask) and
0x83FCD002 (destroys r0-r3, r12).

Interleavings between cores are replayed by starting the key task in the
middle of the wrapper; neither caches nor real parallelism are modelled.

Usage: python test_payload_toggle_unicorn.py
"""
from __future__ import annotations

import struct
import sys

import unicorn
import unicorn.arm_const as ac

import gen_payload_hello as gh
import gen_payload_persist as gp
import gen_payload_toggle as gt
import test_payload_persist_unicorn as tp
from test_payload_persist_unicorn import BUFS, LIVE, R0, R4, STACK, check, ui, with_text

BLOB = (tp.HERE / gt.OUT_BIN).read_bytes()
CODE_LEN = len(BLOB) - len(gp.RAW)
GLUE, SCAN = 0x83FCD9D2, 0x83FCD68E
CTX_FULL = 0x05E694A4 + 0x28     # scan forced for r0 = 1 as well
KEY = 1 << gt.KEY_BIT
LEN = 0x50
CODE, SEEN2, BACK2 = 0x04, 0x24, 0x28
WHITE = b"\xff" * 4


def holes(buf: bytes) -> bytes:
    """UI after a text was painted then erased: 0 under the letters."""
    out = bytearray(buf)
    for i in range(0, len(gp.RAW), 4):
        if gp.RAW[i]:
            y, x = divmod(i // 4, gp.W)
            at = gp.OFF + y * gh.STRIDE_1280 + x * 4
            out[at:at + 4] = bytes(4)
    return bytes(out)


class Cam(tp.Cam):
    labels: dict[str, int] = {}

    def __init__(self, low: bool = False) -> None:
        super().__init__(low, BLOB)
        self.mask = 0
        self.calls: list[tuple] = []
        self.poke(SCAN, bytes.fromhex("7047"))
        for base in (0x05E69000, 0x06171000, 0x7F083000):
            self.mu.mem_map(base, 0x1000)
        for addr, fn in ((SCAN, self.on_scan), (gt.KEY_FUNC, self.on_key)):
            for a in (addr, addr & gp.LOW):
                self.mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)

    def on_scan(self, *_a) -> None:
        self.mu.mem_write(gt.KEY_MASK, struct.pack("<2I", self.mask, 0))
        self.clobber()

    def on_key(self, *_a) -> None:
        self.calls.append((*self.regs(R0, 3), self.regs(R4, 4),
                           self.mu.reg_read(ac.UC_ARM_REG_R8),
                           self.mu.reg_read(ac.UC_ARM_REG_SP),
                           self.mu.reg_read(ac.UC_ARM_REG_LR)))
        self.clobber()
        # return without changing the entry, whose bytes are checked at start-up
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    def poll(self, *masks: int, kind: int = 0) -> None:
        """One complete pass of the key task per mask."""
        for self.mask in masks:
            self.start(GLUE, [kind, *tp.ARGS[1:]], tp.RET | 1, tp.RET)
            self.alive = (self.mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET
                          and self.mu.reg_read(ac.UC_ARM_REG_SP) == STACK
                          and self.regs(R4, 4) == LIVE)
            if not self.alive:
                check("key handling finished", False)

    def press(self, n: int = 12) -> None:
        self.poll(0, 0, *[KEY] * n, 0, 0)

    def word(self, off: int) -> int:
        return int.from_bytes(self.peek(gp.STATUS + off, 4), "little")

    def words(self, *offs: int) -> tuple[int, ...]:
        return tuple(self.word(o) for o in offs)

    def bufs(self) -> list[bytes]:
        return [bytes(self.mu.mem_read(b, tp.SIZE)) for b in BUFS]

    def fill(self, data: bytes) -> None:
        for base in BUFS:
            self.mu.mem_write(base, data)


def booted(low: bool = False) -> Cam:
    c = Cam(low)
    c.boot()
    return c


def toggles(c: Cam) -> tuple[int, ...]:
    return c.words(gt.VISIBLE, gt.TOGGLES)


def boot_and_swap(low: bool) -> Cam:
    c = Cam(low)
    before = c.peek(tp.WIN, tp.WIN_SIZE)
    c.boot()
    tp.check_boot_exit(c)
    wrapper = c.word(0x20)
    stores = [w for w in c.writes if (w[0] | 0x80000000) & ~3 in (gp.SITE, gt.KEY_SITE)]
    check("two 32-bit stores, one per site",
          stores == [(gp.SITE, 4), (gt.KEY_SITE, 4)])
    news = {gp.SITE: c.peek(gp.SITE, 4), gt.KEY_SITE: c.peek(gt.KEY_SITE, 4)}
    check("exact `bl` of the wrapper", news[gp.SITE] == gp.bl_bytes(gp.SITE, wrapper))
    want = bytearray(before)
    for a, b in (*news.items(), (gp.STATUS, c.peek(gp.STATUS, LEN))):
        want[a - tp.WIN:a - tp.WIN + len(b)] = b
    check("only the two bl and the status change",
          c.peek(tp.WIN, tp.WIN_SIZE) == bytes(want))
    check("complete status", struct.unpack("<20I", c.peek(gp.STATUS, LEN)) == (
        gt.STATUS_MAGIC, 0, gp.SITE_WORD, int.from_bytes(news[gp.SITE], "little"),
        0, 0, 0, 0, wrapper, gt.KEY_WORD, int.from_bytes(news[gt.KEY_SITE], "little"),
        1, 0, 0, KEY, 0, 0, 0, 0, 0))
    old = gp.SITE_WORD.to_bytes(4, "little")
    new = news[gp.SITE]
    check("caches: code before the stores, then both sites through both aliases",
          c.log == [("clean", gh.PAYLOAD_BASE & gp.LOW, CODE_LEN, old), ("icache",)]
          + [("clean", a, 4, new) for s in (gp.SITE, gt.KEY_SITE) for a in (s, s & gp.LOW)]
          + [("icache",)])
    for n in range(2):
        c.present()
        seen = tp.check_present(c, tp.SCR, tp.REC, tp.SURF)
        check("GPU wait before the funnel, SP multiple of 8",
              [e[0] for e in c.log] == ["wait", "funnel", "swap"] and c.log[0][1] == 0)
        check("visible: two exact buffers", seen == [with_text(ui(n))] * 2)
    check("counters", c.status()[4:8] == (2, 4, 0, 0))
    return c


def keys(c: Cam) -> None:
    print("  -- exact state on entry to 0x83FCD002")
    for kind, full in ((0, 0), (1, 0), (1, 1)):
        c.mu.mem_write(CTX_FULL, struct.pack("<I", full))
        c.calls.clear()
        c.poll(0, kind=kind)
        # r4 = mask, r5 = context, r6 = 1; only the light path changes r7
        (r0, r1, r2, r47, r8, sp, lr), = c.calls
        r7 = LIVE[3] if kind == 0 or full else 0x7F083000
        check(f"message {kind}, forced {full} : r0-r2, r4-r8, SP, lr",
              (r0, r1, r2, r8) == (0x06171DA4, 0x06171D54, kind, kind)
              and r47 == [0x06171D54, 0x05E694A4, 1, r7]
              and sp == STACK - 32 and lr == gt.KEY_SITE + 4 & c.alias | 1
              and c.alive)
    c.mu.mem_write(CTX_FULL, bytes(4))

    print("  -- one press hides, another shows, without a swap in between")
    white = bytearray(with_text(ui(1)))
    white[0:4] = WHITE                                # UI white outside the text
    inside = gp.OFF + next(i for i in range(0, len(gp.RAW), 4) if gp.RAW[i])
    white[inside:inside + 4] = b"\x11\x22\x33\x44"    # redrawn by the UI under the text
    c.fill(bytes(white))
    c.press()
    want = bytearray(holes(ui(1)))
    want[0:4] = WHITE
    want[inside:inside + 4] = b"\x11\x22\x33\x44"
    check("hidden: 1 toggle for 12 readings", toggles(c) == (0, 1))
    check("only the text pixels still white go to 0", c.bufs() == [bytes(want)] * 2)
    c.press()
    want[inside:inside + 4] = WHITE
    check("shown: text painted again at once, UI kept",
          toggles(c) == (1, 2) and c.bufs() == [with_text(bytes(want))] * 2)
    c.press()
    check("counters of the key", c.words(gt.KEY_BUFS, gt.KEY_BUFS + 4) == (6, 0)
          and c.status()[4:8] == (2, 4, 0, 0))

    print("  -- hidden, then swaps")
    c.present()
    seen = tp.check_present(c, tp.SCR, tp.REC, tp.SURF)
    check("no text", seen == [ui(2)] * 2 and c.word(gt.PAINTED) == 0)
    n = c.word(0x14)
    marked = bytearray(ui(3))
    marked[inside:inside + 4] = WHITE
    real_ui = tp.ui
    tp.ui = lambda _n: bytes(marked)
    c.present()
    tp.ui = real_ui
    seen = tp.check_present(c, tp.SCR, tp.REC, tp.SURF)
    check("then the UI is not touched any more, not even its white",
          seen == [bytes(marked)] * 2 and c.word(0x14) == n)
    c.press()
    c.present()
    check("shown again at the next swap",
          tp.check_present(c, tp.SCR, tp.REC, tp.SURF) == [with_text(ui(4))] * 2)


def debounce() -> None:
    print("\n[debouncing]")
    for name, masks, want in (
            ("short press of two readings", (0, 0, KEY, KEY, 0, 0), 1),
            ("key held for 200 readings", (0, 0, *[KEY] * 200), 1),
            ("glitch of one reading", (0, 0, KEY, 0, 0, KEY, 0, 0), 0),
            ("gap of one reading during the press", (0, 0, KEY, KEY, 0, KEY, KEY, 0, 0), 1),
            ("bounces at the start and at the end", (0, 0, KEY, 0, KEY, KEY, 0, KEY, 0, 0), 1),
            ("held at start-up", (KEY,) * 50, 0),
            ("held at start-up with a gap", (KEY, 0, KEY, KEY), 0),
            ("first reading at 0, then held", (0, KEY, KEY), 0),
            ("held at start-up, released, pressed", (KEY, KEY, KEY, 0, 0, KEY, KEY), 1),
            ("other keys", tuple(m for b in range(32) if b != gt.KEY_BIT
                                     for m in (0, 0, 1 << b, 1 << b)), 0),
            ("all the others together", (0, 0, *[0xFFFFFFFF ^ KEY] * 5), 0),
            ("with another key held", (8, 8, 8 | KEY, 8 | KEY, 8, 8), 1)):
        c = booted()
        c.poll(*masks)
        check(name, toggles(c) == (1 ^ want & 1, want)
              and c.words(gt.POLLS, gt.LAST) == (len(masks), masks[-1]))

    c = booted()
    c.poll(0, 0, KEY)
    c.poll(KEY, KEY, KEY, kind=1)                     # old mask, not a reading
    check("messages without a scan: no second reading", toggles(c) == (1, 0))
    c.poll(KEY)
    check("next fresh reading: toggles", toggles(c) == (0, 1))


def gates() -> None:
    print("\n[key while the LCD is not active: only the flag changes]")
    for name in ("before any swap", "last swap = TV", "LCD without a record"):
        c = booted()
        if name != "before any swap":
            c.present()
        if "TV" in name:
            c.present(tp.SCR_TV)
        if "without" in name:
            c.mu.mem_write(gp.LCD_REC, bytes(4))
        c.fill(with_text(ui(7)))
        c.press()
        check(name, toggles(c) == (0, 1) and c.bufs() == [with_text(ui(7))] * 2
              and c.words(gt.KEY_BUFS, gt.KEY_BUFS + 4) == (0, 0))

    print("\n[invalid descriptor during a toggle]")
    for desc in (0, 1):
        for off, value in ((4, 0x19000000), (8, 0x19000000), (0x0C, 0x1000), (0x10, 0x1404)):
            c = booted()
            c.present()
            c.mu.mem_write(gh.DESC + desc * gh.DESC2_DELTA + off, struct.pack("<I", value))
            c.press()
            hid = c.bufs()
            c.fill(ui(5))
            c.press()
            shown = c.bufs()
            check(f"descriptor {desc}, field +{off:#x}",
                  hid[desc] == with_text(ui(0)) and hid[1 - desc] == holes(ui(0))
                  and shown[desc] == ui(5) and shown[1 - desc] == with_text(ui(5))
                  and c.words(gt.KEY_BUFS, gt.KEY_BUFS + 4) == (2, 2))


def race(name: str, shown: bool, at: str) -> None:
    """Plays a complete press of the key task in the middle of the wrapper.

    The context of the GUI is saved; its stack is copied back afterwards.
    """
    c = booted()
    c.present()
    c.poll(0, 0)
    if not shown:                                     # hidden, `painted` still at 1
        c.press()
    start = shown
    routine = c.labels[at]
    fired = []

    def intrude(mu, addr, size, _ud) -> None:
        if not fired and mu.reg_read(ac.UC_ARM_REG_SP) < STACK:
            fired.append(addr)
            mu.emu_stop()

    h = c.mu.hook_add(unicorn.UC_HOOK_CODE, intrude, begin=routine, end=routine + 1)
    c.start(tp.CALLER, [tp.SCR, *tp.ARGS[1:]], tp.RET | 1, tp.RET)
    c.mu.hook_del(h)
    ctx = c.mu.context_save()
    stack = bytes(c.mu.mem_read(STACK - 0x200, 0x200))
    pc = c.mu.reg_read(ac.UC_ARM_REG_PC)
    log = list(c.log)
    c.poll(0, 0, KEY, KEY)
    c.mu.context_restore(ctx)
    c.mu.mem_write(STACK - 0x200, stack)
    c.log[:] = log
    c.mu.emu_start(pc | 1, tp.RET, count=6_000_000)
    check(f"{name}: interruption inside the wrapper",
          fired == [routine] and c.word(gt.VISIBLE) == (not start)
          and c.mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET)
    stale = c.bufs()[0]
    tp_ui, tp.ui = tp.ui, lambda _n: stale            # worst case: the UI redraws nothing
    c.present()
    tp.ui = tp_ui
    got = c.bufs()
    white = [sum(b[gp.OFF + (i // 4 // gp.W) * gh.STRIDE_1280 + (i // 4 % gp.W) * 4:][:4] == WHITE
                 for i in range(0, len(gp.RAW), 4) if gp.RAW[i]) for b in got]
    total = sum(1 for i in range(0, len(gp.RAW), 4) if gp.RAW[i])
    check(f"{name}: the next swap follows `visible`",
          white == [total if not start else 0] * 2)


def refused(name: str, addr: int, code: int) -> None:
    c = Cam()
    c.poke(addr, bytes([c.peek(addr, 1)[0] ^ 1]))
    before = bytearray(c.peek(tp.WIN, tp.WIN_SIZE))
    c.boot()
    before[gp.STATUS - tp.WIN:gp.STATUS - tp.WIN + LEN] = c.peek(gp.STATUS, LEN)
    check(f"{name}: code {code}, no site written, clean exit",
          c.word(CODE) == code and not c.log
          and c.peek(tp.WIN, tp.WIN_SIZE) == bytes(before)
          and c.mu.reg_read(ac.UC_ARM_REG_PC) == gh.EXIT
          and c.regs(R0, 4) == tp.ARGS and c.regs(R4, 4) == LIVE
          and c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK)


def main() -> int:
    code, g = gp.assemble(gt.build)
    check("the file matches the generator", BLOB == code + gp.RAW)
    Cam.labels = g.labels
    for low in (False, True):
        print(f"\n[nominal] run through the alias {'BAS' if low else 'HAUT'}")
        keys(boot_and_swap(low))
    debounce()
    gates()

    print("\n[key / GUI race]")
    race("hide while the GUI is about to paint", True, "paint")
    race("show while the GUI is about to erase", False, "clear")

    print("\n[refusals: a difference at one site, neither is written]")
    refused("swap bl", gp.SITE, 1)
    for i in range(4):
        refused(f"funnel, word {i}", gp.SIG_ADDR + 4 * i + 2, 2)
    refused("key bl", gt.KEY_SITE, 4)
    for addr, words in gt.KEY_SIGS:
        for i in range(len(words)):
            refused(f"key code {addr + 4 * i:#x}", addr + 4 * i, 5)

    for desc in (0, 1):
        for off, words in ((4, (0x19000000,)), (8, (0x19000000,)), (0x0C, (0x1000,)),
                           (0x10, (gh.STRIDE_1280 + 4,)), (0, (0, 0, 0))):
            tp.bad_desc(f"swap, field +{off:#x}", desc, off, words, Cam)

    print("\n[TV screen and LCD without a record: swap]")
    for lost in (False, True):
        c = booted()
        if lost:
            c.mu.mem_write(gp.LCD_REC, bytes(4))
        c.fill(ui(9))
        c.present(tp.SCR_TV)
        seen = tp.check_present(c, tp.SCR_TV, tp.REC_TV, tp.SURF_TV)
        check("nothing painted, other = 1",
              seen == [ui(9)] * 2 and c.status()[4:8] == (1, 0, 0, 1))

    print("\nRESULT:", "PASS" if tp.ok else "FAIL")
    return 0 if tp.ok else 1


if __name__ == "__main__":
    sys.exit(main())
