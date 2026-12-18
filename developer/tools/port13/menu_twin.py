"""menu_twin.py -- map v1.2 menu .data RAM addresses (native page tables, value lists) to G80 RAM (port13).

The native menu tables are initialised .data: v1.2 RAM = image + 0x15af914 (the Photo Style value list 0x1d22594 is
image 0x772c80; all five natmenu row signatures match there), G80 RAM = image + 0x158bc14 (the same list is image
0x7b967c, RAM 0x1d45290 in a live dump; the .data copy runs from RAM 0x1d40000). Rows are {u16 id, u8 state, u8 type,
u32 sub}. A v1.2 address is matched by the rows around it (id and type of +-K rows, sub zero or not; the state byte and
the sub pointer values differ), searched in the G80 .data image; only a unique best match is reported.
usage: menu_twin.py [addr ...]   (default: every unresolved 'ram' address in g80_gap.tsv within 0x1d1f000..0x1d30000)
prints TSV rows for g80_override.tsv (key = v1.3 address from fwreloc, as mkg80 expects)."""
import os, sys, struct
ROOT = os.environ.get("GX80_ROOT") or os.path.join(os.path.dirname(__file__), "..", "..", "..", "firmware", "preserved")
V = open(os.path.join(ROOT, "decrypted_v12", "program.plaintext.bin"), "rb").read()
G = open(os.path.join(ROOT, "g80_decrypted", "program.plaintext.bin"), "rb").read()
DV, DG = 0x15af914, 0x158bc14
G_LO, G_HI = 0x7b43ec, 0x7d0000          # G80 .data image window searched (menu tables)
K = 4

def row(img, a):                          # image address -> (id, type, has_sub) or None
    o = a - 0x20000
    if o < 0 or o + 8 > len(img): return None
    i, st, ty, sub = struct.unpack_from("<HBBI", img, o)
    return (i, ty, sub != 0)

def sig(img, a):
    return [row(img, a + 8 * k) for k in range(-K, K + 1)]

def match(vram):
    vi = vram - DV
    s = sig(V, vi)
    best, cands = -1, []
    fwd = [x for x in s[K:] if x is not None]
    for gi in range(G_LO & ~1, G_HI, 2):
        t = sig(G, gi)
        if t[K:K + len(fwd)] != fwd: continue          # the row and the rows after it must match (id, type, sub-ness)
        sc = len(fwd) + sum(1 for x, y in zip(s[:K], t[:K]) if x == y and x is not None)   # rows before: tie-break
        if sc > best: best, cands = sc, [gi]
        elif sc == best: cands.append(gi)
    return best, cands

TERM = (0xffff, 0, False)
def is_term(img, a):
    o = a - 0x20000
    return img[o:o + 8] == b"\xff\xff\x00\x00\x00\x00\x00\x00"
def table_of(img, a, lo, hi):           # rows of the table holding a: (start, [(addr, id, type, has_sub)])
    s = a
    while s - 8 >= lo and not is_term(img, s - 8) and s - a > -0x800: s -= 8
    rows, x = [], s
    while x < hi and not is_term(img, x) and x - s < 0x800:
        i, ty, hs = row(img, x); rows.append((x, i, ty, hs)); x += 8
    return s, rows
def match_in_table(vram):
    vi = vram - DV
    vs, vrows = table_of(V, vi, 0x760000, 0x7a0000)
    me = row(V, vi)
    vids = {(i, ty) for _, i, ty, _ in vrows}
    best, cands = -1, []
    for gi in range(G_LO & ~3, G_HI, 4):
        if row(G, gi) != me: continue
        gs, grows = table_of(G, gi, G_LO, G_HI)
        sc = sum(1 for _, i, ty, _ in grows if (i, ty) in vids)
        if sc > best: best, cands = sc, [gi]
        elif sc == best: cands.append(gi)
    return best, cands, len(vrows)

DATA_LO, DATA_HI = 0x760000, 0x7a0000      # v1.2 .data image window holding the menu tables
_parents = None
def parents_of(vstart_ram):                  # v1.2 rows whose sub pointer is this table (RAM address)
    global _parents
    if _parents is None:
        _parents = {}
        for o in range(DATA_LO - 0x20000, DATA_HI - 0x20000, 4):
            i, st, ty, sub = struct.unpack_from("<HBBI", V, o)
            if 0x1d00000 <= sub < 0x1d30000 and ty != 0: _parents.setdefault(sub, []).append(o + 0x20000)
    return _parents.get(vstart_ram, [])

def table_start(img, a):
    s = a
    while not is_term(img, s - 8) and a - s < 0x800: s -= 8
    return s

def map_row(vram, depth=0):                  # v1.2 RAM row address -> (G80 RAM address, how) or (None, why)
    vi = vram - DV
    vs = table_start(V, vi)
    ps = parents_of(vs + DV)
    if ps and depth < 4:                     # a sub table: follow the parent rows' pointers in the G80 image
        got = set()
        for pa in ps:
            gp, how = map_row(pa + DV, depth + 1)
            if gp is None: continue
            got.add(struct.unpack_from("<I", G, gp - DG - 0x20000 + 4)[0])
        if len(got) == 1:
            gs = got.pop(); me = row(V, vi)
            if vi == vs: return gs, f"sub table start via {len(ps)} parent(s)"
            x = gs
            while not is_term(G, x - DG) and x - gs < 0x800:
                if row(G, x - DG) == me: return x, f"row in sub table via parent"
                x += 8
            return None, "row id not in the G80 sub table"
        if len(got) > 1: return None, f"parents disagree {sorted(hex(g) for g in got)}"
    sc, c = match(vram)
    if sc >= K + 1 and len(c) == 1: return c[0] + DG, f"rows {sc}/{2*K+1}"
    sc, c, n = match_in_table(vram)
    if len(c) == 1 and sc * 2 > n: return c[0] + DG, f"table ids {sc}/{n}"
    return None, f"no unique match ({len(c)} candidates)"

def main():
    addrs = [int(a, 0) for a in sys.argv[1:]]
    if not addrs:
        seen = set()
        for ln in open(os.path.join(os.path.dirname(__file__), "g80_gap.tsv"), encoding="utf-8"):
            f = ln.rstrip("\n").split("\t")
            if len(f) > 6 and f[4] != "resolved" and f[6] == "ram":
                a = int(f[0], 16)
                if 0x1d1f000 <= a < 0x1d30000: seen.add(a)
        addrs = sorted(seen)
    sys.path.insert(0, os.path.dirname(__file__))
    from fwreloc import Reloc
    R = Reloc()
    ok = bad = 0
    for a in addrs:
        key = R.reloc(a).get("new") or a
        g, how = map_row(a)
        if g is None:
            bad += 1; print(f"# {a:#x}: {how}", file=sys.stderr); continue
        ok += 1; print(f"{key:#x}\t{g:#x}\tmenu_twin: v1.2 .data {a:#x} (row id {row(V, a - DV)[0]:#x}) {how}")
    print(f"# menu_twin: {ok} mapped, {bad} not", file=sys.stderr)

if __name__ == "__main__":
    main()
