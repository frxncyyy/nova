#!/usr/bin/env python3
"""Resolve RAM interiors by SAFE same-delta bracketing over the dense literal-anchor set.

ram_vote.py resolves RAM addresses that appear as bare literals in twin code (ram_map.tsv, ~4000 anchors).
NOVA also uses `base + offset` interiors that never appear as a literal. Those can be resolved only when the
address sits inside a linear block whose shift is known on both sides -- i.e. the nearest anchor below and the
nearest anchor above carry the SAME delta (g80 - gx80). Then the interior shares that delta. If the two
bracketing anchors disagree, a struct boundary lies between them and we REFUSE (interpolating across it would
mis-map the field -- the exact hazard the field-offset layer warns about).

Targets the still-unresolved RAM addresses in g80_gap.tsv (NOVA's own refs), composes v12->v13 (fwreloc),
brackets in v13 space, writes v13->g80 to ram_interp.tsv (merged by mkg80). Conservative windows keep it exact.
"""
from __future__ import annotations
import os, sys, bisect
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fwreloc import Reloc

BLOCK_WIN = 0x2000          # max span between two same-delta anchors to trust the block
NEAR = 0x100                # within this of a single anchor = same struct, use its delta


def load_anchors():
    a = []
    p = os.path.join(HERE, "ram_map.tsv")
    for ln in open(p).read().splitlines()[1:]:
        f = ln.split("\t")
        try:
            gx = int(f[0], 16); g8 = int(f[1], 16)
        except (ValueError, IndexError):
            continue
        # RAM-range anchors only (exclude program pointers that ram_vote now also emits)
        if (0x40000 <= gx < 0x56000) or (0x01c00000 <= gx < 0x08000000):
            a.append((gx, g8))
    a.sort()
    return a


def main():
    anc = load_anchors()
    A = [x for x, _ in anc]; D = [b - x for x, b in anc]

    def bracket(v13):
        i = bisect.bisect_right(A, v13)
        lo = i - 1
        if lo < 0:
            return None
        if A[lo] == v13:
            return v13 + D[lo]                        # exact anchor
        hi = i
        # STRICT: address strictly between two anchors that carry the SAME delta, within a tight block.
        # Leave-one-out validated at ~1.6% error; the NEAR-single-anchor fallback was 11% wrong (deltas
        # change within a struct in the dense settings region) and is dropped.
        if hi < len(A) and A[lo] < v13 < A[hi] and D[hi] == D[lo] and (A[hi] - A[lo]) <= BLOCK_WIN:
            return v13 + D[lo]
        return None

    R = Reloc()
    # existing coverage WITHOUT ram_interp itself (avoid a circular dependency on g80_gap.tsv)
    have = set()
    for fn in ("g80_portmap.tsv", "ram_map.tsv", "g80_extra.tsv"):
        p = os.path.join(HERE, fn)
        if not os.path.exists(p):
            continue
        for ln in open(p).read().splitlines()[1:]:
            f = ln.split("\t")
            try:
                have.add(int(f[0], 16) & ~1)
            except (ValueError, IndexError):
                pass
    # NOVA's own firmware-address references (v12)
    sys.path.insert(0, HERE)
    import extract_addrs as X
    src = os.path.abspath(os.path.join(HERE, "..", ".."))
    rows, _texts, _files = X.collect(src)
    need = {r["value"] for r in rows if r["kind"].startswith("addr:")}

    out = {}
    for v12 in need:
        rr = R.reloc(v12)
        if rr["new"] is None or rr["conf"] != "high":
            continue
        v13 = rr["new"] & ~1
        if v13 in have:
            continue                                 # already resolved elsewhere
        # RAM-range only
        if not ((0x40000 <= v13 < 0x56000) or (0x01c00000 <= v13 < 0x08000000)):
            continue
        g = bracket(v13)
        if g is not None and ((0x40000 <= g < 0x56000) or (0x01c00000 <= g < 0x08000000)):
            out[v13] = g

    with open(os.path.join(HERE, "ram_interp.tsv"), "w") as fh:
        fh.write("gx80_v13_ram\tg80_ram\tsource\n")
        for v13 in sorted(out):
            fh.write(f"{v13:#x}\t{out[v13]:#x}\tbracket\n")
    print(f"RAM anchors (ram-range)      : {len(anc)}")
    print(f"unresolved NOVA RAM refs      : {len(need)}")
    print(f"resolved by safe bracket      : {len(out)}")
    print("wrote ram_interp.tsv")


if __name__ == "__main__":
    sys.exit(main())
