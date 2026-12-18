#!/usr/bin/env python3
"""Resolve the remaining NOVA program refs with the full BSim matcher (not just the portmap's 394).

The portmap was seeded from a narrower pass. We now have the whole program function match (11k+ verified
twins). For every firmware address NOVA references that is still unresolved, run matcher.resolve() in v1.3
space and keep the verified+exact results. Writes g80_extra.tsv (v13 -> g80), which mkg80.py merges on top
of g80_portmap.tsv and ram_map.tsv.

    v12 addr --[fwreloc 'high']--> v13 addr --[BSimMatcher.resolve, verified+exact]--> g80 addr

Only tier 'verified' with exact==True is written (offset-0 ref, or identical mnemonic layout). Speculative /
located / manual are left for the camera or deeper RE -- same refuse-by-default discipline as the rest.
"""
from __future__ import annotations
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import extract_addrs as X
from fwreloc import Reloc
from bsim_match import BSimMatcher

E = os.path.join(os.path.abspath(os.path.join(HERE, "..", "..", "..")), "firmware", "preserved", "ghidra_exports")


def main():
    src = os.path.abspath(os.path.join(HERE, "..", ".."))
    R = Reloc()
    M = BSimMatcher(f"{E}/gx80_f2.tsv", f"{E}/gx80_bsim.tsv", f"{E}/g80_f2.tsv", f"{E}/g80_bsim.tsv")

    # existing coverage, so we only add
    have = set()
    for fn in ("g80_portmap.tsv", "ram_map.tsv"):
        p = os.path.join(HERE, fn)
        if os.path.exists(p):
            for ln in open(p).read().splitlines()[1:]:
                f = ln.split("\t")
                try:
                    have.add(int(f[0], 16) & ~1)
                except (ValueError, IndexError):
                    pass

    rows, texts, files = X.collect(src)
    want = set()
    for r in rows:
        if r["kind"].startswith("addr:"):
            want.add(r["value"])

    out = {}
    tiers = {}
    for v12 in want:
        rr = R.reloc(v12)
        if rr["new"] is None or rr["conf"] != "high":
            continue
        v13 = rr["new"] & ~1
        if v13 in have or v13 in out:
            continue
        res = M.resolve(v13)
        tiers[res["tier"]] = tiers.get(res["tier"], 0) + 1
        if res["new"] is not None and res["tier"] == "verified" and res["exact"]:
            out[v13] = res["new"] & ~1

    with open(os.path.join(HERE, "g80_extra.tsv"), "w") as fh:
        fh.write("gx80_v13\tg80\tsource\n")
        for v13 in sorted(out):
            fh.write(f"{v13:#x}\t{out[v13]:#x}\tbsim_full\n")
    print(f"NOVA distinct v12 addrs wanted : {len(want)}")
    print(f"already covered (portmap+ram)  : {sum(1 for v in want if (R.reloc(v)['new'] or 1) & ~1 in have)}")
    print(f"newly resolved (verified+exact): {len(out)}")
    print(f"resolve() tiers seen: {tiers}")
    print("wrote g80_extra.tsv")


if __name__ == "__main__":
    sys.exit(main())
