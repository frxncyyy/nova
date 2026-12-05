/* cn.c -- the Chinese engine: strings in RAM, glyphs from the card, both cached.
 *
 * The camera has ~50 KiB of free RAM above NOVA's image (the same arena src/i18n.c uses; the exact figure comes out of
 * cn/build-cn.sh), and the Chinese glyph set is 900 KB, so glyphs cannot be resident. What is resident:
 *
 *   strtab   nstr x {u32 id, u16 offset}   sorted by FNV-1a of the English text, exactly like src/i18n.c
 *   pool     the UTF-8 translations                       (~19 KB)
 *   slot     256 probe entries {tag, gi, off, len, by, h}
 *   gblob    the RLE bytes the slots point at: a prefilled hot prefix, then scratch for the rest
 *
 * Measuring text never touches the card: every character in the set is one em wide, so the advance is px*16 and a
 * missing glyph only matters when it is actually drawn. Drawing a glyph that is not cached costs two small reads
 * (the 8-byte index entry, then the RLE), and never more than once per glyph for as long as the screen stays put.
 *
 * File format: cn/tools/mkzh.py. */
#include "cn.h"
#include "i18n.h"
#include "feat.h"
#include "natmenu.h"
#include "unhook.h"

#ifdef CN_HOST
int  cn_io_open(const char *path); int cn_io_read(void *dst, u32 n); int cn_io_seek(u32 off); void cn_io_close(void);
#else
#define cn_io_open  p_fopen
#define cn_io_read  p_fread
#define cn_io_seek  p_fseek
#define cn_io_close p_fclose
#endif

#define CN_PATH "a:\\NOVAZH.BIN"
#define CN_NSLOT 256                     /* probe table; a screen's working set is ~80 glyphs, load ~0.3 */
#define CN_PROBE 16                      /* linear probing: at ~40% load the average probe is 1.3 */
#define CN_HOTMAX 48                     /* glyphs prefilled per font at most (the hot prefix of the file) */

typedef struct { u8 id, px; u16 n; u32 idx, blob, blob_len; u16 hot; } cnf_t;
/* tg = tag << 16 | gi, tag = font id + 1 (0 = empty). The glyph index used to be 10 bits, which silently stopped
 * caching the moment the pack grew past 1024 characters: the top bit of gi spilled into the tag, probe() then saw a
 * different font and refetched the glyph on every frame. 16 bits costs 1 KiB of slot table and removes the cliff. */
typedef struct { u32 tg; u16 off, len; u8 by, h; } cslot;
#define SLOT_TAG(e) ((e)->tg >> 16)
#define SLOT_GI(e)  ((e)->tg & 0xffff)

static const u8 *strtab; static u16 nstr;
static const char *pool;
static const u16 *cpfreq; static u16 ncp;          /* code points, most used first; index = glyph index */
static cnf_t fnt[8]; static u8 nfnt;
static signed char fmap[8];                        /* font id -> record in fnt[]; -1 = no Chinese store for it */
static cslot *slot;
static u8 *gblob; static u32 gcap, gused, ghot;
static int loaded; static u32 gen = 1;
static glyph g_tmp;
volatile u32 cn_stats[8];
u32 cn_diag[6];                                    /* arena / hot / scratch cap / peak / live / lookups, for the host */

extern const font F_XS, F_SM, F_MD, F_MDB, F_LG, F_ROW, F_XL, F_S9L;
static const glyph *fkey(int i) { static const font *const F[8] = { &F_XS, &F_SM, &F_MD, &F_MDB, &F_LG, &F_ROW, &F_XL, &F_S9L }; return F[i]->g; }
/* font -> pack index; F_XL (50 px) has no Chinese store: it only draws film names, and falls back to F_LG like i18n.c */
static int font_id(const font *f)
{
    for (int i = 0; i < 8; i++) if (f->g == fkey(i)) return i == 6 ? 4 : i;
    return -1;
}

#ifdef CN_HOST
static u8 host_arena[51712] __attribute__((aligned(64)));   /* the SD-boot payload's free RAM (measured, cn/build-cn.sh) */
static u8 *arena_base(u32 *len) { *len = sizeof host_arena; return host_arena; }
#else
extern char _end[];
/* Up to the warm-restart journal, the same limit src/i18n.c uses. Taken from unhook.h rather than written out here:
 * it is a firmware address, and a second copy of it would have to be relocated by hand for a firmware-v1.3 build
 * (tools/port13/mkv13.py rewrites unhook.h; it cannot know that a literal in this file means the same thing). */
#define CN_ARENA_END ((u32)NJ_AT)
static u8 *arena_base(u32 *len) { u32 a = ((u32)_end + 63) & ~63u; *len = CN_ARENA_END > a ? CN_ARENA_END - a : 0; return (u8 *)a; }
#endif

static int rd16(const u8 *p) { return p[0] | p[1] << 8; }
static u32 rd32(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }
static u32 fnv(const char *s) { u32 h = 0x811c9dc5u; while (*s) h = (h ^ (u8)*s++) * 0x01000193u; return h; }

void cn_unload(void)
{
    strtab = 0; pool = 0; cpfreq = 0; nstr = ncp = 0; nfnt = 0;
    slot = 0; gblob = 0; gcap = gused = ghot = 0; loaded = 0; gen++;
}

/* ---- glyph cache ---- */
/* A full mix, not a masked product. (cp * K) & 511 depends only on cp & 511, so taking the low bits made the table
 * behave as if it had 512 entries shared by characters 512 code points apart: on the home screen that alone turned
 * 90 distinct glyphs into 18870 card reads and 18 ms per frame. Two multiply/shift rounds cost nothing next to that. */
static u32 slot_of(int id, unsigned cp)
{
    u32 h = cp * 2654435761u;
    h ^= h >> 16; h *= 2246822519u; h ^= h >> 13;
    return (h ^ ((u32)id * 0x9e3779b1u)) & (CN_NSLOT - 1);
}
/* A linear scan, on the miss path only: ~90 misses per screen against ~300 comparisons each is nothing next to one
 * card read, and it buys back the 2.4 KB a sorted copy of the table would take out of the glyph arena. */
static int find_gi(unsigned cp)
{
    for (int i = 0; i < ncp; i++) if (cpfreq[i] == cp) return i;
    return -1;
}
/* Direct mapping meant two glyphs that hashed to the same entry evicted each other on every single frame -- 90
 * distinct glyphs cost 18870 card reads. Linear probing removes the eviction: a glyph only ever leaves the table when
 * the table is full, and then the home slot gives way (which may orphan a probe chain; that self-heals with one read
 * and only happens under load). */
static cslot *probe(int id, unsigned cp, int *hit)
{
    u32 h = slot_of(id, cp), i = h;
    for (int n = 0; n < CN_PROBE; n++, i = (i + 1) & (CN_NSLOT - 1)) {
        cslot *e = &slot[i];
        if (!SLOT_TAG(e)) { *hit = 0; return e; }
        if (SLOT_TAG(e) == (u16)(id + 1) && cpfreq[SLOT_GI(e)] == cp) { *hit = 1; return e; }
    }
    *hit = 0; return &slot[h];
}
static void scratch_reset(void)
{
    for (int i = 0; i < CN_NSLOT; i++) if (SLOT_TAG(&slot[i]) && slot[i].off >= ghot) slot[i].tg = 0;
    gused = ghot; cn_stats[6]++;
}
/* Glyphs come and go in a screen's working set, and a replacement is rarely the same size as what it replaces, so the
 * arena collects holes. Measured on the home screen: 78 live glyphs worth 11 KB sat in a full 36 KB arena, and the
 * resulting reset threw away a working set that would have fitted three times over. Packing them down is enough, and
 * the live set is small enough that the quadratic scan (78 x 1024) costs less than a single card read. */
static void mv(u8 *d, const u8 *s, u32 n) { if (d < s) { for (u32 i = 0; i < n; i++) d[i] = s[i]; } else { for (u32 i = n; i--;) d[i] = s[i]; } }
static void compact(void)
{
    u32 w = ghot, last = 0, live = 0; int have = 0;
    for (;;) {
        int best = -1; u32 bo = 0xffffffffu;
        for (int i = 0; i < CN_NSLOT; i++) { const cslot *e = &slot[i];
            if (!SLOT_TAG(e) || e->off < ghot) continue;
            if ((have && e->off <= last) || e->off >= bo) continue;
            bo = e->off; best = i; }
        if (best < 0) break;
        cslot *e = &slot[best]; u32 len = e->len;
        if (e->off != w) mv(gblob + w, gblob + e->off, len);
        e->off = (u16)w; w += (len + 3) & ~3u; last = bo; have = 1; live++;
    }
    gused = w; cn_diag[4] = live | ((w - ghot) << 10);
}
static int fetch(int id, int gi, cslot *e)
{
    const cnf_t *F = &fnt[fmap[id]]; u8 ib[8]; int ok = 0;
    /* the platform has one sequential stream at a time (src/plat.h), and it is not ours to keep: open per glyph */
    if (cn_io_open(CN_PATH)) return 0;
    if (!cn_io_seek(F->idx + (u32)gi * 8) && cn_io_read(ib, 8) == 8) {
        u32 o4 = rd32(ib); u16 ln = rd16(ib + 4);
        if (ln && ln <= 1023 && o4 * 4 + ln <= F->blob_len) {
            u32 need = (ln + 3) & ~3u, dst = 0;
            /* overwrite the entry being evicted when it is big enough: a replacement then costs no space at all */
            if (SLOT_TAG(e) && e->off >= ghot && (((u32)e->len + 3) & ~3u) >= need) dst = e->off;
            else {
                if (gused + need > gcap) compact();
                if (gused + need > gcap) scratch_reset();       /* genuinely more than the arena holds */
                if (gused + need <= gcap) { dst = gused; gused += need; }
            }
            if (dst && !cn_io_seek(F->blob + o4 * 4) && cn_io_read(gblob + dst, ln) == (int)ln) {
                e->tg = (u32)(id + 1) << 16 | (u32)gi; e->off = (u16)dst; e->len = ln; e->by = ib[6]; e->h = ib[7];
                cn_stats[4]++; cn_stats[7]++; ok = 1;
            }
        }
    }
    cn_io_close();
    return ok;
}
const glyph *cn_glyph(const font *f, unsigned cp, const u8 **blob)
{
    if (!loaded || cp < 0x2e80) return 0;
    int id = font_id(f); if (id < 0 || fmap[id] < 0) return 0;
    int hit = 0; cslot *e = probe(id, cp, &hit);
    cn_diag[5]++;
    if (!hit) {
        int gi = find_gi(cp); if (gi < 0) return 0;
        cn_stats[3]++;
        if (!fetch(id, gi, e)) return 0;
    } else cn_stats[2]++;
    const cnf_t *F = &fnt[fmap[id]];
    g_tmp.off = 0; g_tmp.bx = 0; g_tmp.by = (signed char)e->by; g_tmp.w = F->px; g_tmp.h = e->h;
    g_tmp.adv16 = (unsigned short)(F->px * 16);
    *blob = gblob + e->off;
    return &g_tmp;
}

/* ---- strings ---- */
/* No pointer-keyed memo here on purpose. Callers do pass reusable buffers (menu.c builds a tile's subtitle into one
 * char[128] and calls tr() on it once per tile), so a cache that keys on the address alone hands back the previous
 * tile's answer -- or, worse, the buffer itself, which by then holds the new English text. Ten comparisons over 765
 * entries are cheaper than being wrong. */
const char *cn_tr(const char *en)
{
    if (!loaded || !en || !*en) return en;
    u32 h = fnv(en), lo = 0, hi = nstr;
    while (lo < hi) { u32 m = (lo + hi) >> 1; u32 id = rd32(strtab + 6 * m);
        if (id == h) return pool + rd16(strtab + 6 * m + 4); if (id < h) lo = m + 1; else hi = m; }
    return en;
}

/* ---- loading ---- */
static const u16 CN_HOT[8] = { 40, 24, 24, 32, 8, 40, 0, 24 };   /* F_XS F_SM F_MD F_MDB F_LG F_ROW F_XL F_S9L */
/* The hot prefix is a compromise: it turns "the first frame draws ~180 glyphs" into one contiguous read per font
 * instead of ~180 opens, but every byte it keeps is a byte the working set cannot. An eighth of the space is enough
 * for the most common characters of a face and leaves the rest for whatever the current screen actually draws -- which
 * is what decides whether the cache stops fetching after the first frame. */
static void prefill(void)
{
    u8 ib[CN_HOTMAX * 8];
    u32 per = gcap / 8 / (nfnt ? nfnt : 1);
    for (int k = 0; k < nfnt; k++) {
        cnf_t *F = &fnt[k];
        int hot = CN_HOT[F->id]; if (hot > F->hot) hot = F->hot; if (hot > CN_HOTMAX) hot = CN_HOTMAX;
        if (hot <= 0) continue;
        u32 nb = (u32)hot * 8;
        if (cn_io_seek(F->idx) || cn_io_read(ib, nb) != (int)nb) continue;
        while (hot > 0) {                                  /* the largest prefix that fits this font's share */
            u32 bytes = (rd32(ib + (hot - 1) * 8) * 4 + rd16(ib + (hot - 1) * 8 + 4) + 3) & ~3u;
            if (bytes <= per && gused + bytes <= gcap) break;
            hot--;
        }
        if (hot <= 0) continue;
        u32 bytes = (rd32(ib + (hot - 1) * 8) * 4 + rd16(ib + (hot - 1) * 8 + 4) + 3) & ~3u;
        if (cn_io_seek(F->blob) || cn_io_read(gblob + gused, bytes) != (int)bytes) continue;
        for (int i = 0; i < hot; i++) {
            u32 o4 = rd32(ib + i * 8); u16 ln = rd16(ib + i * 8 + 4);
            if (!ln || o4 * 4 + ln > F->blob_len) continue;
            int hit; cslot *e = probe(F->id, cpfreq[i], &hit);
            e->tg = (u16)((F->id + 1) << 10 | i); e->off = (u16)(gused + o4 * 4);
            e->len = ln; e->by = ib[i * 8 + 6]; e->h = ib[i * 8 + 7];
        }
        gused += bytes; ghot = gused; cn_stats[5] += bytes; cn_diag[1] = ghot;
    }
}
/* ---- one-shot diagnostic: what characters does the firmware's own text actually use? ----
 * The S9 menu draws every row it does not translate with nm_title(), i.e. with the camera's own Chinese, and that
 * text is not in any image we can read offline: the UI app builds a UTF-16 block in RAM at 0x051dcd00 from a
 * compressed resource. Without the character set of that block, deciding what to put in the glyph pack is guesswork
 * (that is how "智能HDR" came out as "?能HDR", and how the pack ended up missing 250 characters the menus do use).
 *
 * Put an empty a:\CNDUMP on the card and the next boot writes a:\CNBITS.BIN: 8192 bytes, one bit per BMP code point,
 * every UTF-16 unit in the block. Nothing happens without that marker, so a normal card never gets written to.
 * < 300 distinct characters means the block was not up yet and nothing is written, so it simply retries. */
#ifndef CN_HOST
#define CN_TEXT_LO 0x051dcd00u
#define CN_TEXT_HI 0x05204d00u
static void cn_dump_text(void)
{
    if (cn_io_open("a:\\CNDUMP") != 0) return;          /* no marker: not a maintenance boot */
    cn_io_close();
    u32 alen = 0; u8 *bm = arena_base(&alen);
    if (!bm || alen < 8192) return;
    for (u32 i = 0; i < 8192; i++) bm[i] = 0;
    for (u32 a = CN_TEXT_LO; a < CN_TEXT_HI; a += 2) { u16 c = p_peek16(a); bm[c >> 3] |= (u8)(1u << (c & 7)); }
    int n = 0;
    for (u32 i = 0; i < 8192; i++) for (int b = 0; b < 8; b++) n += (bm[i] >> b) & 1;
    if (n > 300) p_file_write("a:\\CNBITS.BIN", bm, 8192);
}
#endif

int cn_load(void)
{
    cn_unload();
#ifndef CN_HOST
    cn_dump_text();
#endif
    u32 alen = 0; u8 *A = arena_base(&alen);
    if (!A || alen < 16384) { cn_stats[1]++; return -1; }
    if (cn_io_open(CN_PATH)) { cn_stats[1]++; return -2; }
    u8 h[40]; int r = -3;
    if (cn_io_read(h, 40) == 40 && h[0] == 'N' && h[1] == 'Z' && h[2] == 'H' && h[3] == '1' && rd16(h + 4) == 1) {
        u8 nf = h[6]; u16 nc = rd16(h + 8), ns = rd16(h + 10);
        u32 so = rd32(h + 12), po = rd32(h + 16), pl = rd32(h + 20), co = rd32(h + 24), fo = rd32(h + 28);
        u32 need = (u32)ns * 6 + pl + (u32)nc * 2 + (u32)nf * 20 + CN_NSLOT * sizeof(cslot) + 1024;
        if (nf && nf <= 8 && nc && ns && need < alen) {
            u32 off = 0;
            u8 *st = A + off; off += ((u32)ns * 6 + 3) & ~3u;
            char *plp = (char *)(A + off); off += (pl + 3) & ~3u;
            u16 *cps = (u16 *)(A + off); off += ((u32)nc * 2 + 3) & ~3u;
            cslot *sl = (cslot *)(A + off); off += CN_NSLOT * sizeof(cslot); off = (off + 63) & ~63u;
            if (cn_io_seek(so) == 0 && cn_io_read(st, (u32)ns * 6) == (int)((u32)ns * 6) &&
                cn_io_seek(po) == 0 && cn_io_read(plp, pl) == (int)pl &&
                cn_io_seek(co) == 0 && cn_io_read(cps, (u32)nc * 2) == (int)((u32)nc * 2) &&
                cn_io_seek(fo) == 0 && cn_io_read(fnt, (u32)nf * 20) == (int)((u32)nf * 20)) {
                /* the pack's records are ordered by font id but not dense (F_XL is not in it), so index by id */
                for (int i = 0; i < 8; i++) fmap[i] = -1;
                for (int i = 0; i < nf; i++) if (fnt[i].id < 8) fmap[fnt[i].id] = (signed char)i;
                strtab = st; pool = plp; cpfreq = cps; nstr = ns; ncp = nc; nfnt = nf;
                slot = sl; for (int i = 0; i < CN_NSLOT; i++) sl[i].tg = 0;
                gblob = A + off; gcap = alen - off; gused = ghot = 0;
                cn_diag[0] = alen; cn_diag[2] = gcap;
                if (gcap > 0xffff) gcap = 0xffff;          /* slot offsets are u16 */
                prefill();
                loaded = 1; gen++; cn_stats[0]++; r = 0;
            }
        }
    }
    cn_io_close();
    if (r) { cn_unload(); cn_stats[1]++; }
    return r;
}

/* ---- language selection ---- */
int cn_active(void) { return loaded; }
u32 cn_generation(void) { return gen; }
int cn_wanted(void)
{
    int l = cfg.lang;
    if (l == CN_LANG) return CN_LANG;
    if (l > 0) return l;                               /* a normal NOVA language (or out of range: the real code decides) */
    int cam = nm_language();
    return (cam == 6 || cam == 7) ? CN_LANG : 0;        /* the camera's two Chinese variants; 0 = let the real one decide */
}
int cn_nlangs(void) { return CN_LANG + 1; }
const char *cn_lang_name(int i) { return i == CN_LANG ? "\xe4\xb8\xad\xe6\x96\x87" : 0; }   /* 中文 */
