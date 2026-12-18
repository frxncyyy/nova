"""fwtwin.py -- find the G80 twin of a v12 code address by a masked byte pattern (branches and literal offsets masked).
   usage: python fwtwin.py [n=20] v12addr ..."""
import sys, re
import fwdis as fwd
def pattern(k, a, n):
    a &= ~1; pat = b""; cnt = 0; arm=False
    for i in fwd.md.disasm(fwd.rd(k, a, n*4+8), a):
        b = bytes(i.bytes); m = i.mnemonic; o = i.op_str
        if m in ("bl","blx","b.w") or (m.startswith("b") and len(b)==4 and "#0x" in o):
            pat += b"." * len(b)
        elif "[pc" in o or m.startswith("adr"):
            pat += (b"." + re.escape(b[1:2])) if len(b)==2 else (re.escape(b[:2]) + b"..")
        else:
            pat += re.escape(b)
        cnt += 1
        if cnt >= n: break
    return pat
def find(a, n=20, k="v12", dst="g80"):
    p = re.compile(pattern(k, a, n), re.S); d = fwd.img(dst); B = fwd.BASE[dst]
    return [m.start()+B for m in p.finditer(d) if (m.start() & 1) == 0]
if __name__ == "__main__":
    n = 20; src, dst = "v12", "g80"
    for s in sys.argv[1:]:
        if s.startswith("n="): n = int(s[2:]); continue
        if s.startswith("src="): src = s[4:]; continue
        if s.startswith("dst="): dst = s[4:]; continue
        a = int(s, 16); h = find(a, n, src, dst)
        print("%x -> %s" % (a, " ".join("%x" % x for x in h[:6]) + (" (+%d)" % (len(h)-6) if len(h) > 6 else "")))
