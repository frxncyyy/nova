#!/usr/bin/env python3
"""Cross-model firmware address resolver.

Map an address in a SOURCE model's decrypted program to the equivalent address in
a TARGET model's program, by function-shape anchoring (see fwsig). This is the
cross-MODEL counterpart to fwreloc: fwreloc assumes the two images differ only by
small piecewise byte shifts (a minor firmware revision, e.g. GX80 v1.2 -> v1.3);
that assumption is false between different models (GX80/MC262 -> G80/MC361), where
functions are genuinely relocated, not shifted.

Method
------
1. Fingerprint both programs: for every detected function entry, a normalised hash
   (fwsig.norm_hash) that masks branch targets, movw/movt immediates and absolute
   pointers -- so it captures instruction SHAPE, independent of where the function
   or its callees live.
2. Pair functions whose normalised hash is UNIQUE in both images (fwsig.match).
   Ambiguous or unmatched functions are never paired -- REFUSE, don't guess.
3. To resolve address A:
     - find the source function F that encloses A (largest entry <= A, within span);
     - if F is uniquely matched to a target function F', then because equal
       normalised hashes imply identical instruction layout and length, the byte
       offset (A - F) names the SAME instruction/word inside F'. The resolved
       address is base + start(F') + (A - F).
     - otherwise REFUSE (caller must anchor/relocate that one by hand).

Confidence
----------
  high   : A is a function entry (offset 0) in a uniquely-matched function.
  layout : A is interior to a uniquely-matched function; correctness rests on the
           layout-equality invariant above (same shape => same boundaries).
  refuse : out of range, inter-function gap/data, or enclosing function unmatched.

The 'layout' tier is still verification-grade for relocating a call site or a
literal-pool reference, because only the instruction's POSITION matters there, not
the masked operand value. Callers that need certainty should spot-check 'layout'
hits by disassembly.

Usage
-----
  fwresolve.py SRC_PROGRAM TGT_PROGRAM ADDR [ADDR ...]   # resolve addresses
  fwresolve.py --stats SRC_PROGRAM TGT_PROGRAM           # coverage summary
Programs are decrypted `program.plaintext.bin` images (see fwdecrypt). Default
link base 0x20000; override with --base 0xXXXXX.
"""
import sys, os, bisect, json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwsig

DEFAULT_BASE = 0x20000
INTER_FN_GAP = 0x2000   # max bytes past a function entry still considered "inside" it


class Resolver:
    def __init__(self, src_img, tgt_img, base=DEFAULT_BASE):
        self.base = base
        self.src = src_img
        self.tgt = tgt_img
        self.fp_s = fwsig.fingerprint(src_img, base)
        self.fp_t = fwsig.fingerprint(tgt_img, base)
        self.pairs = fwsig.match(self.fp_s, self.fp_t)      # {src_off: tgt_off}
        self.starts = sorted(self.fp_s)
        # span of each source function = distance to the next entry (capped)
        self.span = {}
        for i, s in enumerate(self.starts):
            nxt = self.starts[i + 1] if i + 1 < len(self.starts) else s + INTER_FN_GAP
            self.span[s] = min(nxt - s, INTER_FN_GAP)

    def resolve(self, addr):
        thumb = addr & 1
        a = addr & ~1
        off = a - self.base
        if off < 0 or off >= len(self.src):
            return dict(addr=addr, new=None, conf='refuse', why='out of program range')
        i = bisect.bisect_right(self.starts, off) - 1
        if i < 0:
            return dict(addr=addr, new=None, conf='refuse', why='before first function entry')
        s = self.starts[i]
        doff = off - s
        if doff >= self.span[s]:
            return dict(addr=addr, new=None, conf='refuse', why='inter-function gap / data region')
        if s not in self.pairs:
            return dict(addr=addr, new=None, conf='refuse', why='enclosing function not uniquely matched')
        ts = self.pairs[s]
        new = self.base + ts + doff + thumb
        conf = 'high' if doff == 0 else 'layout'
        return dict(addr=addr, new=new, conf=conf,
                    why=f'fn {self.base + s:#x}->{self.base + ts:#x} shape-matched, +{doff:#x}')

    def stats(self, addrs=None):
        """If addrs given, coverage over those; else over all source function entries."""
        if addrs is None:
            addrs = [self.base + s for s in self.starts]
        out = dict(total=len(addrs), high=0, layout=0, refuse=0)
        for a in addrs:
            out[self.resolve(a)['conf']] += 1
        return out


def _load(path):
    with open(path, 'rb') as f:
        return f.read()


def main():
    args = sys.argv[1:]
    base = DEFAULT_BASE
    if '--base' in args:
        k = args.index('--base'); base = int(args[k + 1], 0); del args[k:k + 2]
    stats = '--stats' in args; args = [x for x in args if x != '--stats']
    js = '--json' in args; args = [x for x in args if x != '--json']
    if len(args) < 2:
        print(__doc__); return 2
    src, tgt = _load(args[0]), _load(args[1])
    R = Resolver(src, tgt, base)
    if stats:
        print(json.dumps(R.stats(), indent=1)); return 0
    out = [R.resolve(int(s, 0)) for s in args[2:]]
    if js:
        print(json.dumps(out, indent=1))
    else:
        for r in out:
            new = f"{r['new']:#010x}" if r['new'] is not None else '-'
            print(f"{r['addr']:#010x} -> {new:>12s}  {r['conf']:6s}  {r['why']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
