#!/usr/bin/env python3
"""GX80->G80 struct field-offset voter.

The address resolver (g80_portmap.tsv) relocates firmware ADDRESSES. It does NOT touch the
~hundreds of hardcoded `+0xNN` struct field offsets in developer/src/*.c. When G80 changes a
struct's layout, those offsets move (proven: fn 0x26775c field +0x4b0 -> +0x4cc). A wrong
offset makes NOVA read/write the wrong field -> garbage or crash, even with a perfect addrmap.

Method: for each twin function pair in the portmap, disassemble both (Capstone, Thumb) and walk
them in lockstep. While the mnemonic sequence stays identical (layout-guard: the same instruction
stream), every load/store with an immediate offset `[base,#imm]` yields a vote gx80_imm -> g80_imm.
Diverging mnemonics stop that pair (we never trust offsets past a layout change).

Outputs (next to this script):
  offset_votes.tsv   every aligned ld/st offset pair: gx80_fn,g80_fn,idx,gx80_addr,mnem,gx80_off,g80_off,shift
  offset_map.tsv     per gx80_off value: dominant g80_off, agreement, verdict (stable/shifted/ambiguous)

Base of both program images is 0x20000 (portmap/Ghidra convention).
"""
from __future__ import annotations
import sys
from collections import defaultdict, Counter
from pathlib import Path

import capstone
from capstone import arm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent              # repo root
# image locations: prefer preserved/, fall back to a firmware/ path
def _img(name_candidates):
    for c in name_candidates:
        p = ROOT / c
        if p.exists():
            return p.read_bytes()
    raise SystemExit(f"image not found: tried {name_candidates}")

BASE = 0x20000
GX = _img(["firmware/preserved/decrypted_v13/program.plaintext.bin",
           "firmware/decrypted_v13/program.plaintext.bin"])
G8 = _img(["firmware/preserved/g80_decrypted/program.plaintext.bin",
           "firmware/g80_decrypted/program.plaintext.bin"])
PORTMAP = HERE / "g80_portmap.tsv"

md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
md.detail = True

# branch mnemonics whose exact spelling (beq/bne/b/...) may differ between twins without a layout
# change: we compare the *family* (is-branch) not the condition, so a cond-code difference alone
# doesn't abort a pair. Offsets are never read from branches, so this only affects alignment.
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

def ldst(ins):
    m = ins.mnemonic
    if not (m.startswith("ldr") or m.startswith("str")):
        return None
    for o in ins.operands:
        if o.type == arm.ARM_OP_MEM and o.mem.index == 0:   # [base,#imm] only, not [base,index]
            return (o.mem.base, o.mem.disp)
    return None


def load_pairs():
    pairs = []
    for ln in PORTMAP.read_text().splitlines()[1:]:
        f = ln.split("\t")
        if len(f) < 2:
            continue
        try:
            gx = int(f[0], 16); g8 = int(f[1], 16)
        except ValueError:
            continue
        pairs.append((gx, g8))
    return pairs


def main():
    pairs = load_pairs()
    votes = []                                   # (gxfn,g8fn,idx,addr,mnem,gxoff,g8off)
    for gx, g8 in pairs:
        if not (BASE <= gx < BASE + len(GX)) or not (BASE <= g8 < BASE + len(G8)):
            continue
        a = dis(GX, gx); b = dis(G8, g8)
        n = min(len(a), len(b))
        for k in range(n):
            if _mkey(a[k]) != _mkey(b[k]):
                break                            # layout divergence: stop this pair
            oa, ob = ldst(a[k]), ldst(b[k])
            if oa and ob and oa[0] == ob[0] and oa[1] >= 0 and ob[1] >= 0:
                votes.append((gx, g8, k, a[k].address, a[k].mnemonic, oa[1], ob[1]))

    # per gx_off histogram
    hist = defaultdict(Counter)
    for _, _, _, _, _, gxoff, g8off in votes:
        hist[gxoff][g8off] += 1

    with open(HERE / "offset_votes.tsv", "w") as fh:
        fh.write("gx80_fn\tg80_fn\tidx\tgx80_addr\tmnem\tgx80_off\tg80_off\tshift\n")
        for gx, g8, k, addr, mn, go, g8o in votes:
            fh.write(f"{gx:#x}\t{g8:#x}\t{k}\t{addr:#x}\t{mn}\t{go:#x}\t{g8o:#x}\t{'Y' if go != g8o else ''}\n")

    stable = shifted = ambiguous = 0
    with open(HERE / "offset_map.tsv", "w") as fh:
        fh.write("gx80_off\tdom_g80_off\tagreement\tn_votes\tverdict\n")
        for go in sorted(hist):
            c = hist[go]
            dom, dn = c.most_common(1)[0]
            tot = sum(c.values())
            agree = dn / tot
            distinct = len(c)
            if distinct == 1:
                verd = "stable" if dom == go else "shifted"
                if dom == go: stable += 1
                else: shifted += 1
            elif agree >= 0.8:
                verd = "shifted*" if dom != go else "stable*"
                if dom != go: shifted += 1
                else: stable += 1
            else:
                verd = "ambiguous"; ambiguous += 1
            fh.write(f"{go:#x}\t{dom:#x}\t{agree:.2f}\t{tot}\t{verd}\n")

    print(f"twin pairs scanned : {len(pairs)}")
    print(f"aligned ld/st votes: {len(votes)}")
    print(f"distinct gx80 offs : {len(hist)}")
    print(f"  stable (never move / dominant==self): {stable}")
    print(f"  shifted (dominant != self)          : {shifted}")
    print(f"  ambiguous (<80% agreement)          : {ambiguous}")
    print(f"wrote offset_votes.tsv, offset_map.tsv")

    # ground-truth self-check: fn 0x26775c should show 0x4b0 -> 0x4cc
    gt = [v for v in votes if v[0] == 0x26775c and v[5] == 0x4b0]
    if gt and gt[0][6] == 0x4cc:
        print("self-check OK: 0x26775c 0x4b0 -> 0x4cc (matches hand-verified ground truth)")
    else:
        print(f"self-check: 0x26775c 0x4b0 -> {[hex(v[6]) for v in gt]} (expected 0x4cc)")


if __name__ == "__main__":
    sys.exit(main())
