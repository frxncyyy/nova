"""litvote.py -- verify a v12 RAM constant on the G80: every v12 `ldr rX,=V` site is twinned (masked pattern) and the
G80 twin's literal is read. Prints the vote.  usage: python litvote.py V [V ...]   (images: program + postboot1)"""
import sys, struct, re
from collections import Counter
import fwdis as f, fwtwin as t
def ldr_sites(k, v):
    d = f.img(k); B = f.BASE[k]; pat = struct.pack("<I", v); out = []
    i = d.find(pat)
    while i >= 0:
        if i % 4 == 0:
            slot = i + B
            for s in range(max(B, slot - 1020), slot, 2):
                o = s - B; h = d[o] | d[o+1] << 8
                if (h & 0xf800) == 0x4800 and ((s + 4) & ~3) + (h & 0xff) * 4 == slot: out.append(s)
                elif (h & 0xff7f) == 0xf85f and o + 3 < len(d):
                    h2 = d[o+2] | d[o+3] << 8; off = h2 & 0xfff
                    if ((s + 4) & ~3) + (off if h & 0x80 else -off) == slot: out.append(s)
        i = d.find(pat, i + 1)
    return out
def g80_lit(k, s):
    for ins in f.md.disasm(f.rd(k, s, 4), s):
        if "[pc" in ins.op_str:
            x = ins.op_str.split("#")[-1].rstrip("]"); off = int(x, 16) if "0x" in x else int(x)
            return f.w32(k, ((s + 4) & ~3) + off)
    return None
def vote(v, pairs=(("v12", "g80"), ("v12pb1", "g80pb1"))):
    c = Counter()
    for src, dst in pairs:
        for s in ldr_sites(src, v):
            for n in (16, 12, 10):
                h = t.find(s, n, src, dst)
                if len(h) == 1:
                    g = g80_lit(dst, h[0])
                    if g is not None: c[g] += 1
                    break
    return c
if __name__ == "__main__":
    for a in sys.argv[1:]:
        v = int(a, 16); c = vote(v)
        print("%08x -> %s" % (v, ", ".join("%08x x%d" % kv for kv in c.most_common(4)) or "no twinned sites"))
