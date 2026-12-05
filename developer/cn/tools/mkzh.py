#!/usr/bin/env python3
r"""cn/tools/mkzh.py -- pack cn/lang/zh.txt + the subset faces into a:\NOVAZH.BIN.

Why a file of our own instead of a block in NOVALANG.BIN: the Chinese glyph set does not fit the camera's free RAM
(see cn/README.md), so glyphs are read from the card on demand and cached; NOVALANG.BIN's layout has no room for that.
The strings still travel the usual way -- the runtime copies them into RAM once -- so tr() stays a pointer lookup.

File layout (little endian):

    header 40 B   'NZH1' u16 version u8 nfonts u8 pad u16 ncp u16 nstr
                  u32 strtab_off u32 pool_off u32 pool_len u32 cp_off u32 font_off u32 file_len u32 crc32
    strtab        nstr x {u32 id, u16 off}   sorted by id (id = FNV-1a of the English UTF-8, as gen/mkstrings.py)
    pool          UTF-8, each string NUL-terminated
    cp            u16[ncp]  code points in *frequency* order (most used first); the glyph blobs follow the same order,
                            so the hot glyphs of a font are one contiguous read
    per font      20 B {u8 id, u8 px, u16 n, u32 idx_off, u32 blob_off, u32 blob_len, u16 hot_n, u16 pad}
                  idx:  n x {u32 off4, u16 len, u8 by, u8 h}
                  blob: 4-bit RLE, exactly gfx.c's format, 4-aligned

Every character in the set is exactly one em wide (verified for all of them at every size), and bx is always 0, so a
glyph needs only by/h/w(=px)/adv16(=px*16). That is what lets the runtime *measure* text without touching the card.

usage: python3 cn/tools/mkzh.py [-o out/NOVAZH.BIN] [--report out/cn/zh_report.txt] [--hot N]
"""
import argparse, os, struct, sys, zlib
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__)); CN = os.path.dirname(HERE); MOD = os.path.dirname(CN)
from PIL import ImageFont, Image, ImageDraw

FONTS = [  # (id, name, face, px) -- id = glyph-pack index of src/i18n.c FONTS[] (F_XL 6 never draws translated text)
    (0, 'F_XS',  'w19', 13),
    (1, 'F_SM',  'w16', 16),
    (2, 'F_MD',  'w16', 20),
    (3, 'F_MDB', 'w19', 20),
    (4, 'F_LG',  'w19', 27),
    (5, 'F_ROW', 'w16', 24),
    (7, 'F_S9L', 'w16', 30),
]


def fnv(b):
    h = 0x811c9dc5
    for c in b:
        h = ((h ^ c) * 0x01000193) & 0xffffffff
    return h


def unesc(s):
    return s.replace('\\n', '\n').replace('\\\\', '\\')


def parse_zh(path):
    tr, key = {}, None
    for raw in open(path, encoding='utf-8'):
        line = raw.rstrip('\n')
        if not line.strip():
            key = None; continue
        if line.startswith('#') or line.startswith('@'):
            continue
        if line.startswith('= '):
            if key is None:
                sys.exit('%s: translation without an English line: %r' % (path, line))
            tr[key] = unesc(line[2:]); key = None; continue
        key = unesc(line)
    return tr


def english():
    return [unesc(l.rstrip('\n')) for l in open(os.path.join(MOD, 'lang', 'en.txt'), encoding='utf-8')
            if l.strip() and not l.startswith('#')]


def chars_from_extra():
    """CJK characters the firmware's own menu titles need -- see cn/lang/extra_chars.txt for why they are here."""
    path = os.path.join(CN, 'lang', 'extra_chars.txt')
    if not os.path.exists(path):
        return set()
    out = set()
    for line in open(path, encoding='utf-8'):
        if not line.startswith('#'):
            out |= {c for c in line if ord(c) >= 0x2e80}
    return out


def rle(values):
    out = bytearray(); i = 0; n = len(values)
    while i < n:
        v = values[i]; j = i
        if v == 0:
            while j < n and values[j] == 0 and j - i < 128: j += 1
            out.append(0x80 | (j - i - 1))
        else:
            while j < n and values[j] == v and j - i < 8: j += 1
            out.append(((j - i - 1) << 4) | v)
        i = j
    return out


def pad4(b):
    return b + b'\0' * ((-len(b)) % 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--out', default=os.path.join(MOD, 'out', 'NOVAZH.BIN'))
    ap.add_argument('--report', default=os.path.join(MOD, 'out', 'cn', 'zh_report.txt'))
    ap.add_argument('--hot', type=int, default=200, help='characters per font counted as hot (prefill hint)')
    a = ap.parse_args()

    tr = parse_zh(os.path.join(CN, 'lang', 'zh.txt'))
    ens = set(english())
    # lang/en.txt is generated from the tr("...") literals in the sources, so a string that upstream never passes
    # through tr() is not in it -- but the add-on does not need it to be: gfx.c calls tr() on everything it draws, so
    # a table entry keyed on such a literal still lands (that is how the film shelf's hard-coded "COLOUR" is reached).
    # Keeping them costs a few bytes and, if upstream ever renames the text, the entry simply stops being found.
    extra = [k for k in tr if k not in ens]
    if extra:
        print('%d entries not in lang/en.txt (kept: drawn through tr() at the call site): %s' % (len(extra), extra))
    ents = sorted((fnv(k.encode()), v.encode()) for k, v in tr.items())
    if len({e[0] for e in ents}) != len(ents):
        sys.exit('id collision')

    # characters, most used first (ties by code point: reproducible)
    cnt = Counter(c for v in tr.values() for c in v if ord(c) >= 0x2e80)
    # ... plus the characters the firmware's own menu titles can draw. row_label() falls back to nm_title() for
    # rows it does not translate (match == 2), and on a body set to Chinese that title is Chinese; without these
    # glyphs it comes out as "?". Count 0 keeps them behind every character zh.txt actually uses.
    n_extra = 0
    for c in chars_from_extra():
        if c not in cnt:
            cnt[c] = 0
            n_extra += 1
    if n_extra:
        print('%d extra characters for the firmware\'s own titles (cn/lang/extra_chars.txt)' % n_extra)
    chars = [c for c, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]
    occ = sum(cnt.values())
    cps = [ord(c) for c in chars]

    # strings
    pool = bytearray(); tab = bytearray()
    for h, v in ents:
        tab += struct.pack('<IH', h, len(pool)); pool += v + b'\0'
    pool = pad4(bytes(pool))

    # glyphs, per font
    per_font = []; report = []
    for fid, name, face, px in FONTS:
        f = ImageFont.truetype(os.path.join(CN, 'fonts', 'dream-han-sans-cn-%s-subset.ttf' % face), px)
        idx = bytearray(); blob = bytearray(); sizes = []
        for c in chars:
            bb = f.getbbox(c)
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            if w != px:
                sys.exit('%s: %s is %d px wide, expected the em width %d' % (name, c, w, px))
            im = Image.new('L', (w, h), 0); ImageDraw.Draw(im).text((-bb[0], -bb[1]), c, font=f, fill=255)
            r = rle([round(p * 15 / 255) for p in im.tobytes()])
            off4 = (len(blob)) // 4
            if len(r) > 1023 or off4 > 0x3ffff:
                sys.exit('%s: glyph %s too big (len %d, off %d)' % (name, c, len(r), off4 * 4))
            idx += struct.pack('<IHBB', off4, len(r), bb[1], h)
            blob += pad4(bytes(r)); sizes.append(len(r))
        per_font.append((fid, px, pad4(bytes(idx)), bytes(blob)))
        hot_n = min(a.hot, len(chars))
        report.append((name, px, len(chars), len(blob), hot_n, sum(sizes[:hot_n]), sum(sizes)))

    # assemble
    nfonts = len(FONTS)
    strtab_off = 40
    pool_off = strtab_off + len(tab)
    cp_off = pool_off + len(pool)
    cp_blob = struct.pack('<%dH' % len(cps), *cps)
    font_off = cp_off + len(cp_blob)
    pos = font_off + nfonts * 20
    recs = bytearray(); body = bytearray()
    for (fid, px, idx, blob) in per_font:
        recs += struct.pack('<BBHIIIHH', fid, px, len(cps), pos + len(body), pos + len(body) + len(idx),
                            len(blob), min(a.hot, len(cps)), 0)
        body += idx + blob
    data = bytes(tab) + pool + cp_blob + bytes(recs) + bytes(body)
    total = 40 + len(data)
    hdr = b'NZH1' + struct.pack('<HBBHHIIIIIII', 1, nfonts, 0, len(cps), len(ents),
                                strtab_off, pool_off, len(pool), cp_off, font_off, total, 0)
    hdr = hdr[:36] + struct.pack('<I', zlib.crc32(hdr + data) & 0xffffffff)
    assert len(hdr) == 40
    os.makedirs(os.path.dirname(a.out) or '.', exist_ok=True)
    open(a.out, 'wb').write(hdr + data)

    lines = ['NOVAZH.BIN: %d strings, %d characters (%d occurrences), %d fonts, %d bytes'
             % (len(ents), len(cps), occ, nfonts, total),
             '  strings: table %d B + pool %d B' % (len(tab), len(pool)),
             '  font    px  glyphs     blob     hot %d chars   all' % a.hot]
    for (name, px, n, bl, hn, hb, tb) in report:
        lines.append('  %-7s %2d  %5d  %7d B   %5d = %6d B  %6d B' % (name, px, n, bl, hn, hb, tb))
    txt = '\n'.join(lines)
    print(txt)
    if a.report:
        os.makedirs(os.path.dirname(a.report) or '.', exist_ok=True)
        open(a.report, 'w', encoding='utf-8').write(txt + '\n')


if __name__ == '__main__':
    main()
