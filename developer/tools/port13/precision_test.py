#!/usr/bin/env python3
"""Measure BSimMatcher precision against the same-model v12->v13 ground truth.

addrmap_v12_v13.tsv maps GX80 v1.2 -> v1.3 addresses (same model, known-correct). Running the
matcher v12->v13 and comparing each predicted v13 address to the true one gives per-tier precision
with no circularity (the matcher never sees the map). This is the 'verify by testing' check for the
cross-model tier labels: the same conservative machinery yields the GX80->G80 'verified' set, so its
precision here bounds how much those labels can be trusted.

Needs ExportFuncs2 + ExportBSim run on both v12 and v13 program.plaintext.bin.
Usage: precision_test.py V12_F2 V12_BSIM V13_F2 V13_BSIM addrmap_v12_v13.tsv
"""
import sys, csv, collections
from bsim_match import BSimMatcher, BASE, PROG_END


def run(v12f2, v12b, v13f2, v13b, mapf):
    M = BSimMatcher(v12f2, v12b, v13f2, v13b)
    stats = collections.defaultdict(lambda: [0, 0, 0])  # tier -> [correct, predicted, interior_correct]
    for r in csv.DictReader(open(mapf, encoding="utf-8", errors="ignore"), delimiter="\t"):
        v12 = (r.get("v12") or "").strip(); v13 = (r.get("v13") or "").strip()
        if not (v12.startswith("0x") and v13.startswith("0x")):
            continue
        a = int(v12, 16); true = int(v13, 16) & ~1
        if not (BASE <= (a & ~1) < PROG_END):
            continue
        res = M.resolve(a)
        if res["new"] is None:
            continue
        ok = (res["new"] & ~1) == true
        s = stats[res["tier"]]; s[1] += 1; s[0] += ok
        if res["off"] != 0:
            s[2] += ok
    for t, (c, n, ic) in sorted(stats.items()):
        if n:
            print(f"  {t:12} precision {c}/{n} = {100*c//n}%  (interior-offset correct: {ic})")
    return stats


if __name__ == "__main__":
    if len(sys.argv) < 6:
        print(__doc__); raise SystemExit(2)
    run(*sys.argv[1:6])
