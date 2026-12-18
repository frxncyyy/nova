#!/usr/bin/env python3
"""Confirm a candidate twin by comparing decompiled C structure (the manual-phase check).

For each (src_fn, candidate) pair, parse the two decompiled-C dumps (ghidra/DecompileFn.java output)
and compare structure: number of calls, if / return / loop statements, line count, and shared literal
constants. A candidate that BSim under-scored still confirms here if the control-flow shape matches.

Verdict is deliberately conservative: a near-identical structure on a NON-TRIVIAL function (enough calls
and branches to be distinctive) CONFIRMs; a trivial wrapper (<=1 call, no branch) is reported 'weak'
because many functions share that shape -- confirm those by a mapped shared callee instead.

Usage: decompile_compare.py SRC.c TGT.c PAIRS.tsv   (PAIRS.tsv cols: srcfn,cand,...)
"""
import sys, re, csv


def parse(p):
    blocks = {}; cur = None; buf = []
    for line in open(p):
        m = re.match(r"// ===== ([0-9a-f]+) =====", line)
        if m:
            if cur:
                blocks[cur] = "".join(buf)
            cur = m.group(1); buf = []
        else:
            buf.append(line)
    if cur:
        blocks[cur] = "".join(buf)
    return blocks


def feat(c):
    return dict(
        calls=len(re.findall(r"FUN_[0-9a-f]+\(", c)),
        ifs=c.count("if ("), rets=c.count("return"),
        loops=c.count("while") + c.count("for (") + c.count("do {"),
        consts=set(re.findall(r"0x[0-9a-f]+", c)),
        lines=len([l for l in c.splitlines() if l.strip() and not l.strip().startswith("//")]),
    )


def compare(src_c, tgt_c, pairs_tsv):
    SB = parse(src_c); TB = parse(tgt_c)
    out = []
    for r in csv.DictReader(open(pairs_tsv), delimiter="\t"):
        sf = r["srcfn"].replace("0x", ""); tw = r["cand"].replace("0x", "")
        sc = SB.get(sf); tc = TB.get(tw)
        if not sc or not tc:
            out.append((r["srcfn"], r["cand"], "missing")); continue
        a = feat(sc); b = feat(tc)
        ds = (abs(a["calls"] - b["calls"]) + abs(a["ifs"] - b["ifs"])
              + abs(a["rets"] - b["rets"]) + abs(a["loops"] - b["loops"]))
        trivial = a["calls"] <= 1 and a["ifs"] == 0
        close_lines = abs(a["lines"] - b["lines"]) <= max(5, 0.3 * a["lines"])
        if ds <= 2 and close_lines and not trivial:
            v = "CONFIRM"
        elif ds <= 2 and close_lines:
            v = "weak(trivial)"
        elif ds <= 5:
            v = "close"
        else:
            v = "diff"
        out.append((r["srcfn"], r["cand"], v))
    return out


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__); raise SystemExit(2)
    res = compare(*sys.argv[1:4])
    conf = sum(1 for _, _, v in res if v == "CONFIRM")
    print(f"pairs: {len(res)}; CONFIRM (non-trivial structural twin): {conf}")
    for s, t, v in res:
        print(f"  {s} -> {t}  {v}")
