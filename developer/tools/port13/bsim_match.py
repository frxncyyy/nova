#!/usr/bin/env python3
"""Multi-signal cross-model function matcher + BSim candidate generator.

The strongest resolver in this toolchain for porting NOVA across Lumix models.
Consumes two per-model exports produced by the Ghidra headless scripts in
`ghidra/` run on each decrypted `program.plaintext.bin` (raw ARM, base 0x20000):

  <model>_f2.tsv   (ExportFuncs2.java) : entry  ninsn  mnsig  callees  pcodesig  nblocks  constlist
  <model>_bsim.tsv (ExportBSim.java)   : entry  bsim_feature_hashes(csv)

Matching stages, strongest first, REFUSE-by-default:
  1. exact seeds   : functions whose p-code signature (decompiler semantics), else
                     mnemonic signature, else rare-constant-set, is UNIQUE in both.
  2. callgraph     : propagate — an unmatched function whose matched callee-set and
                     caller-set both map to one target (cg2, verified) or callee-only (cg1).
  3. bsim          : feature-vector Jaccard similarity for the still-unmatched; unique
                     best >= 0.80 => bsim_hi (verified-ish), 0.50-0.80 => bsim_lo (lead).
  4. gap           : positional fill — unmatched functions between two matched anchors,
                     in order, when the counts line up (lead only).

Confidence for a resolved address = tier of its enclosing function:
  verified   : exact (pcode/mnem/const) or cg2 or bsim_hi -> interior offset maps 1:1.
  speculative: cg1 / bsim_lo / gap -> right function, but if it was rewritten the exact
               interior offset needs a disasm check. Treat as a strong lead.
  manual     : no match.

Even where a ref is 'manual', `--candidates` emits the top-k BSim-nearest G80 functions
(with similarity) so the RE step is "confirm this suggestion", not "search 19k functions".

Usage:
  bsim_match.py SRC_F2 SRC_BSIM TGT_F2 TGT_BSIM --map addrmap.tsv --col v13 [--out DIR]
"""
import sys, os, csv, bisect, collections, hashlib

BASE = 0x20000
PROG_END = 0x920000
VERIFIED = {"pcode", "mnem", "const", "cg2", "bsim_hi"}


def load_f2(p):
    d = {}
    for line in open(p):
        x = line.rstrip("\n").split("\t")
        if not x or not x[0]:
            continue
        a = int(x[0], 16)
        consts = frozenset(c for c in (x[6].split(";") if len(x) > 6 and x[6] else []) if c)
        d[a] = dict(ni=int(x[1]), mn=x[2],
                    callees=[int(y, 16) for y in x[3].split(",") if y] if len(x) > 3 else [],
                    ps=x[4] if len(x) > 4 else "-", nb=int(x[5]) if len(x) > 5 else 0, consts=consts)
    return d


def load_bsim(p):
    d = {}
    for line in open(p):
        x = line.rstrip("\n").split("\t")
        if x and x[0]:
            d[int(x[0], 16)] = frozenset(f for f in (x[1].split(",") if len(x) > 1 and x[1] else []) if f)
    return d


def _csig(s):
    return hashlib.sha1((";".join(sorted(s))).encode()).hexdigest()[:16]


def _callers(d):
    r = collections.defaultdict(list)
    for a, v in d.items():
        for c in v["callees"]:
            r[c].append(a)
    return r


class BSimMatcher:
    def __init__(self, src_f2, src_bsim, tgt_f2, tgt_bsim):
        self.gx = load_f2(src_f2); self.g8 = load_f2(tgt_f2)
        bx = load_bsim(src_bsim); b8 = load_bsim(tgt_bsim)
        for a in self.gx: self.gx[a]["feat"] = bx.get(a, frozenset())
        for a in self.g8: self.g8[a]["feat"] = b8.get(a, frozenset())
        self.entries = sorted(self.gx)
        self.pairs, self.conf = {}, {}
        self._match()

    def _seed(self, field, cond, name):
        cs = collections.Counter(cond(v) and v[field] for v in self.gx.values())
        ct = collections.Counter(cond(v) and v[field] for v in self.g8.values())
        inv = {v[field]: a for a, v in self.g8.items() if cond(v)}
        for a, v in self.gx.items():
            if cond(v) and cs[v[field]] == 1 and ct.get(v[field], 0) == 1 and a not in self.pairs:
                self.pairs[a] = inv[v[field]]; self.conf[a] = name

    def _match(self):
        gx, g8, pairs, conf = self.gx, self.g8, self.pairs, self.conf
        self._seed("ps", lambda v: v["ps"] != "-" and v["ni"] >= 6, "pcode")
        self._seed("mn", lambda v: v["ni"] >= 6, "mnem")
        for d in (gx, g8):
            for v in d.values():
                v["cs"] = _csig(v["consts"]) if len(v["consts"]) >= 3 else None
        self._seed("cs", lambda v: v.get("cs"), "const")
        sr, tr = _callers(gx), _callers(g8)
        for _ in range(10):
            tm = set(pairs.values()); add = 0
            ice, icr = collections.defaultdict(list), collections.defaultdict(list)
            for a in g8:
                if a in tm: continue
                fe = frozenset(c for c in g8[a]["callees"] if c in tm)
                fr = frozenset(c for c in tr[a] if c in tm)
                if len(fe) >= 2: ice[fe].append(a)
                if len(fr) >= 2: icr[fr].append(a)
            for a in gx:
                if a in pairs: continue
                fe = frozenset(pairs[c] for c in gx[a]["callees"] if c in pairs)
                fr = frozenset(pairs[c] for c in sr[a] if c in pairs)
                ce = ice.get(fe) if len(fe) >= 2 else None
                cr = icr.get(fr) if len(fr) >= 2 else None
                if ce and len(ce) == 1 and cr and len(cr) == 1 and ce[0] == cr[0]:
                    pairs[a] = ce[0]; conf[a] = "cg2"; add += 1
                elif ce and len(ce) == 1 and not cr:
                    pairs[a] = ce[0]; conf[a] = "cg1"; add += 1
            if not add:
                break
        # BSim fuzzy
        tm = set(pairs.values())
        inv = collections.defaultdict(list)
        for a in g8:
            if a not in tm:
                for f in g8[a]["feat"]:
                    inv[f].append(a)
        for a in gx:
            if a in pairs or len(gx[a]["feat"]) < 4:
                continue
            cand = collections.Counter()
            for f in gx[a]["feat"]:
                for b in inv.get(f, ()):
                    cand[b] += 1
            best = sec = 0.0; bb = None
            for b, sh in cand.items():
                if sh < 3: continue
                jac = sh / float(len(gx[a]["feat"] | g8[b]["feat"]))
                if jac > best: sec = best; best = jac; bb = b
                elif jac > sec: sec = jac
            if bb is not None and best >= 0.5 and (best - sec) >= 0.08:
                pairs[a] = bb; conf[a] = "bsim_hi" if best >= 0.8 else "bsim_lo"; tm.add(bb)
        # positional gap-fill
        sent = self.entries; gent = sorted(g8); msrc = sorted(pairs)
        for i in range(len(msrc) - 1):
            s1, s2 = msrc[i], msrc[i + 1]; t1, t2 = pairs[s1], pairs[s2]
            if not (t1 < t2): continue
            gs = [a for a in sent if s1 < a < s2 and a not in pairs]
            gt = [a for a in gent if t1 < a < t2 and a not in tm]
            if gs and len(gs) == len(gt):
                for a, b in zip(gs, gt):
                    pairs[a] = b; conf[a] = "gap"; tm.add(b)
        # candidate index (all tgt fns) for suggestions
        self._inv_all = collections.defaultdict(list)
        for a in g8:
            for f in g8[a]["feat"]:
                self._inv_all[f].append(a)

    def nearest(self, addr):
        """Nearest preceding function entry (no distance cap) — for candidate suggestions."""
        i = bisect.bisect_right(self.entries, addr & ~1) - 1
        return self.entries[i] if i >= 0 else None

    def enclosing(self, addr):
        a = addr & ~1
        s = self.nearest(addr)
        return s if (s is not None and (a - s) < 0x2000) else None

    def resolve(self, addr):
        s = self.enclosing(addr)
        if s is None or s not in self.pairs:
            return dict(new=None, tier="manual", enclosing=s, exact=False)
        t = self.pairs[s]
        off = (addr & ~1) - s
        # Function IDENTITY (twin found) is given by any tier. LAYOUT identity (interior
        # offset maps 1:1) needs an identical mnemonic sequence, else a nonzero offset is
        # unvalidated. offset-0 refs are exact for any identified twin.
        same_layout = self.gx[s]["mn"] == self.g8[t]["mn"]
        exact = (off == 0) or same_layout
        base_ver = self.conf[s] in VERIFIED
        if exact:
            tier = "verified" if base_ver else "speculative"
            new = t + off + (addr & 1)
        else:
            tier = "located"  # twin function known; exact interior address NOT confirmed
            new = None
        return dict(new=new, tier=tier, enclosing=s, how=self.conf[s], exact=exact,
                    twin=t, off=off, same_layout=same_layout)

    def candidates(self, srcfn, k=3):
        if srcfn is None:
            return []
        fa = self.gx[srcfn]["feat"]
        if len(fa) < 4:
            return []
        cnt = collections.Counter()
        for f in fa:
            for b in self._inv_all.get(f, ()):
                cnt[b] += 1
        sc = [(sh / float(len(fa | self.g8[b]["feat"])), b) for b, sh in cnt.items() if sh >= 3]
        sc.sort(reverse=True)
        return sc[:k]


def main():
    args = sys.argv[1:]
    if len(args) < 4 or "--map" not in args:
        print(__doc__); return 2
    outdir = args[args.index("--out") + 1] if "--out" in args else os.path.dirname(os.path.abspath(args[0]))
    col = args[args.index("--col") + 1] if "--col" in args else "v13"
    mapf = args[args.index("--map") + 1]
    M = BSimMatcher(args[0], args[1], args[2], args[3])
    rows = list(csv.DictReader(open(mapf, encoding="utf-8", errors="ignore"), delimiter="\t"))
    tier = collections.Counter(); have_c = 0; out = []
    for r in rows:
        v = (r.get(col) or "").strip()
        if not (v.startswith("0x") and BASE <= (int(v, 16) & ~1) < PROG_END):
            continue
        addr = int(v, 16)
        res = M.resolve(addr); tier[res["tier"]] += 1
        cands = M.candidates(M.nearest(addr))
        cstr = ";".join(f"{c[1]:#x}:{c[0]:.2f}" for c in cands)
        if cands and cands[0][0] >= 0.3:
            have_c += 1
        out.append((v, hex(res["new"]) if res["new"] else "-", res["tier"],
                    res.get("how", ""), r.get("kind", ""), cstr, r.get("users", "")))
    tot = sum(tier.values())
    for t in ("verified", "located", "speculative", "manual"):
        print(f"  {t:12} {tier[t]:4}  {100 * tier[t] // tot}%")
    print(f"  exact address (verified): {100 * tier['verified'] // tot}%")
    print(f"  twin function known (verified+located+speculative): "
          f"{100 * (tier['verified'] + tier['located'] + tier['speculative']) // tot}%")
    print(f"  refs with a plausible G80 candidate (bsim>=0.30): {have_c}/{tot} = {100 * have_c // tot}%")
    dst = os.path.join(outdir, "g80_candidates.tsv")
    with open(dst, "w", encoding="utf-8") as f:
        f.write("src\ttgt\ttier\thow\tkind\tg80_candidates(bsim)\tsites\n")
        for row in sorted(out, key=lambda w: (w[2] != "manual",)):
            f.write("\t".join(row) + "\n")
    print("wrote", dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
