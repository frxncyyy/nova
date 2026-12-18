#!/usr/bin/env python3
"""Ghidra-backed cross-model function matcher + address resolver.

A stronger alternative to `fwresolve` for porting NOVA across Lumix models. Where
`fwresolve` uses a lightweight raw-byte shape hash (tops out ~24% of NOVA's
firmware refs on GX80->G80), this consumes Ghidra's full auto-analysis of both
decrypted programs: Ghidra finds ~45% more functions and disassembles ARM/Thumb
cleanly. On GX80->G80 this roughly doubles coverage (~46%).

Inputs are the TSVs produced by `ghidra/ExportFuncs.java` run under Ghidra headless
on each model's decrypted `program.plaintext.bin` (raw ARM, base 0x20000). Each row:
  entry(hex)  instr_count  mnemonic_sig(hex)  callee_entries(comma hex)

Matching, in two stages, REFUSE-by-default:
  1. Signature seed  : functions whose mnemonic signature (operands dropped, so it
     survives relocation) is UNIQUE in both images -> paired. Confidence 'sig'.
  2. Callgraph props : iteratively, an unmatched function whose matched callee-set
     (and, for the top tier, caller-set) maps to exactly one unmatched target is
     paired. Both agree -> 'cg2' (verified); callee-only -> 'cg1' (speculative).

Confidence tiers for resolved addresses:
  verified   : enclosing function paired via 'sig' or 'cg2' (both-sides callgraph).
  speculative: paired via 'cg1' (one-sided) -- treat as a lead, verify by disasm.
  manual     : enclosing function unmatched -> genuine cross-model divergence, RE by hand.

Usage:
  ghidra_resolve.py SRC_FUNCS.tsv TGT_FUNCS.tsv ADDR [ADDR ...]
  ghidra_resolve.py SRC_FUNCS.tsv TGT_FUNCS.tsv --map addrmap_v12_v13.tsv --col v13
      -> resolve every program-range address in that column, print a tier summary
         and write <SRC_FUNCS dir>/resolved.tsv
"""
import sys, os, bisect, collections

BASE = 0x20000
PROG_END = 0x920000
INTER_FN_GAP = 0x2000
MIN_INSN = 6          # ignore tiny stubs when seeding on signature (collision-prone)


def load_exports(path):
    d = {}
    for line in open(path):
        p = line.rstrip("\n").split("\t")
        if not p or not p[0]:
            continue
        a = int(p[0], 16)
        d[a] = dict(ni=int(p[1]), sig=p[2],
                    callees=[int(x, 16) for x in p[3].split(",") if x] if len(p) > 3 else [])
    return d


def _callers(d):
    r = collections.defaultdict(list)
    for a, v in d.items():
        for c in v["callees"]:
            r[c].append(a)
    return r


def match(src, tgt, rounds=8):
    """Return (pairs {src_entry: tgt_entry}, conf {src_entry: 'sig'|'cg2'|'cg1'})."""
    cs = collections.Counter(v["sig"] for v in src.values() if v["ni"] >= MIN_INSN)
    ct = collections.Counter(v["sig"] for v in tgt.values() if v["ni"] >= MIN_INSN)
    inv = {v["sig"]: a for a, v in tgt.items() if v["ni"] >= MIN_INSN}
    pairs, conf = {}, {}
    for a, v in src.items():
        if v["ni"] >= MIN_INSN and cs[v["sig"]] == 1 and ct.get(v["sig"], 0) == 1:
            pairs[a] = inv[v["sig"]]; conf[a] = "sig"
    sr, tr = _callers(src), _callers(tgt)
    for _ in range(rounds):
        tm = set(pairs.values())
        idx_ce, idx_cr = collections.defaultdict(list), collections.defaultdict(list)
        for a in tgt:
            if a in tm:
                continue
            fe = frozenset(c for c in tgt[a]["callees"] if c in tm)
            fr = frozenset(c for c in tr[a] if c in tm)
            if len(fe) >= 2:
                idx_ce[fe].append(a)
            if len(fr) >= 2:
                idx_cr[fr].append(a)
        added = 0
        for a in src:
            if a in pairs:
                continue
            fe = frozenset(pairs[c] for c in src[a]["callees"] if c in pairs)
            fr = frozenset(pairs[c] for c in sr[a] if c in pairs)
            ce = idx_ce.get(fe) if len(fe) >= 2 else None
            cr = idx_cr.get(fr) if len(fr) >= 2 else None
            if ce and len(ce) == 1 and cr and len(cr) == 1 and ce[0] == cr[0]:
                pairs[a] = ce[0]; conf[a] = "cg2"; added += 1
            elif ce and len(ce) == 1 and not cr:
                pairs[a] = ce[0]; conf[a] = "cg1"; added += 1
        if not added:
            break
    return pairs, conf


class GhidraResolver:
    def __init__(self, src_funcs_path, tgt_funcs_path):
        self.src = load_exports(src_funcs_path)
        self.tgt = load_exports(tgt_funcs_path)
        self.pairs, self.conf = match(self.src, self.tgt)
        self.entries = sorted(self.src)

    def resolve(self, addr):
        a = addr & ~1
        if not (BASE <= a < PROG_END):
            return dict(addr=addr, new=None, tier="manual", why="out of program range")
        i = bisect.bisect_right(self.entries, a) - 1
        if i < 0:
            return dict(addr=addr, new=None, tier="manual", why="before first function")
        s = self.entries[i]
        if (a - s) >= INTER_FN_GAP or s not in self.pairs:
            return dict(addr=addr, new=None, tier="manual", why="enclosing function unmatched")
        c = self.conf[s]
        tier = "verified" if c in ("sig", "cg2") else "speculative"
        new = self.pairs[s] + (a - s) + (addr & 1)
        return dict(addr=addr, new=new, tier=tier, why=f"fn {s + BASE - BASE:#x}->{self.pairs[s]:#x} [{c}], +{a - s:#x}")


def main():
    args = sys.argv[1:]
    if len(args) < 3:
        print(__doc__); return 2
    R = GhidraResolver(args[0], args[1])
    if "--map" in args:
        import csv
        k = args.index("--map"); mapf = args[k + 1]
        col = args[args.index("--col") + 1] if "--col" in args else "v13"
        rows = list(csv.DictReader(open(mapf, encoding="utf-8", errors="ignore"), delimiter="\t"))
        tier = collections.Counter(); out = []
        for r in rows:
            v = (r.get(col) or "").strip()
            if not (v.startswith("0x") and BASE <= (int(v, 16) & ~1) < PROG_END):
                continue
            res = R.resolve(int(v, 16)); tier[res["tier"]] += 1
            out.append((v, hex(res["new"]) if res["new"] else "-", res["tier"], r.get("kind", ""), r.get("users", "")))
        tot = sum(tier.values())
        for t in ("verified", "speculative", "manual"):
            print(f"  {t:12} {tier[t]:4}  {100 * tier[t] / tot:.0f}%")
        print(f"  auto (verified+speculative): {100 * (tier['verified'] + tier['speculative']) / tot:.0f}%")
        dst = os.path.join(os.path.dirname(os.path.abspath(args[0])), "resolved.tsv")
        with open(dst, "w", encoding="utf-8") as f:
            f.write("src\ttgt\ttier\tkind\tsites\n")
            for row in sorted(out, key=lambda w: (w[2] != "manual",)):
                f.write("\t".join(row) + "\n")
        print("wrote", dst)
        return 0
    for s in args[2:]:
        r = R.resolve(int(s, 0))
        new = f"{r['new']:#010x}" if r["new"] else "-"
        print(f"{r['addr']:#010x} -> {new:>12s}  {r['tier']:11s}  {r['why']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
