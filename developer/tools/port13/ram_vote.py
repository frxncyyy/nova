#!/usr/bin/env python3
"""GX80 v1.3 -> G80 RAM-address resolver by literal-pair voting.

The portmap covers program code/data. NOVA also references hundreds of RAM addresses (runtime struct
bases, .data shadow at 0x1d2xxxx, .bss at 0x1f6xxxx, tables in 0x03cxxxxx..). bsim/accessor resolution
of those needs Ghidra. But a RAM address is loaded in code as a PC-relative literal (`ldr rX,[pc,#imm]`,
the literal pool holds the 32-bit constant). In a twin function pair with an identical instruction stream
(the portmap's layout guard), the literal at position k on GX80 and the literal at position k on G80 are
the same slot -> the GX80 RAM constant maps to the G80 RAM constant. Vote across every twin and every slot.

No Ghidra: Capstone linear disassembly of the two program images + the portmap twin list, same lockstep
walk as offset_vote.py.

Output (next to this script):
  ram_map.tsv   gx80_v13_ram  dom_g80_ram  agreement  n_votes  (RAM targets only, agreement >= MIN_AGREE)

This extends the v13->g80 map; mkg80.py loads it on top of g80_portmap.tsv to close the RAM gap.
"""
from __future__ import annotations
import os, sys, struct
from collections import defaultdict, Counter

import capstone
from capstone import arm

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
BASE = 0x20000
MIN_AGREE = 0.80

def _img(cands):
    for c in cands:
        p = os.path.join(ROOT, c)
        if os.path.exists(p):
            return open(p, "rb").read()
    raise SystemExit(f"image not found: {cands}")

GX = _img(["firmware/preserved/decrypted_v13/program.plaintext.bin", "firmware/decrypted_v13/program.plaintext.bin"])
G8 = _img(["firmware/preserved/g80_decrypted/program.plaintext.bin", "firmware/g80_decrypted/program.plaintext.bin"])
PORTMAP = os.path.join(HERE, "g80_portmap.tsv")

md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
md.detail = True

# Literal targets we vote on: settings + the big RAM window, and program data/code (0x20000..0x920000).
# A literal pool entry that is a firmware pointer maps the same way its twin's slot does.
def is_ram(v):
    return (0x20000 <= v < 0x920000) or (0x01c00000 <= v < 0x08000000)

_BR = {"b", "bl", "bx", "blx", "cbz", "cbnz"}
def _mkey(ins):
    m = ins.mnemonic
    if m[0] == "b" and (m in _BR or m.startswith("b.") or (len(m) <= 3 and m not in ("bic", "bfi", "bfc"))):
        return "BR"
    return m

def dis(img, addr, maxins=400, maxbytes=1600):
    off = addr - BASE
    out = []
    for ins in md.disasm(img[off:off + maxbytes], addr):
        out.append(ins)
        if ins.mnemonic == "pop" and "pc" in ins.op_str:
            break
        if ins.mnemonic == "bx" and "lr" in ins.op_str:
            break
        if len(out) >= maxins:
            break
    return out

def literal(img, ins):
    """If ins is a PC-relative literal load, return the 32-bit constant it loads, else None."""
    m = ins.mnemonic
    if not m.startswith("ldr"):
        return None
    for o in ins.operands:
        if o.type == arm.ARM_OP_MEM and o.mem.base == arm.ARM_REG_PC and o.mem.index == 0:
            lit = ((ins.address + 4) & ~3) + o.mem.disp
            off = lit - BASE
            if 0 <= off + 4 <= len(img):
                return struct.unpack_from("<I", img, off)[0]
    return None

def load_pairs(path=None):
    pairs = []
    for ln in open(path or PORTMAP).read().splitlines()[1:]:
        f = ln.split("\t")
        if len(f) < 2:
            continue
        try:
            pairs.append((int(f[0], 16), int(f[1], 16)))
        except ValueError:
            pass
    return pairs

def main():
    twins = sys.argv[1] if len(sys.argv) > 1 else None
    pairs = load_pairs(twins)
    votes = defaultdict(Counter)
    nsites = 0
    for gx, g8 in pairs:
        if not (BASE <= gx < BASE + len(GX)) or not (BASE <= g8 < BASE + len(G8)):
            continue
        a = dis(GX, gx); b = dis(G8, g8)
        for k in range(min(len(a), len(b))):
            if _mkey(a[k]) != _mkey(b[k]):
                break
            la, lb = literal(GX, a[k]), literal(G8, b[k])
            if la is not None and lb is not None and is_ram(la):
                votes[la][lb] += 1
                nsites += 1

    rows = []
    resolved = 0
    for gxram in sorted(votes):
        c = votes[gxram]
        dom, dn = c.most_common(1)[0]
        tot = sum(c.values())
        agree = dn / tot
        # the g80 target must itself be a RAM address and clear the agreement bar
        if is_ram(dom) and agree >= MIN_AGREE:
            rows.append((gxram, dom, agree, tot))
            resolved += 1
    with open(os.path.join(HERE, "ram_map.tsv"), "w") as fh:
        fh.write("gx80_v13_ram\tg80_ram\tagreement\tn_votes\n")
        for gxram, dom, agree, tot in rows:
            fh.write(f"{gxram:#x}\t{dom:#x}\t{agree:.2f}\t{tot}\n")

    print(f"twin pairs scanned      : {len(pairs)}")
    print(f"ram literal vote-sites   : {nsites}")
    print(f"distinct gx80 ram consts : {len(votes)}")
    print(f"resolved (RAM target, agree>={MIN_AGREE}): {resolved}")
    print(f"wrote ram_map.tsv")
    # show a few, and flag identity vs shifted
    ident = sum(1 for g, d, *_ in rows if g == d)
    print(f"  of resolved: {ident} identity (same addr), {resolved - ident} shifted")
    for gxram, dom, agree, tot in rows[:8]:
        print(f"  {gxram:#x} -> {dom:#x}  {agree:.2f} ({tot})")

if __name__ == "__main__":
    sys.exit(main())
