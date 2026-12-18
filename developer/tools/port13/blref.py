"""blref.py -- list Thumb BL/B.W callers of a target in an image.  usage: python blref.py img target [lo hi]"""
import sys, fwdis as f
def callers(k, t, lo=None, hi=None):
    d = f.img(k); B = f.BASE[k]; out = []
    lo = (lo or B) - B; hi = min((hi or B + len(d)) - B, len(d) - 4)
    for o in range(lo, hi, 2):
        h1 = d[o] | d[o+1] << 8; h2 = d[o+2] | d[o+3] << 8
        if (h1 & 0xf800) == 0xf000 and (h2 & 0xd000) in (0xd000, 0x9000):
            s = (h1 >> 10) & 1; j1 = (h2 >> 13) & 1; j2 = (h2 >> 11) & 1; i1 = 1 - (j1 ^ s); i2 = 1 - (j2 ^ s)
            off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
            if s: off -= 1 << 25
            if o + B + 4 + off == t: out.append(o + B)
    return out
if __name__ == "__main__":
    a = sys.argv; r = callers(a[1], int(a[2], 16), *(int(x, 16) for x in a[3:5]))
    print(" ".join("%x" % x for x in r))
