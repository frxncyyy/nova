"""audit_calls.py -- check every relocated code address of a generated G80 tree by code shape (port13).

For each G80_REWRITE.tsv row of kind addr:call / addr:patch / addr:fninfo / addr:ref whose old and new addresses are
code (program image < 0x8215f6 or the postboot1 dump 0x920000..), compare the first N Thumb instructions at the v1.2
address with those at the G80 address, immediates stripped. MISMATCH rows are suspects: a wrong call target or a
patch site that is not the twin. usage: py -3 audit_calls.py TREE [N]
"""
import os, re, sys, csv
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..", "..", "firmware", "preserved")
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB); IMM = re.compile(r"#-?(0x)?[0-9a-f]+")
def rd(p): return open(os.path.join(ROOT, p), "rb").read()
V = [(0x20000, rd("decrypted_v12/program.plaintext.bin")), (0x920000, rd("decrypted_v12/postboot1.plaintext.bin"))]
G = [(0x20000, rd("g80_decrypted/program.plaintext.bin")), (0x920000, rd("g80_postboot_ram.bin"))]
def toks(imgs, a, n):
    a &= ~1
    for b, img in imgs:
        if b <= a < b + len(img) - 4:
            out = []
            for i in md.disasm(img[a - b:a - b + n * 4], a):
                t = i.mnemonic.split(".")[0]
                out.append(t if t in ("bl", "blx", "b") or t.startswith("b") and len(t) <= 3 else i.mnemonic + " " + IMM.sub("#", i.op_str))
                if len(out) == n: break
            return out
    return None
def main(tree, n=8):
    seen = set(); bad = 0; ok = 0
    for r in csv.DictReader(open(os.path.join(tree, "G80_REWRITE.tsv"), encoding="utf-8"), delimiter="\t"):
        if r["kind"] not in ("addr:call", "addr:patch", "addr:fninfo", "addr:ref"): continue
        m = re.search(r"v12 (0x[0-9a-f]+)", r["evidence"] or ""); 
        if not m: continue
        va = int(m.group(1), 16); ga = int(re.sub(r"[uU]$", "", r["new"]), 16)
        if (va, ga) in seen: continue
        seen.add((va, ga))
        a, b = toks(V, va, n), toks(G, ga, n)
        if a is None or b is None or not a: continue
        same = sum(x == y for x, y in zip(a, b))
        if same < len(a):
            bad += 1; print(f"MISMATCH {same}/{len(a)} {r['kind']:12} v12 {va:#x} -> g80 {ga:#x}  {r['file']}:{r['line']}")
        else: ok += 1
    print(f"{ok} match, {bad} mismatch")
if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
