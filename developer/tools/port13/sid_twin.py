"""sid_twin.py -- map v1.2 (GX80) firmware string ids to G80 string ids (port13).

Both firmwares keep the English string-pointer array in osdover: entry sid = 0x6000000 + osdover offset of a UTF-16
string (pb1 str_ptr rebases it into the loaded text block). v1.2 array at osdover 0x2e729c (0x1fd7 ids: natmenu item
titles 0x10 "Picture Size", 0x11 "Quality" sit there); G80 at osdover 0x2e74cc (0x2063 ids; equal to the live array at
RAM 0x5204d00, read over USB). Ids are aligned by text with difflib (monotone: the G80 inserted ids), so equal texts at
the same place in the order map, and a repeated text maps to its aligned twin, not just any copy.
usage: sid_twin.py [--tsv out.tsv]    prints stats; the TSV is v12sid<TAB>g80sid<TAB>text"""
import os, sys, struct, difflib
ROOT = os.environ.get("GX80_ROOT") or os.path.join(os.path.dirname(__file__), "..", "..", "..", "firmware", "preserved")
TABLES = (("decrypted_v12", 0x2e729c, 0x1fd7), ("g80_decrypted", 0x2e74cc, 0x2063))

def texts(sub, at, n):
    b = open(os.path.join(ROOT, sub, "osdover.plaintext.bin"), "rb").read()
    out = []
    for p in struct.unpack_from("<%dI" % n, b, at):
        o = p - 0x6000000
        if not 0 <= o < len(b): out.append(None); continue
        e = o
        while e + 1 < len(b) and (b[e] or b[e + 1]) and e - o < 2000: e += 2
        out.append(b[o:e].decode("utf-16-le", "replace"))
    return out

def sid_map():
    v, g = (texts(*t) for t in TABLES)
    m = {}
    sm = difflib.SequenceMatcher(None, v, g, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size): m[blk.a + k] = blk.b + k
    return m, v, g

if __name__ == "__main__":
    m, v, g = sid_map()
    print(f"v12 {len(v)} ids, G80 {len(g)} ids, aligned {len(m)}; same id {sum(1 for a, b in m.items() if a == b)}")
    if "--tsv" in sys.argv:
        with open(sys.argv[sys.argv.index("--tsv") + 1], "w", encoding="utf-8", newline="\n") as f:
            for a in sorted(m): f.write(f"{a:#06x}\t{m[a]:#06x}\t{(v[a] or '')[:40]!r}\n")
