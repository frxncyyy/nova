#!/usr/bin/env python3
"""resolve_content.py -- resolve unresolved program_data/program_code NOVA addresses by unique content match.

The v13->g80 leg fails for program_data whose enclosing structure was resized between models (non-uniform
shift, so no single delta works) and for data-in-code. But the bytes themselves are in both decrypted program
images, so a byte window centred on the v13 address that is UNIQUE in the g80 image pins the g80 address.

Two passes per address, strongest first:
  1. global-unique : a window (growing 24..96 bytes each side) that occurs exactly once in the whole g80 image.
  2. local-unique  : a smaller window (12..48) that occurs exactly once within +/-8 KiB of the g80 address
                     predicted by the nearest already-resolved program neighbour's delta.

Writes new (gx80_v13 -> g80) rows to g80_extra.tsv (source: content / content_local), skipping any already
present. Run mkg80.py first (writes g80_gap.tsv), then this, then mkg80.py again to see the new total.
Needs GX80_ROOT set (decrypted_v13/ and g80_decrypted/ program images). Matches are high-confidence leads,
not hardware-verified; a wrong one is no worse than the unresolved (v12) literal it replaces.

    GX80_ROOT=.../firmware/preserved python resolve_content.py
"""
from __future__ import annotations
import os, sys, re, bisect

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fwreloc import Reloc  # noqa: E402

BASE = 0x20000
GAP = os.path.join(HERE, "g80_gap.tsv")
EXTRA = os.path.join(HERE, "g80_extra.tsv")


def main():
    root = os.environ.get("GX80_ROOT")
    if not root:
        print("set GX80_ROOT to the firmware workspace (holds decrypted_v13/ and g80_decrypted/)", file=sys.stderr)
        return 2
    v13img = open(os.path.join(root, "decrypted_v13", "program.plaintext.bin"), "rb").read()
    g8img = open(os.path.join(root, "g80_decrypted", "program.plaintext.bin"), "rb").read()
    R = Reloc()
    rows = [l.split("\t") for l in open(GAP).read().splitlines()[1:]]

    resolved = []
    for r in rows:
        if len(r) < 9 or r[4] != "resolved" or r[6] not in ("program_data", "program_code"):
            continue
        m = re.search(r"v13 (0x[0-9a-f]+) -> g80 (0x[0-9a-f]+)", r[8])
        if m:
            resolved.append((int(m.group(1), 16), int(r[5], 16)))
    resolved.sort()
    vs = [v for v, g in resolved]

    def estimates(v13):
        i = bisect.bisect_left(vs, v13)
        out = []
        if i < len(resolved):
            out.append(v13 + (resolved[i][1] - resolved[i][0]))
        if i > 0:
            out.append(v13 + (resolved[i - 1][1] - resolved[i - 1][0]))
        return out

    have = set()
    for l in open(EXTRA).read().splitlines()[1:]:
        f = l.split("\t")
        if f:
            try:
                have.add(int(f[0], 16) & ~1)
            except ValueError:
                pass

    todo = sorted({int(r[0], 16) for r in rows
                   if len(r) > 7 and r[4] == "UNRESOLVED" and r[6] in ("program_data", "program_code")
                   and not r[2].endswith(".py") and "natmenu" not in r[2] and "s9menu" not in r[2]})

    added = []
    for a in todo:
        rr = R.reloc(a)
        v13 = rr.get("new") if isinstance(rr, dict) else None
        if not v13 or (v13 & ~1) in have or (v13 & ~1) in {v for v, g, s in added}:
            continue
        o = v13 - BASE
        if not (0 <= o < len(v13img)):
            continue
        g80 = src = None
        for half in (24, 32, 48, 96):                       # pass 1: global unique
            w = v13img[o - half:o + half]
            if len(w) < 2 * half:
                continue
            i = g8img.find(w)
            if i >= 0 and g8img.find(w, i + 1) == -1:
                g80, src = BASE + i + half, "content"
                break
        if g80 is None:                                     # pass 2: local unique
            for half in (12, 16, 24, 48):
                w = v13img[o - half:o + half]
                if len(w) < 2 * half:
                    continue
                for e in estimates(v13):
                    lo, hi = max(0, e - BASE - 0x2000), e - BASE + 0x2000
                    i = g8img.find(w, lo, hi)
                    if i >= 0 and g8img.find(w, i + 1, hi) == -1:
                        g80, src = BASE + i + half, "content_local"
                        break
                if g80 is not None:
                    break
        if g80 is not None:
            added.append((v13 & ~1, g80, src))

    with open(EXTRA, "a") as fh:
        for v, g, s in added:
            fh.write(f"{v:#x}\t{g:#x}\t{s}\n")
    print(f"content-resolved {len(added)} program addresses -> appended to {EXTRA}")
    for v, g, s in added:
        print(f"  v13 {v:#x} -> g80 {g:#x} ({s})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
