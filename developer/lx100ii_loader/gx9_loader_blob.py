#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small Thumb-2 encoder that checks each instruction with capstone.

Taken from gx9-nova-lab (tools/gx9_loader_blob.py, MIT, see LICENSE.gx9_loader_blob.txt): only the encoder is kept,
comments and messages translated into English.
"""
from __future__ import annotations

import struct


def _capstone():
    import capstone  # noqa: PLC0415
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = False
    return md


class Asm:
    """Minimal encoder: only the instructions needed here, each one checked by disassembly."""

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self._md = _capstone()

    # ---- low level ----
    def _emit(self, raw: bytes, want: str) -> None:
        at = self.base + len(self.buf)
        got = [f"{i.mnemonic} {i.op_str}" for i in self._md.disasm(raw, at)]
        got_s = " ; ".join(got) if got else "<cannot decode>"
        # normalised comparison: only the mnemonic and the structure of the operands matter,
        # whatever way capstone writes #0x, # or an omitted zero offset.
        def norm(t: str) -> str:
            t = t.replace(" ", "").lower()
            t = t.replace(", #0]", "]").replace(",#0]", "]")
            t = t.replace("#", "").replace("0x", "")
            # capstone shows the high registers by alias (ip=r12, fp=r11, sb=r9, sl=r10)
            for alias, reg in (("ip", "r12"), ("fp", "r11"),
                               ("sb", "r9"), ("sl", "r10")):
                t = t.replace(alias, reg)
            return t
        if norm(got_s) != norm(want):
            raise SystemExit(
                f"encoding check failed @ {at:#x}\n"
                f"   bytes     {raw.hex()}\n"
                f"   expected  {want}\n"
                f"   got       {got_s}")
        self.buf += raw

    # ---- 16-bit instructions ----
    def push(self, regs: list[str]) -> None:
        """PUSH {r0-r7, lr} -- mask bit0-7 = r0-r7, bit8 = lr."""
        self._emit(struct.pack("<H", 0xB400 | _push_mask(regs)),
                   "push {%s}" % ", ".join(regs))

    def pop(self, regs: list[str]) -> None:
        """POP {r0-r7, pc} -- mask bit0-7 = r0-r7, bit8 = pc."""
        self._emit(struct.pack("<H", 0xBC00 | _push_mask(regs)),
                   "pop {%s}" % ", ".join(regs))

    def sub_sp(self, imm: int) -> None:
        self._emit(struct.pack("<H", 0xB080 | (imm // 4)), f"sub sp, #{_hex(imm)}")

    def add_sp(self, imm: int) -> None:
        self._emit(struct.pack("<H", 0xB000 | (imm // 4)), f"add sp, #{_hex(imm)}")

    def movs(self, rd: str, imm: int) -> None:
        self._emit(struct.pack("<H", 0x2000 | (_r(rd) << 8) | imm), f"movs {rd}, #{_hex(imm)}")

    def mov(self, rd: str, rm: str) -> None:
        """MOV Rd,Rm -- high register form T1: 0100 0110 D Rm(4) Rd(3)
           bit7 = D (bit 3 of Rd), bit6-3 = Rm, bit2-0 = low 3 bits of Rd."""
        hw = 0x4600 | ((_regnum(rd) >> 3) << 7) | ((_regnum(rm) & 0xF) << 3) | (_regnum(rd) & 7)
        self._emit(struct.pack("<H", hw), f"mov {rd}, {rm}")

    def cmp_imm(self, rn: str, imm: int) -> None:
        self._emit(struct.pack("<H", 0x2800 | (_r(rn) << 8) | imm), f"cmp {rn}, #{_hex(imm)}")

    def adds_imm8(self, rd: str, imm: int) -> None:
        self._emit(struct.pack("<H", 0x3000 | (_r(rd) << 8) | imm), f"adds {rd}, #{_hex(imm)}")

    def adds_reg(self, rd: str, rn: str, rm: str) -> None:
        self._emit(struct.pack("<H", 0x1800 | (_rm_lo(rm) << 6) | (_rn_lo(rn) << 3) | _r(rd)),
                   f"adds {rd}, {rn}, {rm}")

    def cbnz(self, rn: str, target: int) -> None:
        off = target - (self.base + len(self.buf) + 4)
        if off % 2 or not (-256 <= off <= 254):
            raise SystemExit(f"cbnz offset out of range: {off:#x}")
        self._emit(struct.pack("<H", 0xB900 | (_r(rn) << 3) | ((off // 2) & 0x1F) | 0x0),
                   f"cbnz {rn}, #{_hex(target)}")
        # cbnz splits its offset into i:imm5; limited here to what imm5 holds

    def bne_short(self, target: int) -> None:
        off = target - (self.base + len(self.buf) + 4)
        if off % 2 or not (-256 <= off <= 254):
            raise SystemExit(f"bne offset out of range: {off:#x}")
        self._emit(struct.pack("<H", 0xD100 | ((off // 2) & 0xFF)), f"bne #{_hex(target)}")

    def blt_short(self, target: int) -> None:
        off = target - (self.base + len(self.buf) + 4)
        self._emit(struct.pack("<H", 0xDB00 | ((off // 2) & 0xFF)), f"blt #{_hex(target)}")

    def b_short(self, target: int) -> None:
        off = target - (self.base + len(self.buf) + 4)
        self._emit(struct.pack("<H", 0xE000 | ((off // 2) & 0x7FF)), f"b #{_hex(target)}")

    def adr(self, rd: str, target: int) -> None:
        """ADR rd, =target -- forward only, 4-byte aligned."""
        at = self.base + len(self.buf)
        pc = (at + 4) & ~3
        off = target - pc
        if off < 0 or off > 1020 or off % 4:
            raise SystemExit(f"adr cannot reach ({off:#x}), use an ldr literal")
        self._emit(struct.pack("<H", 0xA000 | (_r(rd) << 8) | (off // 4)), f"adr {rd}, #{_hex(target)}")

    # ---- 32-bit ----
    def blx_reg(self, rm: str) -> None:
        # Rm is a 4-bit field (bit3-6); _rm_lo would encode r12 as r4.
        self._emit(struct.pack("<H", 0x4780 | ((_regnum(rm) & 0xF) << 3)), f"blx {rm}")

    def bx_reg(self, rm: str) -> None:
        self._emit(struct.pack("<H", 0x4700 | ((_regnum(rm) & 0xF) << 3)), f"bx {rm}")

    def add_w_imm(self, rd: str, rn: str, imm: int) -> None:
        """ADDW rd, rn, #imm12 -- encoding T4
           11110  i 100000 Rn(4) | imm3 Rd(4) imm8
           where imm12 = i:imm3:imm8
        """
        if imm < 0 or imm > 0xFFF:
            raise SystemExit(f"addw immediate out of range: {imm:#x}")
        i = (imm >> 11) & 1
        imm3 = (imm >> 8) & 0x7
        imm8 = imm & 0xFF
        hw1 = 0xF200 | (i << 10) | (_regnum(rn) & 0xF)
        hw2 = (imm3 << 12) | ((_regnum(rd) & 0xF) << 8) | imm8
        self._emit(struct.pack("<HH", hw1, hw2), f"addw {rd}, {rn}, #{_hex(imm)}")

    # ---- literals ----
    def ldr_literal(self, rd: str, target_addr: int) -> None:
        """ldr rd,[pc,#disp] -- target within 4095 bytes ahead, 4-byte aligned."""
        at = self.base + len(self.buf)
        pc = (at + 4) & ~3
        disp = target_addr - pc
        if disp < 0 or disp > 4095 or disp % 4:
            raise SystemExit(f"ldr literal cannot reach: {disp:#x} (target {target_addr:#x})")
        self._emit(struct.pack("<H", 0x4800 | (_r(rd) << 8) | (disp // 4)), f"ldr {rd}, [pc, #{_hex(disp)}]")

    def ldr_imm(self, rd: str, rn: str, imm: int) -> None:
        """LDR.W rd,[rn,#imm12]"""
        if imm % 4 and imm > 0x7C:
            raise SystemExit(f"invalid ldr immediate: {imm:#x}")
        if imm <= 0x7C:
            # 16-bit form ldr rd,[rn,#imm5*4]
            self._emit(struct.pack("<H", 0x6800 | ((imm // 4) << 6) | (_rm_lo(rn) << 3) | _r(rd)),
                       f"ldr {rd}, [{rn}, #{_hex(imm)}]")
        else:
            hw1 = 0xF8D0 | (_rm_lo(rn) << 0)
            hw2 = (_r(rd) << 12) | imm
            self._emit(struct.pack("<HH", hw1, hw2), f"ldr.w {rd}, [{rn}, #{_hex(imm)}]")

    def ldr_imm_w(self, rd: str, rn: str, imm: int) -> None:
        """LDR.W rd,[rn,#imm12] -- encoding T3, Rn may be sp(r13)/r12 (T1 only has 3 bits)."""
        if imm < 0 or imm > 0xFFF:
            raise SystemExit(f"ldr.w immediate out of range: {imm:#x}")
        hw1 = 0xF8D0 | (_regnum(rn) & 0xF)
        hw2 = ((_regnum(rd) & 0xF) << 12) | imm
        self._emit(struct.pack("<HH", hw1, hw2),
                   f"ldr.w {rd}, [{rn}, #{_hex(imm)}]")

    def str_imm(self, rd: str, rn: str, imm: int) -> None:
        """STR.W rd,[rn,#imm12]"""
        if imm <= 0x7C:
            self._emit(struct.pack("<H", 0x6000 | ((imm // 4) << 6) | (_rm_lo(rn) << 3) | _r(rd)),
                       f"str {rd}, [{rn}, #{_hex(imm)}]")
        else:
            hw1 = 0xF8C0 | (_rm_lo(rn) << 0)
            hw2 = (_r(rd) << 12) | imm
            self._emit(struct.pack("<HH", hw1, hw2), f"str.w {rd}, [{rn}, #{_hex(imm)}]")

    def cmp_reg(self, rn: str, rm: str) -> None:
        """CMP rn,Rm -- low registers T1: 0100 0010 10 Rm(3) Rn(3).
           Only r0-r7 are used, so the simplest encoding is enough."""
        n = _regnum(rn)
        m = _regnum(rm)
        if n > 7 or m > 7:
            raise SystemExit(f"cmp_reg only supports r0-r7 (got {rn},{rm})")
        self._emit(struct.pack("<H", 0x4280 | (m << 3) | n), f"cmp {rn}, {rm}")

    def b_w(self, target: int, cond: str = "") -> None:
        """B.W -- encoding T4, +-16 MiB, 25-bit signed offset."""
        at = self.base + len(self.buf)
        off = target - (at + 4)
        if off % 2:
            raise SystemExit(f"b.w offset is odd: {off:#x}")
        if not (-0x1000000 <= off <= 0xFFFFFE):
            raise SystemExit(f"b.w out of range: {off:#x}")
        # the offset is split as a 25-bit two's complement number
        a = off & 0x1FFFFFF
        sgn = (a >> 24) & 1
        i1 = (a >> 23) & 1
        i2 = (a >> 22) & 1
        imm10 = (a >> 12) & 0x3FF
        imm11 = (a >> 1) & 0x7FF
        j1 = 1 - (i1 ^ sgn)
        j2 = 1 - (i2 ^ sgn)
        if cond:
            # a conditional branch is T3: 11110 S cond(4) imm6 | 10 J1 0 J2 imm11
            raise SystemExit("conditional b<cond>.w not implemented here, see bcond_w")
        # unconditional T4: 11110 S imm10 | 10 J1 1 J2 imm11
        hw1 = 0xF000 | (sgn << 10) | imm10
        hw2 = 0x8000 | (j1 << 13) | (1 << 12) | (j2 << 11) | imm11
        self._emit(struct.pack("<HH", hw1, hw2), f"b.w {_hex(target)}")

    def bcond_w(self, cond: str, target: int) -> None:
        """B<cond>.W -- encoding T3: tries the 8 combinations of S/J1/J2 and keeps
        the one capstone decodes to the target, rather than trusting a formula.
        """
        at = self.base + len(self.buf)
        off = target - (at + 4)
        if off % 2:
            raise SystemExit(f"b{cond}.w offset is odd: {off:#x}")
        CONDS = {"eq": 0x0, "ne": 0x1, "cs": 0x2, "cc": 0x3, "mi": 0x4,
                 "pl": 0x5, "vs": 0x6, "vc": 0x7, "hi": 0x8, "ls": 0x9,
                 "ge": 0xA, "lt": 0xB, "gt": 0xC, "le": 0xD}
        c = CONDS[cond]
        a21 = off & 0x1FFFFF
        imm6 = (a21 >> 12) & 0x3F
        imm11 = (a21 >> 1) & 0x7FF
        want = f"#0x{target:x}"
        for S in (0, 1):
            for J1 in (0, 1):
                for J2 in (0, 1):
                    hw1 = 0xF000 | (S << 10) | (c << 6) | imm6
                    hw2 = 0x8000 | (J1 << 13) | (J2 << 11) | imm11
                    raw = struct.pack("<HH", hw1, hw2)
                    got = next(self._md.disasm(raw, at), None)
                    if got is not None and got.op_str == want and got.mnemonic.startswith("b"):
                        self.buf += raw
                        return
        raise SystemExit(f"b{cond}.w: no encoding from {at:#x} to {target:#x} (off {off:#x})")

    def code_len(self) -> int:
        return len(self.buf)


def _hex(v: int) -> str:
    """Same format as capstone's operands: 0..9 in decimal, the rest as lower-case 0x."""
    if 0 <= v <= 9:
        return str(v)
    return f"{v:#x}"


def _r(name: str) -> int:
    return _regnum(name)


_SPECIAL = {"sp": 13, "lr": 14, "pc": 15, "ip": 12, "fp": 11, "sb": 9, "sl": 10}


def _regnum(name: str) -> int:
    """Register name -> number: r0-r12, sp, lr, pc and aliases."""
    key = name.strip().lower()
    if key in _SPECIAL:
        return _SPECIAL[key]
    if not key.startswith("r"):
        raise SystemExit(f"unknown register name: {name}")
    return int(key[1:])


def _rm_lo(name: str) -> int:
    return _regnum(name) & 7


def _push_mask(regs: list[str]) -> int:
    """For push/pop: r0-r7 -> bit0-7, lr/pc -> bit8."""
    m = 0
    for rn in regs:
        key = rn.strip().lower()
        if key in ("lr", "pc"):
            m |= 1 << 8
        else:
            if not key.startswith("r"):
                raise SystemExit(f"unknown register name: {rn}")
            idx = int(key[1:])
            if idx > 7:
                raise SystemExit(f"push/pop does not support r{idx} (only r0-r7 + lr/pc)")
            m |= 1 << idx
    return m
