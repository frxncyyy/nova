#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_keys_unicorn.py -- ownership of the navigation keys: the REAL menu installed on
the firmware's REAL key chain, with NOVA's task ABSENT.

Everything that runs here is real code: key_scan, tbl_lookup, the pad/lever helpers, the
copy of the glue, the queue 0x83FCD002, its edge machines, fn2, fn3 (sending intercepted), and
the complete installation of the menu (lx_entry: signatures, acre_tsk, hooking of both sites,
cache cleaning). NOVA's task is not started: its state is set directly in the
status (state/beat/kill) -- by design, the decision is made in the hook.

Scenarios: identical transmission with the menu closed; no navigation bit
transmitted with the menu open; shutter always transmitted, alone or combined; symmetry (key held
at the opening); closing with a key held; ceiling; silent task; kill; quick presses and
combinations; long pseudo-random sequence with invariants; registers and stack; cost.

Usage: python test/lx100ii/test_keys_unicorn.py   (after build_lx100ii.sh)
"""
import random
import struct
import sys
import time
from pathlib import Path

import unicorn
import unicorn.arm_const as ac

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "lx100ii_loader"))
import emu_keys as ek                      # noqa: E402
import gen_payload_stage2 as g2            # noqa: E402
import gen_payload_persist as gp          # noqa: E402

ROOT = HERE.parents[1]
MENU = (ROOT / "out/lx100ii/menu.bin").read_bytes()
SYM = {n: int(a, 16) for a, _t, n in (l.split() for l in (ROOT / "out/lx100ii/menu.sym").read_text().splitlines())}
ENTRY = g2.ENTRY
ST = 0x84BCF200
STATE, KILL, BEAT = 0x20, 0x1C, 0x24
CLOSEQ = 0x88
ACRE = 0x83F6B21C
TICKS = 0x05E74160
FIELDS = ("magic code swap_old swap_new key_old key_new task kill state beat loops scans mask "
          "opens keys lost swaps blits other refused frames ms ms_max blit_ms screen stack_free "
          "shown in_swap truth sent filters heldc forced latch closeq").split()
K = dict(up=0x8, down=0x10, right=0x20, left=0x40, trash=0x80, qmenu=0x200, ael=0x400,
         disp=0x800, set=0x1000, fn1=0x10000)
OWNED = 0x11EF8
SH = 0x3                                   # bits 0/1: shutter

ok = True


def check(name: str, cond: bool, extra: object = "") -> None:
    global ok
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{f'  {extra}' if extra != '' else ''}")
    ok &= bool(cond)


class Cam(ek.KeyCam):
    """Real firmware + real menu installed; NOVA's task is replaced by the status."""

    def __init__(self) -> None:
        super().__init__()
        self.poke(ENTRY, MENU)
        self.poke(0x842D0340, bytes.fromhex("1eff2fe1"))       # ARM bx lr (clean D)
        self.poke(0x842D0568, bytes.fromhex("1eff2fe1"))       # ARM bx lr (I-cache)
        self.poke(0x847A2B1E, bytes.fromhex("7047"))           # eglWaitClient
        self.ticks = 100000
        self.acre_tsk = None
        for a in (ACRE, ACRE & ek.LOW):
            self.mu.hook_add(unicorn.UC_HOOK_CODE, self.on_acre, begin=a, end=a)

    def on_acre(self, *_a) -> None:
        self.acre_tsk = struct.unpack("<6I", self.mu.mem_read(self.mu.reg_read(ac.UC_ARM_REG_R0), 24))
        self.mu.reg_write(ac.UC_ARM_REG_R0, 229)
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    # ---- status of the "task"
    def s(self, *names: str) -> tuple:
        v = dict(zip(FIELDS, struct.unpack(f"<{len(FIELDS)}I", self.peek(ST, len(FIELDS) * 4))))
        return tuple(v[n] for n in names) if len(names) > 1 else v[names[0]]

    def task(self, state: int, beat_age: int = 0, kill: int | None = None) -> None:
        self.poke(ST + STATE, struct.pack("<I", state))
        self.poke(ST + KILL, struct.pack("<I", self.s("kill") if kill is None else kill))
        self.poke(ST + BEAT, struct.pack("<I", self.ticks - beat_age))

    def boot(self) -> bool:
        self.task(0)
        mu = self.mu
        mu.reg_write(ac.UC_ARM_REG_SP, ek.STACK)
        mu.reg_write(ac.UC_ARM_REG_LR, ek.RET)
        mu.emu_start(ENTRY | 1, ek.RET, count=2_000_000)
        return mu.reg_read(ac.UC_ARM_REG_PC) == ek.RET

    # ---- one pass: the clock moves on by dt, the "task" keeps its heartbeat
    def step(self, kind: int = 0, scan: bool = True, dt: int = 10, state: int | None = None,
             beat_age: int = 0, kill: int | None = None) -> bool:
        self.ticks += dt
        self.poke(TICKS, struct.pack("<I", self.ticks))
        if state is not None:
            self.task(state, beat_age, kill)
        return self.pass_(kind, scan)

    def pos(self, key: str, down: bool) -> None:
        chan = ek.PAD if key in ek.PAD else ek.LEV1 if key in ek.LEV1 else ek.LEV2
        val = (chan[key] if down else 0) if key in chan else None
        if key in ek.PAD:
            self.poke(ek.KBS + 0x20, struct.pack("<H", ek.PAD[key] if down else 0))
        elif key in ek.LEV1:
            self.poke(ek.KBS + 0x22, struct.pack("<H", ek.LEV1[key] if down else 0))
        elif key in ek.LEV2:
            self.poke(ek.KBS + 0x24, struct.pack("<H", ek.LEV2[key] if down else 0))
        elif key == "fn1":
            self.poke(0x7F0AB008, struct.pack("<H", 0 if down else 2))

    def press(self, key: str, n: int, state: int | None = None, beat_age: int = 0) -> None:
        self.pos(key, True)
        for _ in range(n):
            self.step(state=state, beat_age=beat_age)

    def release(self, key: str, n: int, state: int | None = None, beat_age: int = 0) -> None:
        self.pos(key, False)
        for _ in range(n):
            self.step(state=state, beat_age=beat_age)

    def idle(self, n: int, state: int | None = None, beat_age: int = 0,
             kill: int | None = None) -> None:
        for _ in range(n):
            self.step(state=state, beat_age=beat_age, kill=kill)

    def edges(self) -> int:
        bits = 0
        for m in self.msgs:
            bits |= int.from_bytes(m[8:12], "little")
        self.msgs.clear()
        return bits

    def clear_keys(self) -> None:
        for k in K:
            self.pos(k, False)


def main() -> int:
    c = Cam()
    c.build_tables([K[k] for k in K])
    print("== installation (lx_entry on the real chain)")
    boot_ok = c.boot()
    check("lx_entry returns cleanly, code 0", boot_ok and c.s("code") == 0,
          f"return {boot_ok}, code {c.s('code')}, magic {c.s('magic'):#x}")
    word = struct.unpack("<I", c.peek(ek.KEYSITE, 4))[0]
    want = struct.unpack("<I", gp.bl_bytes(ek.KEYSITE, SYM["key_wrap"]))[0]
    check("key site hooked to key_wrap", word == want, f"word {word:#010x}")
    check("acre_tsk called, priority 180, our own stack",
          c.acre_tsk is not None and c.acre_tsk[3] == 180 and c.s("task") == 229)

    print("== menu closed: identical transmission")
    c.clear_keys()
    c.task(2, 0)
    c.idle(6, state=2)
    for k in K:
        c.press(k, 12, state=2)
        want = 0x300 if k == "qmenu" else K[k]
        hold = K[k] == 0x1000                                 # MENU/SET opens NOVA when held: replayed at the release
        check(f"closed: {k} {'held' if hold else 'passes'} (edge {want:#x})",
              c.s("truth") == K[k] and c.s("sent") == (0 if hold else K[k]) and c.edges() == (0 if hold else want))
        c.release(k, 16, state=2)
        if hold:
            check("closed: short set replayed at the release", c.edges() == want)
        check(f"closed: release {k}, back to rest", c.s("latch") == 0 and c.r32(ek.BLOCK) == 0)

    print("== menu open: the reserved bits never reach the queue")
    c.task(3, 0)
    c.idle(6, state=3)
    for k in K:
        c.press(k, 12, state=3)
        check(f"open: {k} masked for the queue (latch {K[k]:#x})",
              c.s("truth") == K[k] and c.s("sent") == 0 and c.s("latch") == K[k]
              and not (c.edges() & K[k]))
        c.release(k, 16, state=3)
        check(f"open: release {k} invisible, latch dropped",
              c.s("latch") == 0 and c.r32(ek.BLOCK) == 0 and not c.edges())

    print("== shutter: always transmitted, alone or combined")
    c.poke(0x7F083100, struct.pack("<H", 1 << 6))            # half-press: bit 0 of the mask (real camera)
    c.step(state=3)
    check("half-press passes (bit 0)", c.s("sent") & 1 and c.s("latch") == 0)
    c.press("up", 12, state=3)
    c.poke(0x7F083080, struct.pack("<H", 0))                 # + full press: bit 1 (active low)
    c.step(state=3)
    sent = c.s("sent")
    check("combined: shutter 0x3 passes, arrow masked",
          sent & SH == SH and not (sent & OWNED) and c.s("latch") == K["up"])
    c.poke(0x7F083100, struct.pack("<H", 0))
    c.poke(0x7F083080, struct.pack("<H", 1 << 5))
    c.release("up", 16, state=3)
    check("release: nothing left", c.r32(ek.BLOCK) == 0 and c.s("latch") == 0)
    check("half-press during the menu: closing requested", c.s("closeq") == 1)
    c.poke(ST + CLOSEQ, struct.pack("<I", 0))                # the "task" takes the request

    print("== symmetry: key held before the opening stays visible until its release")
    c.press("left", 12, state=2)                              # the camera sees the press
    c.task(3, 0)                                              # the menu opens, key held
    c.idle(8, state=3)
    check("held before the opening: not masked", c.s("latch") == 0 and c.s("sent") == K["left"])
    c.release("left", 16, state=3)
    check("release seen by the camera, nothing stuck", c.s("latch") == 0 and c.r32(ek.BLOCK) == 0)

    print("== closing with a key held: masked until the release")
    c.press("down", 12, state=3)
    check("open: down masked", c.s("latch") == K["down"] and c.s("sent") == 0)
    heldc0 = c.s("heldc")
    c.task(2, 0)                                               # closing, key held
    c.idle(10, state=2)
    check("closed with a key held: still masked, counted",
          c.s("latch") == K["down"] and c.s("sent") == 0 and c.s("heldc") == heldc0 + 1)
    c.release("down", 16, state=2)
    check("release after the closing: invisible, then free",
          c.s("latch") == 0 and c.r32(ek.BLOCK) == 0)

    print("== ceiling: a key is never blocked for good")
    c.press("right", 12, state=3)
    check("ceiling: masked before", c.s("latch") == K["right"])
    for _ in range(60):                                       # 60 * 100 ms = 6 s > 5 s
        c.step(dt=100, state=3)
    check("ceiling exceeded: forced release, the key goes back to the camera",
          c.s("forced") >= 1 and c.s("latch") == 0 and c.s("sent") == K["right"])
    c.release("right", 16, state=3)
    check("rest after the ceiling", c.r32(ek.BLOCK) == 0 and c.s("latch") == 0)

    print("== silent task: the keys come back on their own")
    f0 = c.s("forced")
    c.press("set", 12, state=3)
    check("silent: masked before", c.s("latch") == K["set"])
    c.idle(2, state=3, beat_age=2000)                         # heartbeat stopped > 1.5 s
    check("heartbeat stopped: immediate release",
          c.s("latch") == 0 and c.s("sent") == K["set"] and c.s("forced") == f0 + 1)
    c.release("set", 16, state=3)
    check("rest after the silent task", c.r32(ek.BLOCK) == 0 and c.s("latch") == 0)

    print("== kill switch: kill gives everything back at once")
    c.press("trash", 12, state=3)
    check("kill: masked before", c.s("latch") == K["trash"])
    c.idle(2, state=3, kill=2)
    check("kill: immediate release", c.s("latch") == 0 and c.s("sent") == K["trash"])
    c.release("trash", 16, state=3)
    c.poke(ST + KILL, struct.pack("<I", 0))                  # kill cleared for what follows
    c.idle(4, state=3)

    print("== quick presses and combinations")
    # one position per channel: pad (kb+0x20), lever 1 (kb+0x22), lever 2 (kb+0x24), Fn1 line
    for keys in (("up", "ael"), ("down", "qmenu", "fn1"), ("left", "set", "ael", "fn1")):
        c.clear_keys()
        for k in keys:
            c.pos(k, True)
        c.idle(8, state=3)
        want_latch = 0
        for k in keys:
            want_latch |= K[k]
        check(f"combination masked: {'+'.join(keys)}",
              c.s("sent") == 0 and c.s("latch") == want_latch and not (c.edges() & want_latch))
        for k in keys:
            c.pos(k, False)
        c.idle(16, state=3)
    c.clear_keys()
    c.idle(8, state=3)
    check("after the bursts: nothing stuck", c.s("latch") == 0 and c.r32(ek.BLOCK) == 0)

    print("== long pseudo-random sequence with invariants")
    rng = random.Random(20261215)
    keys = list(K)
    bad = 0
    for it in range(400):
        state = rng.choice((2, 2, 3, 3, 3, 3))
        c.task(state, 0)
        c.clear_keys()
        picks = rng.sample(keys, rng.randrange(0, 4))
        for k in picks:
            c.pos(k, True)
        c.idle(2, state=state)
        latch, sent = c.s("latch"), c.s("sent")
        if latch & ~OWNED:
            bad += 1                                          # latch outside the reserved bits
        if state == 3 and sent & OWNED & ~latch:
            bad += 1                                          # reserved bit without a latch that passes
        for k in picks:
            c.pos(k, False)
        c.idle(2, state=state)
        if it % 40 == 0:
            c.task(2, 0)
            c.clear_keys()
            c.idle(20, state=2)                               # regular return to rest
            if c.s("latch") != 0 or c.r32(ek.BLOCK) != 0 or c.s("sent") != 0:
                bad += 1
    check("400 draws: nothing passes, nothing sticks", bad == 0, f"{bad} anomaly(ies)")

    print("== registers and stack: the hook hands back unchanged")
    c.clear_keys()
    c.task(2, 0)
    c.idle(4, state=2)
    mu = c.mu
    saved = [mu.reg_read(ac.UC_ARM_REG_R4 + i) for i in range(4)]
    c.press("up", 3, state=2)
    okregs = all(mu.reg_read(ac.UC_ARM_REG_R4 + i) == saved[i] for i in range(4))
    check("r4-r7 intact across the passes", okregs)
    check("each pass returns cleanly (SP/PC)",
          all(c.step(state=2) for _ in range(3)))

    print("== cost per pass (emulation, for information)")
    c.clear_keys()
    c.task(2, 0)
    for _ in range(8):
        c.step(state=2)
    t = time.perf_counter()
    for _ in range(60):
        c.step(state=2)
    closed = (time.perf_counter() - t) / 60
    c.pos("ael", True)
    c.idle(12, state=3)
    t = time.perf_counter()
    for _ in range(60):
        c.step(state=3)
    opened = (time.perf_counter() - t) / 60
    c.pos("ael", False)
    print(f"  pass closed {closed*1e3:.2f} ms emul; open+filter {opened*1e3:.2f} ms emul")
    check("moderate cost of the filter per pass (< x1.4)", opened < closed * 1.4,
          f"ratio {opened/closed:.2f}")

    print()
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
