#!/usr/bin/env python3
"""Pin the exact interior address of a 'located' ref inside its rewritten twin.

A 'located' ref (bsim_match.py) has a confirmed twin function but a non-1:1 layout, so
its interior offset is not valid. This aligns the single ref instruction inside the twin
using INDEPENDENT evidence only, and refuses otherwise:

  callee-map : the ref instruction is a branch/call whose target maps (pairs[C]) to a
               unique instruction in the twin with that mapped target. Strong.
  bracket    : the ref sits after a mapped-callee anchor; count same-mnemonic instructions
               from the anchor in both functions. Strong when an anchor exists nearby.

Anything without such an anchor is REFUSED (reported '-'), not guessed by global ordinal
position (which bracketing showed is unreliable in rewritten regions). Needs per-instruction
detail from ghidra/ResolveData.java mode 'funcdetail' on both models.

Usage: align_located.py SRC_DETAIL TGT_DETAIL LOCATED_PAIRS.tsv PAIRS.tsv
  PAIRS.tsv: src_fn_hex<TAB>twin_fn_hex  (dump BSimMatcher.pairs)
"""
import sys, csv, collections


def load_detail(p):
    d = collections.defaultdict(list)
    for line in open(p):
        x = line.rstrip("\n").split("\t")
        if len(x) < 3 or x[1] == "NOFUNC":
            continue
        d[int(x[0], 16)].append((int(x[1], 16), x[2],
                                 [int(t, 16) for t in x[3].split(",") if t] if len(x) > 3 else []))
    for k in d:
        d[k].sort()
    return d


def align(src_detail, tgt_detail, located_pairs, pairs_tsv):
    SD = load_detail(src_detail); TD = load_detail(tgt_detail)
    PAIRS = {}
    for line in open(pairs_tsv):
        a, b = line.split()[:2]; PAIRS[int(a, 16)] = int(b, 16)
    results = []
    for r in csv.DictReader(open(located_pairs), delimiter="\t"):
        v = int(r["v13"], 16); sf = int(r["srcfn"], 16); tw = int(r["twin"], 16); off = int(r["off"], 16)
        sins = SD.get(sf, []); tins = TD.get(tw, [])
        if not sins or not tins:
            results.append((r["v13"], None, "no-detail")); continue
        si = max((k for k, i in enumerate(sins) if i[0] <= off), default=None)
        if si is None:
            results.append((r["v13"], None, "before-fn")); continue
        I = sins[si]; delta = off - I[0]; mnem = I[1]
        sa = {k: PAIRS[i[2][0]] for k, i in enumerate(sins) if i[2] and i[2][0] in PAIRS}
        ta = {}
        for k, i in enumerate(tins):
            if i[2] and i[2][0] in PAIRS.values():
                ta.setdefault(i[2][0], k)
        pick = how = None
        prev = [k for k in sa if k <= si]
        if prev:
            pk = max(prev); twc = sa[pk]
            if twc in ta:
                tk = ta[twc]
                if si == pk:
                    pick, how = tins[tk], "anchor-self"
                else:
                    cnt = sum(1 for k in range(pk + 1, si + 1) if sins[k][1] == mnem)
                    c = 0
                    for j in range(tk + 1, len(tins)):
                        if tins[j][1] == mnem:
                            c += 1
                            if c == cnt:
                                pick, how = tins[j], "bracket"; break
        if pick is None and I[2] and I[2][0] in PAIRS:
            hit = [i for i in tins if i[1] == mnem and PAIRS[I[2][0]] in i[2]]
            if len(hit) == 1:
                pick, how = hit[0], "callee-map"
        if pick is None:
            results.append((r["v13"], None, "refused-no-anchor"))
        else:
            results.append((r["v13"], hex(tw + pick[0] + delta), how))
    return results


if __name__ == "__main__":
    if len(sys.argv) < 5:
        print(__doc__); raise SystemExit(2)
    res = align(*sys.argv[1:5])
    conf = sum(1 for _, a, _ in res if a)
    print(f"located refs: {len(res)}; confirmed (independent anchor): {conf}; refused: {len(res)-conf}")
    for v, a, how in res:
        print(f"  {v} -> {a or '-'}  {how}")
