"""fwcmp.py -- quick twin check: normalized-instruction agreement of v12 vs g80 at given addresses.
   usage: python fwcmp.py NAME:v12addr:g80addr ...   (NAME ending in ! = ARM mode)"""
import sys, re
import fwdis as fwd
def norm(line):
    s = line.split(None,1)[1] if line else ""
    s = re.sub(r";.*", "", s); s = re.sub(r"#0x[0-9a-f]{4,}", "#ADDR", s)
    return s.strip()
def cmp(a12, ag, n=30, arm=False):
    A = fwd.dis("v12", a12, n, arm); B = fwd.dis("g80", ag, n, arm)
    same = sum(1 for x,y in zip(A,B) if norm(x)==norm(y))
    return same, min(len(A),len(B))
if __name__ == "__main__":
    for p in sys.argv[1:]:
        name, a, b = p.split(":"); arm = name.endswith("!")
        s, n = cmp(int(a,16), int(b,16), 30, arm); print("%-14s v12 %s g80 %s : %d/%d" % (name, a, b, s, n))
