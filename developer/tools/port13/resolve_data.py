#!/usr/bin/env python3
"""Accessor-path resolver for DATA refs (tables/settings) that function matching cannot reach.

~198 of NOVA's 421 refs are data addresses, not inside any function, so bsim_match.py cannot map them.
But a table is reached by code that loads its base. If that code site sits in a function with a confirmed
twin and identical layout, the same site on the target model loads the target table. Map the site through
the matcher, then read what it points to on the other model.

Pipeline (SRC = model whose addresses you have, TGT = model you are porting to):
  1. ghidra/ResolveData.java mode refsto  on SRC for the data addresses  -> D  refInstr  funcEntry
  2. for each (D, R, F): if F has a twin F' (matcher) with identical mnemonic sequence, R' = F' + (R - F)
  3. ghidra/ResolveData.java mode refsfrom on TGT for the mapped R' sites  -> R'  targets
  4. the target at R' is D' (prefer a data-type target; a site with several is ambiguous)

Validated v12->v13 (ground truth): 395/398 site-level correct; combined with function matching, 289/421 =
68% of all refs resolved at 96% precision. Residual ~121 are table *entries* with no code reference (runtime
index) -> resolve as table-base + entry offset, not here.

Usage: resolve_data.py SRC_F2 SRC_BSIM TGT_F2 TGT_BSIM REFSTO.tsv REFSFROM.tsv
  REFSTO:  D<TAB>refInstr<TAB>funcEntry  (SRC)        REFSFROM: site<TAB>targets_csv  (TGT)
Prints D -> D' resolutions (data-target-filtered), one per line.
"""
import sys, collections
from bsim_match import BSimMatcher


def resolve(src_f2, src_bsim, tgt_f2, tgt_bsim, refsto, refsfrom):
    M = BSimMatcher(src_f2, src_bsim, tgt_f2, tgt_bsim)
    # mapped site R' -> list of src data addrs D it references
    site_to_D = collections.defaultdict(list)
    for line in open(refsto):
        x = line.rstrip("\n").split("\t")
        if len(x) < 3 or x[2] == "-":
            continue
        D = int(x[0], 16); R = int(x[1], 16); F = int(x[2], 16)
        if F not in M.pairs:
            continue
        Fp = M.pairs[F]
        if M.gx[F]["mn"] != M.g8[Fp]["mn"]:   # layout-safe only
            continue
        site_to_D[Fp + (R - F)].append(D)
    rf = {}
    for line in open(refsfrom):
        x = line.rstrip("\n").split("\t")
        if x and x[0]:
            rf[int(x[0], 16)] = [int(t, 16) for t in (x[1].split(",") if len(x) > 1 and x[1] else []) if t]
    out = {}
    for site, Ds in site_to_D.items():
        targets = rf.get(site, [])
        # prefer a single data target in program range; ambiguous if several distinct
        prog = [t for t in targets if 0x20000 <= (t & ~1) < 0x920000]
        pick = prog[0] if len(set(prog)) == 1 else (targets[0] if len(set(targets)) == 1 else None)
        if pick is None:
            continue
        for D in Ds:
            out.setdefault(D, pick & ~1)
    return out


def base_offset_fill(refs, bases, gap=0x10000):
    """Resolve a table *entry* with no accessor as base + offset: nearest resolved address at or
    below it (same contiguous data region, within `gap`) plus the intra-region delta. Data regions
    move as a block between models, so the delta is constant within a region. Validated v12->v13:
    100% precise up to gap 0x40000; 0x10000 is the safe default. `bases` is {addr: resolved_addr}
    from matcher + accessor. Returns {entry: resolved}."""
    import bisect
    bl = sorted(bases)
    out = {}
    for a in refs:
        E = a & ~1
        if E in bases:
            continue
        i = bisect.bisect_right(bl, E) - 1
        if i < 0:
            continue
        B = bl[i]
        if E - B > gap:
            continue
        out[a] = bases[B] + (E - B)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 7:
        print(__doc__); raise SystemExit(2)
    r = resolve(*sys.argv[1:7])
    print(f"# accessor-path resolved {len(r)} data refs")
    for D, Dp in sorted(r.items()):
        print(f"{D:#x}\t{Dp:#x}")
