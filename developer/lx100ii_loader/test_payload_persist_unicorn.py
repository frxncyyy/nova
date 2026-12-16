#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_payload_persist_unicorn.py -- harness of the persistent "HELLO WORLD" payload.

Loads the REAL bytes of program and postboot1. The window 0x83000000 is
also mapped at the low alias 0x03000000 on the same host memory (Unicorn does not
model caches: real coherence is NOT proven here).

Really executed: payload, wrapper, caller 0x84794292 (so the replaced `bl`
0x847942A0) and funnel 0x847A062E. Simulated (they destroy r0-r3, r12):
cache routines, eglWaitClient, eglSwapBuffers and submit.

Usage: python test_payload_persist_unicorn.py
"""
from __future__ import annotations

import ctypes
import os
import struct
import sys
from collections.abc import Callable
from pathlib import Path

import unicorn
import unicorn.arm_const as ac

import gen_payload_hello as gh
import gen_payload_persist as gp

HERE = Path(__file__).resolve().parent
PLAIN = Path(os.environ.get("LX100II_ROOT", HERE.parents[1])) / "lx100ii_plain"
BLOB = (HERE / gp.OUT_BIN).read_bytes()

WIN, WIN_SIZE = 0x83000000, 0x2000000
CALLER = 0x84794292              # r0 = screen; contains the bl 0x847942A0
SWAP, SUBMIT = 0x847A4456, 0x847A00FC
SCR, REC, SURF = 0x07FEC898, 0x07FEC7E8, 0x097CA200
SCR_TV, REC_TV, SURF_TV = 0x07FEC8D0, 0x07FEC700, 0x097CB200
BUFS = (0x19A7C800, 0x19E00800)
SIZE = gh.SIZE_720P
STACK = 0x0F008000
RET = 0x0F000000
ARGS = [0x11110001, 0x22220002, 0x33330003, 0x44440004]
LIVE = [0xA4A40004, 0xA5A50005, 0xA6A60006, 0xA7A70007]
TRASH = 0xDEADBEEF
R0, R4 = ac.UC_ARM_REG_R0, ac.UC_ARM_REG_R4

ok = True


def check(name: str, cond: bool, extra: object = "") -> None:
    global ok
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{f'  {extra}' if extra != '' else ''}")
    ok &= bool(cond)


def ui(n: int) -> bytes:
    """Different UI content at each call, without zeros or white."""
    return struct.pack("<I", 0x10203080 + (n << 8)) * (SIZE // 4)


def with_text(buf: bytes) -> bytes:
    out = bytearray(buf)
    for y in range(gp.H):
        for x in range(gp.W):
            src = (y * gp.W + x) * 4
            if any(gp.RAW[src:src + 4]):
                at = gp.OFF + y * gh.STRIDE_1280 + x * 4
                out[at:at + 4] = gp.RAW[src:src + 4]
    return bytes(out)


class Cam:
    def __init__(self, low: bool = False, blob: bytes = BLOB) -> None:
        self.alias = gp.LOW if low else 0xFFFFFFFF
        self.ram = ctypes.create_string_buffer(WIN_SIZE)
        self.poke(0x83E30000, (PLAIN / "program.bin").read_bytes())
        self.poke(0x84790000, (PLAIN / "postboot1.bin").read_bytes())
        self.poke(gh.PAYLOAD_BASE, blob)
        for addr in (gp.CACHE_CLEAN, gp.CACHE_ICACHE):
            self.poke(addr, bytes.fromhex("1eff2fe1"))          # ARM bx lr
        for addr in (gp.EGL_WAIT_CLIENT, SWAP, SUBMIT):
            self.poke(addr, bytes.fromhex("7047"))              # Thumb bx lr

        mu = self.mu = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB)
        for base in (WIN, WIN & gp.LOW):
            mu.mem_map_ptr(base, WIN_SIZE, unicorn.UC_PROT_ALL,
                           ctypes.addressof(self.ram))
        for base, size in ((0x07E35000, 0x1000), (0x07FEC000, 0x1000),
                           (0x097BF000, 0x1000), (0x0F000000, 0x10000),
                           (0x19000000, 0x2000000)):
            mu.mem_map(base, size)
        mu.reg_write(ac.UC_ARM_REG_CPSR, 0x3F)                  # Thumb + SVC
        for scr, rec, surf in ((SCR, REC, SURF), (SCR_TV, REC_TV, SURF_TV)):
            mu.mem_write(scr + 0x2C, struct.pack("<I", rec))
            mu.mem_write(rec + 4, struct.pack("<I", surf))
        for i, base in enumerate(BUFS):
            mu.mem_write(gh.DESC + i * gh.DESC2_DELTA,
                         struct.pack("<5I", base, base, base, SIZE, gh.STRIDE_1280))

        self.log: list[tuple] = []
        self.writes: list[tuple[int, int]] = []
        self.frame = 0
        for addr, fn in ((gp.CACHE_CLEAN, self.on_clean), (gp.CACHE_ICACHE, self.on_icache),
                         (gp.EGL_WAIT_CLIENT, self.on_wait), (gp.FUNNEL, self.on_funnel),
                         (SWAP, self.on_swap), (SUBMIT, self.on_submit)):
            for a in (addr, addr & gp.LOW):
                mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)
        mu.hook_add(unicorn.UC_HOOK_MEM_WRITE, self.on_write)

    def poke(self, addr: int, data: bytes) -> None:
        data = data[:WIN + WIN_SIZE - addr]
        ctypes.memmove(ctypes.addressof(self.ram) + addr - WIN, data, len(data))

    def peek(self, addr: int, n: int) -> bytes:
        return self.ram[addr - WIN:addr - WIN + n]

    def regs(self, first: int, n: int) -> list[int]:
        return [self.mu.reg_read(first + i) for i in range(n)]

    def clobber(self, r0: int = TRASH) -> None:
        for i in range(1, 4):
            self.mu.reg_write(R0 + i, TRASH)
        self.mu.reg_write(R0, r0)
        self.mu.reg_write(ac.UC_ARM_REG_R12, TRASH)

    # ---- events
    def on_write(self, mu, access, addr, size, value, _ud) -> None:
        self.writes.append((addr, size))

    def on_clean(self, *_a) -> None:
        self.log.append(("clean", *self.regs(R0, 2), self.peek(gp.SITE, 4)))
        self.clobber()

    def on_icache(self, *_a) -> None:
        self.log.append(("icache",))
        self.clobber()

    def on_wait(self, *_a) -> None:
        # the pending GPU rendering reaches memory during the wait
        self.log.append(("wait", self.mu.reg_read(ac.UC_ARM_REG_SP) % 8))
        for base in BUFS:
            self.mu.mem_write(base, ui(self.frame))
        self.clobber(1)

    def on_funnel(self, *_a) -> None:
        self.log.append(("funnel", *self.regs(R0, 2), self.mu.reg_read(ac.UC_ARM_REG_SP),
                         self.regs(R4, 4), self.mu.reg_read(ac.UC_ARM_REG_LR)))

    def on_swap(self, *_a) -> None:
        self.log.append(("swap", self.mu.reg_read(R0 + 1),
                         [bytes(self.mu.mem_read(b, SIZE)) for b in BUFS]))
        self.clobber(1)

    def on_submit(self, *_a) -> None:
        self.frame += 1
        self.clobber(self.frame & 1)

    # ---- runs
    def start(self, pc: int, r: list[int], lr: int, until: int) -> None:
        self.log.clear()
        self.writes.clear()
        for i, v in enumerate(r):
            self.mu.reg_write(R0 + i, v)
        for i, v in enumerate(LIVE):
            self.mu.reg_write(R4 + i, v)
        self.mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        self.mu.reg_write(ac.UC_ARM_REG_LR, lr)
        self.mu.emu_start(pc & self.alias | 1, until, count=100_000_000)

    def boot(self) -> None:
        self.start(gh.PAYLOAD_BASE, ARGS, 0x84BE1235, gh.EXIT & self.alias)

    def present(self, scr: int = SCR) -> None:
        self.start(CALLER, [scr, *ARGS[1:]], RET | 1, RET)

    def status(self) -> tuple[int, ...]:
        return struct.unpack("<9I", self.peek(gp.STATUS, 36))


def check_boot_exit(c: Cam) -> None:
    mu = c.mu
    check("exit through 0x8411E0FC, r0-r7/SP/lr restored",
          mu.reg_read(ac.UC_ARM_REG_PC) == gh.EXIT & c.alias
          and c.regs(R0, 4) == ARGS and c.regs(R4, 4) == LIVE
          and mu.reg_read(ac.UC_ARM_REG_SP) == STACK
          and mu.reg_read(ac.UC_ARM_REG_LR) == 0x84BE1235)


def check_present(c: Cam, scr: int, rec: int, surf: int) -> list[bytes]:
    """Clean return into the caller; returns the buffers seen by eglSwapBuffers."""
    mu = c.mu
    fun = [e for e in c.log if e[0] == "funnel"]
    # at the bl: push {r3,r4,r5,lr} -> SP = STACK-16, r1 = SP, r4 = screen
    check("funnel reached once, exact r0/r1/SP/r4-r7/lr",
          fun == [("funnel", surf, STACK - 16, STACK - 16, [scr, *LIVE[1:]],
                   gp.SITE + 4 & c.alias | 1)])
    idx = struct.unpack("<H", mu.mem_read(rec + 0x0E, 2))[0]
    check("caller finished: index written, stack and registers given back",
          mu.reg_read(ac.UC_ARM_REG_PC) == RET and idx == c.frame & 1
          and mu.reg_read(ac.UC_ARM_REG_SP) == STACK and c.regs(R4, 4) == LIVE)
    swaps = [e for e in c.log if e[0] == "swap"]
    check("eglSwapBuffers receives the right surface", [e[1] for e in swaps] == [surf])
    return swaps[0][2]


def nominal(low: bool) -> None:
    c = Cam(low)
    before = c.peek(WIN, WIN_SIZE)
    c.boot()
    wrapper = c.status()[8]
    new = gp.bl_bytes(gp.SITE, wrapper)
    check_boot_exit(c)
    check("status", c.status() == (gp.STATUS_MAGIC, 0, gp.SITE_WORD,
                                   int.from_bytes(new, "little"), 0, 0, 0, 0, wrapper))
    want = bytearray(before)
    want[gp.SITE - WIN:gp.SITE - WIN + 4] = new
    want[gp.STATUS - WIN:gp.STATUS - WIN + 36] = c.peek(gp.STATUS, 36)
    check("only the bl and the status change", c.peek(WIN, WIN_SIZE) == bytes(want))
    check("bl replaced by ONE 32-bit store",
          [w for w in c.writes if (w[0] ^ gp.SITE) & gp.LOW & ~3 == 0] == [(gp.SITE, 4)])
    code_len = len(BLOB) - len(gp.RAW)
    check("caches: site, low site, low code, then I-cache, after the store",
          c.log == [("clean", gp.SITE, 4, new), ("clean", gp.SITE & gp.LOW, 4, new),
                    ("clean", gh.PAYLOAD_BASE & gp.LOW, code_len, new), ("icache",)])

    for n in range(3):
        print(f"  -- swap {n + 1} (UI painted again by the GPU during the wait)")
        c.present()
        seen = check_present(c, SCR, REC, SURF)
        check("GPU wait before the funnel, SP multiple of 8",
              [e[0] for e in c.log] == ["wait", "funnel", "swap"] and c.log[0][1] == 0)
        want_buf = with_text(ui(n))
        check("two exact buffers, UI kept between the letters",
              seen == [want_buf, want_buf])
    check("counters 3 calls / 6 buffers / 0 refused / 0 other",
          c.status()[4:8] == (3, 6, 0, 0))

    print("  -- TV surface: nothing is painted")
    for base in BUFS:
        c.mu.mem_write(base, ui(99))
    c.present(SCR_TV)
    seen = check_present(c, SCR_TV, REC_TV, SURF_TV)
    check("buffers intact, no added wait",
          seen == [ui(99)] * 2 and c.log[0][0] == "funnel")
    check("counter of the other surface", c.status()[4:8] == (4, 6, 0, 1))


def refused(name: str, addr: int, code: int) -> None:
    print(f"\n[refused] {name}")
    c = Cam()
    c.poke(addr, bytes([c.peek(addr, 1)[0] ^ 1]))
    before = c.peek(WIN, WIN_SIZE)
    c.boot()
    check_boot_exit(c)
    check(f"code {code}, no cache maintenance", c.status()[1] == code and not c.log)
    want = bytearray(before)
    want[gp.STATUS - WIN:gp.STATUS - WIN + 36] = c.peek(gp.STATUS, 36)
    check("nothing written outside the status", c.peek(WIN, WIN_SIZE) == bytes(want))


def bad_desc(name: str, desc: int, off: int, words: tuple[int, ...],
             cam: Callable[[], Cam] = Cam) -> None:
    print(f"\n[descriptor {desc}] {name}")
    c = cam()
    c.boot()
    c.mu.mem_write(gh.DESC + desc * gh.DESC2_DELTA + off,
                   struct.pack(f"<{len(words)}I", *words))
    c.present()
    seen = check_present(c, SCR, REC, SURF)
    check("refused buffer intact, the other painted",
          seen[desc] == ui(0) and seen[1 - desc] == with_text(ui(0)))
    stray = [w for w in c.writes if w[0] < WIN & gp.LOW]
    check("no write at the bottom of memory, counters 1/1",
          not stray and c.status()[4:8] == (1, 1, 1, 0))


def main() -> int:
    for low in (False, True):
        print(f"\n[nominal] run through the alias {'LOW 0x04' if low else 'HIGH 0x84'}")
        nominal(low)
    refused("different bl word", gp.SITE, 1)
    for i in range(4):
        refused(f"signature of the funnel, word {i}", gp.SIG_ADDR + 4 * i + 2, 2)
    for desc in (0, 1):
        bad_desc("second base different", desc, 4, (0x19000000,))
        bad_desc("third base different", desc, 8, (0x19000000,))
        bad_desc("size", desc, 0x0C, (0x1000,))
        bad_desc("stride", desc, 0x10, (gh.STRIDE_1280 + 4,))
        bad_desc("null base", desc, 0, (0, 0, 0))

    print("\n[LCD screen without a record]")
    c = Cam()
    c.boot()
    c.mu.mem_write(gp.LCD_REC, bytes(4))
    c.present(SCR_TV)
    check_present(c, SCR_TV, REC_TV, SURF_TV)
    check("no rendering, other = 1", c.status()[4:8] == (1, 0, 0, 1))

    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
