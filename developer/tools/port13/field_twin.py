"""field_twin.py -- resolve a v1.2 RAM FIELD address (struct base + offset) on G80 through code twins (port13).

resolve_pbtwin maps struct BASES (pool literals). Fields move inside structs between models (memmode was +0x60 off),
so a relocated base + the v1.2 offset is wrong. For a v1.2 target T this finds every v1.2 access "ldr rN,=L ...
ldr/str{b,h} rX,[rN,#imm]" with L+imm == T (or a literal L == T), locates the G80 twin of the pc-relative load by its
unique token key (resolve_pbtwin.keys), replays the same instruction distance in G80 and reads L'+imm' there.
Votes per candidate are printed; only use a result with several agreeing votes and no conflict, then verify live.
usage: py -3 field_twin.py 0x1f5d499 [0x1d78682 ...]
"""
import os, re, sys, collections
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
import resolve_pbtwin as R
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
SPAN = int(os.environ.get("SPAN", "0x1000"), 0)
MEM = re.compile(r"^(ldr|str)(b|h|sb|sh|d)?(\.w)?$")
def rd(p): return open(p, "rb").read()
def ins_at(img, base, a, n=16):
    return list(md.disasm(img[a - base:a - base + n * 4], a))[:n]
def lit_val(img, base, la):
    o = la - base; return int.from_bytes(img[o:o + 4], "little") if 0 <= o <= len(img) - 4 else None
def accesses(img, base, a, reg, L, window=12):
    """yield (k, imm) for memory ops [reg,#imm] within window insns after the literal load at a (reg not rewritten)"""
    ins = ins_at(img, base, a, window + 1)
    for k, i in enumerate(ins[1:], 1):
        ops = i.op_str
        m = re.search(r"\[(\w+)(?:, #(-?(?:0x)?[0-9a-f]+))?\]", ops)
        if MEM.match(i.mnemonic) and m and m.group(1) == reg:
            yield k, int(m.group(2), 0) if m.group(2) else 0
        if ops.split(",")[0].strip() == reg and not i.mnemonic.startswith("str") and not i.mnemonic.startswith("cmp"):
            break                                                    # reg overwritten
def main(targets):
    ROOT = R.ROOT
    pairs = [("program", rd(os.path.join(ROOT, "decrypted_v12", "program.plaintext.bin")), 0x20000, "v12program",
              rd(os.path.join(ROOT, "g80_decrypted", "program.plaintext.bin")), 0x20000, "g80prog"),
             ("postboot1", rd(os.path.join(ROOT, "decrypted_v12", "postboot1.plaintext.bin")), 0x920000, "v12postboot1",
              rd(os.path.join(ROOT, "g80_postboot_ram.bin")), 0x920000, "g80pb")]
    for T in targets:
        votes = collections.Counter(); ev = collections.defaultdict(list)
        for name, vimg, vb, vc, gimg, gb, gc in pairs:
            vs = R.cached(vc, vimg, vb); gs = R.cached(gc, gimg, gb)
            gidx = collections.defaultdict(list)
            for j, (a, t, lit) in enumerate(gs):
                if lit is not None:
                    for k in R.keys(gs, j): gidx[k].append(j)
            for i, (a, t, lit) in enumerate(vs):
                if lit is None: continue
                L = lit_val(vimg, vb, lit)
                if L is None or not (T - SPAN <= L <= T + 0x100): continue
                reg = t.split()[1]
                hits = [(k, imm) for k, imm in accesses(vimg, vb, a, reg, L) if L + imm == T]
                if not hits: continue
                gj = None
                for key in R.keys(vs, i):
                    c = gidx.get(key, [])
                    if len(c) == 1: gj = c[0]; break
                if gj is None: continue
                ga, gt, glit = gs[gj]; GL = lit_val(gimg, gb, glit)
                if GL is None: continue
                greg = gt.split()[1]
                gacc = dict(accesses(gimg, gb, ga, greg, GL))
                for k, imm in hits:
                    if k in gacc:
                        g = GL + gacc[k]; votes[g] += 1; ev[g].append(f"{name} v12 {a:#x}->g80 {ga:#x} (+{imm:#x} -> +{gacc[k]:#x})")
        print(f"{T:#x}: " + (", ".join(f"{g:#x} x{n}" for g, n in votes.most_common(6)) or "no twin"))
        for g, n in votes.most_common(2):
            for e in ev[g][:3]: print("    ", e)
if __name__ == "__main__":
    main([int(x, 16) for x in sys.argv[1:]])
