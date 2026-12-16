#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""emu_keys.py -- emulation of the LX100 II key chain, REAL firmware code.

Real bytes run: the glue 0x83FCD9D2 (so the original bl 0x83FCDA60, key_scan
0x83FCD68E, tbl_lookup 0x83FCCFCE, the pad/lever/dial helpers 0x83FCD63A/0x83FCD596/
0x83FCD5F0/0x83FCD522/0x83FCD4C2, the debug copy 0x83FCD492), the event queue
0x83FCD002 (record + three edge machines 0x83FCCEFE + translator 0x83FCCF92),
fn2 0x83FCCEC0 and fn3 0x83FCCE82 up to the sending of message 0xC0.

Simulated (bytes replaced in the emulation window only): semaphores
0x83FD6C8C/0x83FD6C84, 0x841643A2/0x8416438A/0x83FD3646 (return 0), 0x8418F82C/
0x841A8A1E (bx lr), and the two kernel calls of fn3 (0x84140368 fills [sp+0x10],
0x841A93E2 captures the message and answers 1).

Physical input of the chain (written by the scenario, as the camera's sampler
would do): position of the 4-way pad in kb_state+0x20, positions of the levers in
kb_state+0x22/+0x24, Fn1 line in [0x7F0AB008] (active low: bit 1), shutter in
[0x7F083080] bit 5 (active low) and [0x7F083100] bit 6 (active high).

Usage:
    python test/lx100ii/emu_keys.py           # mapping + invariants, everything must PASS
"""
from __future__ import annotations

import ctypes
import struct
import sys
import os
from pathlib import Path

import unicorn
import unicorn.arm_const as ac

HERE = Path(__file__).resolve().parent
PLAIN = Path(os.environ.get("LX100II_ROOT", HERE.parents[2])) / "lx100ii_plain"

WIN, WIN_SIZE = 0x83000000, 0x2000000
LOW = 0x7FFFFFFF
GLUE = 0x83FCD9D2
KEYSITE = 0x83FCDA60                       # bl 0x83FCD002 in the glue
BLOCK, CTX = 0x06171D54, 0x05E694A4
KBS = 0x06171E94                       # +0x20 pad, +0x22 lever 1, +0x24 lever 2
RAWPTR, RAWREG = 0x05E6EBD6, 0x05E6C000
WHEELBANK = 0x03EC9000
TAB1, TAB2, TAB3 = 0x5E695D0, 0x5E696B0, 0x5E696F0   # edge machines, entries of 0x10 bytes
TABVAL = 0x5E69780                     # mask -> event value, 19 entries of 8 bytes
SEND, LOCK = 0x841A93E2, 0x84140368
STACK, RET, SCRATCH = 0x0F008000, 0x0F000000, 0x0F010000

# positions per channel (windows +/-0x70; centres of the dial bank set below)
PAD = {"up": 0x22C, "down": 0x200, "right": 0x500, "left": 0x100}
LEV1 = {"disp": 0x162, "qmenu": 0x100, "bit100": 0x200, "set": 0x300, "trash": 0x400}
LEV2 = {"ael": 0x22C, "bit2000": 0x500, "bit20000": 0x200, "lvf": 0x100}
BIT = {"up": 0x8, "down": 0x10, "right": 0x20, "left": 0x40, "trash": 0x80,
       "qmenu": 0x200, "ael": 0x400, "disp": 0x800, "set": 0x1000, "fn1": 0x10000}
BANK_CENTERS = {0x1AE: 0x100, 0x1B0: 0x200, 0x1B2: 0x500, 0x1B4: 0x300, 0x1C8: 0x400,
                0x172: 5, 0x170: 5}

ok = True


def check(name: str, cond: bool, extra: object = "") -> None:
    global ok
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{f'  {extra}' if extra != '' else ''}")
    ok &= bool(cond)


class KeyCam:
    def __init__(self) -> None:
        self.ram = ctypes.create_string_buffer(WIN_SIZE)
        self.poke(0x83E30000, (PLAIN / "program.bin").read_bytes())
        self.poke(0x84790000, (PLAIN / "postboot1.bin").read_bytes())   # swap site + funnel
        for addr in (0x83FD6C8C, 0x83FD6C84, 0x8418F82C, 0x841A8A1E):
            self.poke(addr, bytes.fromhex("7047"))           # bx lr
        for addr in (0x841643A2, 0x8416438A, 0x83FD3646):
            self.poke(addr, bytes.fromhex("00207047"))        # movs r0,#0 ; bx lr
        # end-of-scan signal (key_scan -> 0x83FF0798 -> kernel flag 0xB): the object
        # table 0x5E69250 does not exist outside the camera; the signal plays no part in the
        # chain record -> fn2 -> fn3 -> message, so its three handlers are neutralised.
        for addr in (0x84092534, 0x84092584, 0x84092566):
            self.poke(addr, bytes.fromhex("00207047"))        # movs r0,#0 ; bx lr
        # at the end of a pass key_scan calls the "publisher" 0x83FF0798 (wake-up flag of
        # the UI + a series of kernel calls): outside the chain record -> fn2 -> fn3 -> message.
        self.poke(0x83FF0798, bytes.fromhex("00207047"))      # movs r0,#0 ; bx lr
        self.poke(0x840A5F48, bytes.fromhex("7047"))          # the firmware's indicator_set (status lamp): bx lr
        # 0x83FCDD6C (clock of the record, called by the queue) only touches the kernel on the first
        # pass: stub of its only call (result not read).
        self.poke(0x840925CC, bytes.fromhex("00207047"))      # movs r0,#0 ; bx lr
        mu = self.mu = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB)
        for base in (WIN, WIN & LOW):
            mu.mem_map_ptr(base, WIN_SIZE, unicorn.UC_PROT_ALL, ctypes.addressof(self.ram))
        # 0x03EC9000/0x03EA9000/0x03E59000: already covered by the low alias of the program window
        for base, size in ((0x05E50000, 0x1000), (0x05E60000, 0x20000), (0x06084000, 0x2000),
                           (0x06170000, 0x10000), (0x7C340000, 0x10000), (0x7F080000, 0x80000),
                           (0x0F000000, 0x20000)):
            mu.mem_map(base, size)
        mu.reg_write(ac.UC_ARM_REG_CPSR, 0x3F)
        self.msgs: list[bytes] = []
        self.unmapped: list[tuple] = []
        self.faults = 0
        self.ind_calls: list[tuple[int, int]] = []
        for addr, fn in ((SEND, self.on_send), (LOCK, self.on_lock), (0x840A5F48, self.on_ind)):
            for a in (addr, addr & LOW):
                mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)
        mu.hook_add(unicorn.UC_HOOK_MEM_UNMAPPED, self.on_unmapped)
        # dial bank: distinct centres per window
        for off, v in BANK_CENTERS.items():
            self.poke(WHEELBANK + off, struct.pack("<H", v))
        self.w32(RAWPTR, RAWREG)
        self.w32(CTX + 0x24, 1)          # edge machine 1 uses TAB1
        # rest: active-low lines not pressed
        self.poke(0x7F083080, struct.pack("<H", 1 << 5))     # bit 5 -> mask bit 1 (half-press)
        self.poke(0x7F0AB008, struct.pack("<H", 2))          # bit 1 -> mask Fn1
        self.poke(0x7F0AA008, struct.pack("<H", 2))          # bit 1 -> mask 0x8000

    # ---- control
    def poke(self, addr: int, data: bytes) -> None:
        a = addr & LOW
        if WIN & LOW <= a < (WIN & LOW) + WIN_SIZE:
            off = a - (WIN & LOW)
            ctypes.memmove(ctypes.addressof(self.ram) + off, data, min(len(data), WIN_SIZE - off))
        else:
            self.mu.mem_write(addr, data)

    def peek(self, addr: int, n: int) -> bytes:
        a = addr & LOW
        if WIN & LOW <= a < (WIN & LOW) + WIN_SIZE:
            off = a - (WIN & LOW)
            return self.ram[off:off + n]
        return self.mu.mem_read(addr, n)

    def w32(self, addr: int, v: int) -> None:
        self.poke(addr, struct.pack("<I", v))

    def r32(self, addr: int) -> int:
        return struct.unpack("<I", self.peek(addr, 4))[0]

    def build_tables(self, bits: list[int]) -> None:
        for i, bit in enumerate(bits):
            self.poke(TAB1 + i * 0x10, struct.pack("<IIHHHH", bit, 0, 8, 40, 0, 0))
            self.poke(TABVAL + i * 8, struct.pack("<II", bit, bit))   # value = bit (identity)

    def press(self, key: str, n: int) -> None:
        """Sets the physical position matching the key."""
        if key in PAD:
            self.poke(KBS + 0x20, struct.pack("<H", PAD[key]))
        elif key in LEV1:
            self.poke(KBS + 0x22, struct.pack("<H", LEV1[key]))
        elif key in LEV2:
            self.poke(KBS + 0x24, struct.pack("<H", LEV2[key]))
        elif key == "fn1":
            self.poke(0x7F0AB008, struct.pack("<H", 0))      # active low
        for _ in range(n):
            self.pass_()

    def release(self, key: str, n: int) -> None:
        if key in PAD:
            self.poke(KBS + 0x20, struct.pack("<H", 0))
        elif key in LEV1:
            self.poke(KBS + 0x22, struct.pack("<H", 0))
        elif key in LEV2:
            self.poke(KBS + 0x24, struct.pack("<H", 0))
        elif key == "fn1":
            self.poke(0x7F0AB008, struct.pack("<H", 2))
        for _ in range(n):
            self.pass_()

    def pass_(self, kind: int = 0, scan: bool = True) -> bool:
        """One pass of the polling task (r0 = kind of message 0xE000/0xE001)."""
        self.w32(CTX + 0x28, 1 if scan else 0)
        mu = self.mu
        mu.reg_write(ac.UC_ARM_REG_R0, kind)
        for i in range(1, 4):
            mu.reg_write(ac.UC_ARM_REG_R0 + i, 0xDEAD0000 + i)
        mu.reg_write(ac.UC_ARM_REG_R4, 0xA5A50004)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.reg_write(ac.UC_ARM_REG_LR, RET)
        try:
            mu.emu_start(GLUE | 1, RET, count=2_000_000)
        except unicorn.UcError as e:
            self.faults += 1
            self.unmapped.append(("EXC", str(e), hex(mu.reg_read(ac.UC_ARM_REG_PC))))
            return False
        return (mu.reg_read(ac.UC_ARM_REG_PC) == RET
                and mu.reg_read(ac.UC_ARM_REG_SP) == STACK)

    def pressed_edges(self) -> int:
        """'Pressed' edge bits added up over the messages sent (word +4 of the record)."""
        bits = 0
        for m in self.msgs:
            bits |= int.from_bytes(m[8:12], "little")
        return bits

    # ---- interception (fn3: critical section + sending of the message)
    def on_lock(self, *_a) -> None:
        sp = self.mu.reg_read(ac.UC_ARM_REG_SP)
        self.w32(sp + 0x10, SCRATCH)
        self.mu.reg_write(ac.UC_ARM_REG_R0, 0)
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    def on_ind(self, *_a) -> None:
        self.ind_calls.append((self.mu.reg_read(ac.UC_ARM_REG_R0), self.mu.reg_read(ac.UC_ARM_REG_R1)))

    def on_send(self, *_a) -> None:
        sp = self.mu.reg_read(ac.UC_ARM_REG_SP)
        head = self.peek(sp, 0x10)
        rec = int.from_bytes(head[4:8], "little")
        self.msgs.append(head[:4] + self.peek(rec, 0x54))
        self.mu.reg_write(ac.UC_ARM_REG_R0, 1)
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    def on_unmapped(self, mu, access, addr, size, value, _ud) -> bool:
        self.unmapped.append((hex(mu.reg_read(ac.UC_ARM_REG_PC)), access, hex(addr), size))
        return False


def run_map() -> None:
    keys = list(BIT)
    c = KeyCam()
    c.build_tables([BIT[k] for k in keys])
    for _ in range(8):
        c.pass_()
    # the record carries a time stamp: fn3 may send one record per pass (heartbeat)
    # even at rest; what matters for the UI are the edge words.
    check("rest: empty mask, no edge", c.r32(BLOCK) == 0 and c.pressed_edges() == 0,
          f"mask %#x, %d record(s)" % (c.r32(BLOCK), len(c.msgs)))
    print("== mapping position -> mask -> edge (12 passes of a press)")
    # for Q.MENU (0x200) the firmware uses bit 0x100 in the space of the event
    # values (0x83FCCF92: bit 9 of the value -> +0x100): expected edge 0x300.
    for k in keys:
        c.msgs.clear()
        c.press(k, 12)
        mask, edges, sent = c.r32(BLOCK), c.pressed_edges(), len(c.msgs)
        print("  %-6s mask %#08x  records %d  edges %#x" % (k, mask, sent, edges))
        want = 0x300 if k == "qmenu" else BIT[k]
        check(f"{k} -> bit {BIT[k]:#x} of the mask, edge sent", mask == BIT[k] and edges == want)
        c.release(k, 16)
        check(f"release {k}: back to rest", c.r32(BLOCK) == 0)
    print("== shutter (never in the edge machines of our list)")
    c.msgs.clear()
    c.poke(0x7F083080, struct.pack("<H", 0))          # half-press (active low)
    c.pass_()
    half = c.r32(BLOCK)
    c.poke(0x7F083100, struct.pack("<H", 1 << 6))     # full press (active high)
    c.pass_()
    full = c.r32(BLOCK)
    print("  half %#x full %#x" % (half, full))
    check("bits 0/1 visible in the mask", half & 2 and full & 1 and not (full & ~3))
    c.poke(0x7F083100, struct.pack("<H", 0))
    c.poke(0x7F083080, struct.pack("<H", 1 << 5))
    for _ in range(16):
        c.pass_()
    check("shutter released", c.r32(BLOCK) == 0, f"mask %#x" % c.r32(BLOCK))
    print("== passes without scan (kind 1, scan skipped)")
    c.press("set", 12)
    c.msgs.clear()
    for _ in range(3):
        c.pass_(kind=1, scan=False)
    m = c.r32(BLOCK)
    check("kind 1: mask kept, no edge", m == BIT["set"] and c.pressed_edges() == 0,
          f"mask %#x, %d record(s)" % (m, len(c.msgs)))
    c.release("set", 12)
    check("back to rest after kind 1", c.r32(BLOCK) == 0)
    print("== accesses outside the map:", c.unmapped[:8] if c.unmapped else "none")
    check("no execution fault", not c.unmapped and not c.faults)


def main() -> int:
    run_map()
    print()
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
