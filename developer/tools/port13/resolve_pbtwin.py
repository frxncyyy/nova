"""resolve_pbtwin.py -- resolve unresolved RAM addresses through code twins (port13, G80).

Every image (v12 program/postboot1/2/5; G80 program + the postboot RAM dump g80_postboot_ram.bin based at 0x920000)
is linearly disassembled as Thumb into a token stream: mnemonic + register operands, every immediate stripped (G80 is
the same source built differently: struct offsets and branch targets move, instruction shapes mostly do not). Every
pc-relative load is an anchor, keyed by the K tokens after it and the K tokens before it. For a v12 address R
(unresolved addr:ram in g80_gap.tsv), each v12 load of a pool word R+d (|d| <= 0x40) looks up its keys in the G80 index;
a key that is unique there names the G80 twin load, whose literal L votes for L-d. Candidates with no conflicting
vote go to g80_pbtwin.tsv for live verification and promotion to g80_extra.tsv.
Validated on hand-resolved pairs: 0x3c5b1f4 -> 0x3c5b178 (memmode), 0x1fc88bc -> 0x202ab54 (key struct).
"""
import os, re, struct, sys, collections, pickle
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("GX80_ROOT", os.path.join(HERE, "..", "..", "..", "firmware", "preserved"))
K = 6
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
IMM = re.compile(r"#-?(0x)?[0-9a-f]+")

def stream(img, base):
    """[(addr, token, lit_addr_or_None)] linear Thumb disassembly, resyncing over undecodable halfwords"""
    out = []; off = 0; n = len(img)
    while off < n - 2:
        got = False
        for a, sz, mn, ops in md.disasm_lite(img[off:off + 0x10000], base + off):
            got = True
            lit = None
            if mn.startswith("ldr") and "[pc" in ops:
                m = re.search(r"#(-?(?:0x)?[0-9a-f]+)\]", ops); imm = int(m.group(1), 0) if m else 0
                lit = ((a + 4) & ~3) + imm
                tok = mn + " " + ops.split(",")[0] + " LIT"
            elif mn in ("bl", "blx") or mn.startswith("b") and not mn.startswith("bic") and not mn.startswith("bfi"):
                tok = mn.split(".")[0]
            else:
                tok = mn + " " + IMM.sub("#", ops)
            out.append((a, tok, lit))
            off = a - base + sz
            if off >= n - 2 or (a - base + sz) % 0x10000 == 0: break
        if not got: off += 2
    return out

def cached(name, img, base):
    p = os.path.join(HERE, "cache", f"tok_{name}.pkl")
    if os.path.exists(p): return pickle.load(open(p, "rb"))
    s = stream(img, base); os.makedirs(os.path.dirname(p), exist_ok=True); pickle.dump(s, open(p, "wb")); return s

def keys(s, i):
    f = tuple(t for _, t, _ in s[i:i + K + 1]); b = tuple(t for _, t, _ in s[max(0, i - K):i + 1])
    return ("f",) + f, ("b",) + b

def main():
    rd = lambda p: open(p, "rb").read()
    G = []
    for name, p, base in (("g80prog", os.path.join(ROOT, "g80_decrypted", "program.plaintext.bin"), 0x20000),
                          ("g80pb", os.path.join(ROOT, "g80_postboot_ram.bin"), 0x920000)):
        img = rd(p); G.append((name, img, base, cached(name, img, base)))
    V = []
    for n, base in (("program", 0x20000), ("postboot1", 0x920000), ("postboot2", 0xd20000), ("postboot5", 0x1360000)):
        img = rd(os.path.join(ROOT, "decrypted_v12", n + ".plaintext.bin")); V.append((n, img, base, cached("v12" + n, img, base)))
    # G80 anchor index per image group (program <-> program, postboot <-> postboot dump)
    idx = {}
    for name, img, base, s in G:
        d = collections.defaultdict(list)
        for i, (a, t, lit) in enumerate(s):
            if lit is not None:
                for k in keys(s, i): d[k].append(i)
        idx[name] = d
    gap = [l.split("\t") for l in open(os.path.join(HERE, "g80_gap.tsv")).read().splitlines()[1:]]
    targets = sorted({int(r[0], 16) for r in gap if len(r) > 6 and r[4] == "UNRESOLVED" and r[1] == "addr:ram"})
    if len(sys.argv) > 1: targets = [int(x, 16) for x in sys.argv[1:]]
    want = {}
    for R in targets:
        for dd in range(-0x40, 0x44, 4): want.setdefault((R + dd) & 0xffffffff, []).append((R, dd))
    votes = collections.defaultdict(collections.Counter)
    for n, img, base, s in V:
        gname = "g80prog" if n == "program" else "g80pb"
        gimg, gbase, gs = next((x[1], x[2], x[3]) for x in G if x[0] == gname)
        for i, (a, t, lit) in enumerate(s):
            if lit is None or not (0 <= lit - base <= len(img) - 4): continue
            val = struct.unpack_from("<I", img, lit - base)[0]
            if val not in want: continue
            for k in keys(s, i):
                hits = idx[gname].get(k, [])
                if len(hits) != 1: continue
                ga, gt, glit = gs[hits[0]]
                if glit is None or not (0 <= glit - gbase <= len(gimg) - 4): continue
                L = struct.unpack_from("<I", gimg, glit - gbase)[0]
                for R, dd in want[val]: votes[R][(L - dd) & 0xffffffff] += 1
    rows = []
    for R in targets:
        c = votes.get(R)
        if not c: print(f"{R:#x}: no twin"); continue
        (best, nb), = c.most_common(1); conf = sum(c.values()) - nb
        print(f"{R:#x} -> {best:#x}  votes {nb} conflicts {conf}   {dict(c.most_common(3))}")
        rows.append((R, best, nb, conf))
    with open(os.path.join(HERE, "g80_pbtwin.tsv"), "w", newline="\n") as f:
        f.write("gx80_v13\tg80\tsource\n")
        for R, best, nb, conf in rows: f.write(f"{R:#x}\t{best:#x}\tpbtwin votes={nb} conflicts={conf}\n")

if __name__ == "__main__":
    main()
