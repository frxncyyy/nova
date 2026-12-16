#!/usr/bin/env python3
"""Packs menu.bin as NVS2 and proves that the linked image targets no address outside the list.

Follows each constant (movw/movt, ldr literal, add/sub) up to its use as the base of a memory access or the target
of a call, in all the linked code. Limit: follows neither pointers stored in memory nor branches; the real
accesses are also checked at run time by test_menu_unicorn.py. Constants built without a visible use in their block are listed if they
fall in the GX80 firmware or in the range that freezes the camera, and each must be in NOT_ADDR.
"""
import collections
import hashlib
import re
import struct
import sys
from pathlib import Path

import capstone
import capstone.arm as ca

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out/lx100ii"
sys.path.insert(0, str(ROOT / "lx100ii_loader"))
import gen_payload_stage2 as g2  # noqa: E402

ORIGINAL = ("fw", "feat", "pages", "natmenu", "native", "disp", "hud", "ovl", "usbcam", "opengate")
CALLS = {0x842D0340, 0x842D0568, 0x847A2B1F, 0x83F6B21D, 0x8413C671,
         0x84020FC7, 0x84020F8D, 0x840213F3, 0x8408C01D, 0x8408C1DB, 0x8408C1B1, 0x8408C255, 0x8408C219, 0x8417221F, 0x8411F525, 0x8411F0CD, 0x8411F247,
         0x84117423, 0x840E3A59, 0x841248A9, 0x8412478F, 0x841246CB, 0x84124A79, 0x8411C3EB, 0x8411979B, 0x840A5F49}   # NOVA Fn, lamp
JUMPS = {0x840E5299, 0x84117CE5, 0x84117D5F, 0x8403E025, 0x83FAC145, 0x840234F8, 0x841530B4, 0x841A8D98, 0x847A062E, 0x83FCD002, 0x84012762}
# menu arithmetic (Q8 coordinates, inverse divisions, hashes, generator) and signatures checked by lx_entry
NOT_ADDR = {0xFD200, 0x47706A00, 0x485D8000, 0x48984770, 0x460CB510, 0x605A6940, 0x60192101, 0x6D81E00C, 0x460BB570, 0x6981E03C, 0x46310000, 0x460CB570, 0x460C4605, 0x686B2100, 0x60682002, 0x4813020C, 0x4D16B570, 0x490BBD70, 0x4838BD38, 0x23280, 0x28300, 0x28F00, 0x2A000, 0x2B000, 0x2CCCC, 0x7A11F, 0x100000, 0x1C0000, 0x1FFF80, 0x418938, 0x50F101,
            0x54006A, 0xA00000, 0xAAAC00, 0xE90453, 0x1000000, 0x1000193, 0x1010102, 0x1FF0000, 0x40000000, 0x41C64E6D,
            0x460447F0, 0x4605460C, 0x460D6B00, 0x46424945, 0x4A4081FF, 0x51EB851F, 0x554E4D4E, 0x55555556, 0x66666667,
            0x68504601, 0x46689608, 0x460DB570, 0x4604B0CE, 0x48984601, 0x4996B160, 0x4A962016, 0x43F8E92D, 0x46804C2F, 0x3D0901, 0x2B333, 0x88E00, 0x68004604, 0x28F5C29, 0x6801B510, 0x49FEB311, 0x200000, 0x200003, 0xFF0000, 0x800019, 0x80001D, 0x7F7F5, 0x3859C, 0x6919C}
DATA = [(0x060999F7, 10), (0x05E657B0, 4), (0x05E65720, 1), (0x0609996A, 1), (0x0609998D, 1), (0x0609A5FD, 1), (0x05E658A6, 2), (0x060999E4, 6), (0x06171D82, 2), (0x06171D86, 2), (0x062CDC80, 1),   # NOVA Fn
        (0x840E5294, 12), (0x040E5294, 4), (0x84117CDC, 12), (0x04117CE0, 4), (0x84117D64, 8), (0x840E3A58, 8), (0x841248A8, 8), (0x8412478C, 8), (0x841246C8, 8), (0x84124A78, 8), (0x8411C3E8, 8), (0x84117420, 8), (0x84119798, 8), (0x840EEFBC, 8),
        (0x84015CE0, 0x30), (0x84015D3C, 8), (0x84015124, 4), (0x840150F0, 4), (0x84015CA4, 4), (0x8413BE7C, 8), (0x8413BF60, 4),   # night mode
        (0x05E63B44, 4), (0x05E63B4C, 33 * 8), (0x05E64360, 4), (0x7C05646C, 33 * 4), (0x7C056418, 4),
        (0x05E74160, 4), (0x06171D54, 4), (0x07FEC8C4, 4), (0x097BF800, 0x3C), (0x847942A0, 4), (0x047942A0, 4),
        (0x83FCDA58, 16), (0x03FCDA60, 4), (0x83FCDB70, 4), (0x847A062C, 16), (0x83FCD000, 16),
        (0x84BCF200, 0xE0), (0x840234F4, 12), (0x040234F4, 4), (0x8413FC6C, 12), (0x0413FC6C, 4), (0x841530B4, 12), (0x8446B716, 0x1752), (0x0446BD7C, 0xCB6), (0x062CEE00, 4), (0x05E6096C, 4), (0x060965B9, 1), (0x06096B1E, 1), (0x05E651BE, 1), (0x06151288, 10), (0x07E9E5A8, 1), (0x83F20F58, 16), (0x03F20F5C, 4), (0x841A8D98, 8), (0x83F211BC, 4), (0x841836DC, 12), (0x041836E0, 4), (0x83FDB07C, 8), (0x83FAC140, 16), (0x03FAC140, 4), (0x84311BF0, 20), (0x84007420, 20), (0x84007340, 8), (0x840075A4, 4), (0x05E62E14, 4), (0x03E6F004, 4), (0x8403E020, 36), (0x0403E020, 4), (0x8403E07C, 8), (0x8403E094, 28), (0x8403E630, 8), (0x8403F0A0, 8), (0x84042E48, 12), (0x04042E4C, 4), (0x84042C4C, 8), (0x84042BCC, 16), (0x062CDC80, 1), (0x05EFEBDE, 2), (0x05E822F0, 4), (0x05E82368, 12), (0x05E82404, 4), (0x05E63E4C, 1),
        (0x84021090, 8), (0x04021094, 4), (0x84012760, 8), (0x84020FC4, 8), (0x84020F8C, 8), (0x840213F0, 8), (0x84B68000, 0x67000), (0x84692E00, 480 * 2160), (0x05E6FD02, 1)]


def main() -> int:
    body = (OUT / "menu.bin").read_bytes()
    syms = [(int(a, 16), n) for a, _t, n in (l.split() for l in (OUT / "menu.sym").read_text().splitlines())]
    S = {n: a for a, n in syms}
    base, end = g2.ENTRY, S["image_end"]
    ok = [(base, end - base)] + DATA
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = True
    fails, seen, calls, formed = [], set(), set(), set()
    funcs = [(int(m[1], 16), int(m[2], 16)) for m in re.finditer(
        r"^ *([0-9a-f]+) +[0-9a-f]+ +([0-9a-f]+) +\d+ +\S*\(\.(?:text|entry)", (OUT / "menu.map").read_text(), re.M)]
    covered = 0
    for start, size in funcs:
        if not size:
            continue
        known: dict[int, int] = {}
        at = start
        code = list(md.disasm(body[start - base:start - base + size], start))
        pool, real = set(), []                        # constants of the code, always after they are read
        for i in code:
            if i.address & ~3 in pool:
                continue
            real.append(i)
            if i.mnemonic.startswith("ldr") and i.operands[-1].type == ca.ARM_OP_MEM and i.operands[-1].mem.base == ca.ARM_REG_PC:
                pool.add((i.address + 4 & ~3) + i.operands[-1].mem.disp)
        heads = {i.operands[-1].imm & 0xFFFFFFFF for i in real if i.mnemonic[0] in "bc" and i.operands
                 and i.operands[-1].type == ca.ARM_OP_IMM and i.group(capstone.CS_GRP_JUMP)}
        sets = collections.Counter(r for i in real if not (i.mnemonic.startswith("pop") and ca.ARM_REG_PC in i.regs_access()[1]) for r in i.regs_access()[1])
        once = {r for r in range(ca.ARM_REG_R4, ca.ARM_REG_R11 + 1) if sets[r] == 1}      # written only once: keeps its value everywhere
        for i in code:
            if i.address & ~3 in pool:                 # constant of the code, not an instruction
                at = i.address + i.size
                continue
            if i.address in heads:                    # several paths arrive here
                known = {r: v for r, v in known.items() if r in once}
            at = i.address + i.size
            ops = i.operands
            for o in ops:
                if o.type == ca.ARM_OP_MEM and o.mem.base in known and not (o.mem.index and o.mem.index not in known):
                    a = (known[o.mem.base] + o.mem.disp + known.get(o.mem.index, 0)) & 0xFFFFFFFF
                    seen.add(a)
                    if not any(lo <= a < lo + n for lo, n in ok):
                        fails.append(f"{i.address:#x} {i.mnemonic} {i.op_str} -> {a:#x}")
            if i.mnemonic in ("blx", "bx") and ops[0].type == ca.ARM_OP_REG and ops[0].reg in known:
                calls.add(known[ops[0].reg])
            if i.mnemonic in ("bl", "b.w") and not base <= ops[0].imm & 0xFFFFFFFF < end:
                calls.add(ops[0].imm & 0xFFFFFFFF)
            new = None
            if i.mnemonic in ("movw", "mov.w", "movs", "mov") and len(ops) == 2:
                new = ops[1].imm if ops[1].type == ca.ARM_OP_IMM else known.get(ops[1].reg)
            elif i.mnemonic == "movt" and ops[0].reg in known:
                new = known[ops[0].reg] & 0xFFFF | ops[1].imm << 16
            elif i.mnemonic.startswith("ldr") and ops[-1].type == ca.ARM_OP_MEM and ops[-1].mem.base == ca.ARM_REG_PC:
                p = (i.address + 4 & ~3) + ops[-1].mem.disp
                new = struct.unpack_from("<I", body, p - base)[0]
            elif i.mnemonic.startswith(("add", "sub")) and len(ops) == 3 and ops[2].type == ca.ARM_OP_IMM and ops[1].reg in known:
                new = known[ops[1].reg] + (ops[2].imm if i.mnemonic[0] == "a" else -ops[2].imm)
            for r in i.regs_access()[1]:
                known.pop(r, None)
            if new is not None and i.mnemonic != "movw" and i.cc in (0, ca.ARM_CC_AL):
                formed.add(new & 0xFFFFFFFF)
            if new is not None and i.cc in (0, ca.ARM_CC_AL):
                known[ops[0].reg] = new & 0xFFFFFFFF
            if i.mnemonic in ("b", "b.w", "bx") and i.cc in (0, ca.ARM_CC_AL):      # what follows is only reached by another jump (table)
                known = {r: v for r, v in known.items() if r in once}
            if i.mnemonic in ("bl", "blx"):
                for r in (ca.ARM_REG_R0, ca.ARM_REG_R1, ca.ARM_REG_R2, ca.ARM_REG_R3, ca.ARM_REG_R12):
                    known.pop(r, None)
        covered += at - start
    odd = sorted(a for a in formed if 0x20000 <= a < 0x3000000 or 0x40000000 <= a < 0x70000000)
    objs = set(re.findall(r"([\w]+)\.o:", (OUT / "menu.map").read_text()))
    nova = g2.wrap2(body)
    (OUT / "NOVA2_MENU.BIN").write_bytes(nova)
    print(f"NOVA2_MENU.BIN: {len(nova)} bytes, sha256 {hashlib.sha256(nova).hexdigest()}")
    print(f"  code followed {covered} bytes, {len(seen)} constant addresses, outside image and data:",
          *sorted(f"{a:#x}" for a in seen if not base <= a < end and not 0x84692E00 <= a < 0x84BCF000))
    good = True
    for name, cond in (
            ("no access to a constant address outside the list", not fails),
            ("external calls = the expected routines and jumps to the hooked code", calls - {a for a in calls if base <= a < end + 1} == CALLS | JUMPS),
            ("no unknown constant in the GX80 range or the forbidden range", not set(odd) - NOT_ADDR),
            ("no GX80 module linked", not objs & set(ORIGINAL)),
            ("image below lx_frame, multiple of 4", end <= S["frame_start"] and len(body) == end - base and len(body) % 4 == 0)):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")
        good &= cond
    ext = {a for a in calls if not base <= a < end + 1}
    for line in [*fails[:20], *map(hex, set(odd) - NOT_ADDR), *(f"extra call {a:#x}" for a in ext - CALLS - JUMPS), *(f"missing call {a:#x}" for a in (CALLS | JUMPS) - ext)]:
        print("   ", line)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
