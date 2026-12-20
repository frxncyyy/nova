/* playback.c — high quality playback (GX80 firmware v1.2 addresses; mkv13 rewrites them for v1.3).
 * Playback shows the 1620x1080 MPF preview at 1x. The JPEG marker scanner 0xeb95c2 is the only path to it, so its
 * marker read at 0xeb95f0 goes through pb_read(), which reports the camera's own MPF segment as APP15: the main image
 * is shown instead. Not while recording. RAM only, files untouched; undone by pb_hq_set(0) or a power cycle. */
#include "plat.h"

/* ================================================================== 1. firmware sites (v1.2) */
#define SITE   0x00eb95f0u      /* postboot2, in the marker scanner 0xeb95c2: bl 0xec56cc (read the marker byte) */
#define READ   0x00ec56cdu      /* read(stream {data, length, position}, n, out, got) */
static const u8 ORIG[4] = {0x0c, 0xf0, 0x6c, 0xf8};

/* ================================================================== 2. MPF preview check */
static u32 le32(const u8 *p) { return p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }
/* p = FF E2 of a segment with n bytes available: 1 = the camera's main + preview MPF index */
static int pb_preview(const u8 *p, u32 n)
{
    static const u8 HEAD[] __attribute__((aligned(4))) = {
        0xff,0xe2, 0,96, 'M','P','F',0, 'I','I',42,0, 8,0,0,0, 3,0,
        0,0xb0,7,0, 4,0,0,0, '0','1','0','0',                    /* MPFVersion 0100 */
        1,0xb0,4,0, 1,0,0,0, 2,0,0,0,                            /* NumberOfImages 2 */
        2,0xb0,7,0, 32,0,0,0, 50,0,0,0, 0,0,0,0,                 /* MPEntry, 2 x 16 bytes at +50 */
        0,0,3,0x80                                                /* entry 1: primary, baseline JPEG */
    };
    u32 i = 0;
    if (n < 98) return 0;
    if (!((u32)p & 3))                                            /* aligned: a word at a time */
        for (; i + 4 <= sizeof HEAD; i += 4) { u32 a, b; __builtin_memcpy(&a, p + i, 4); __builtin_memcpy(&b, HEAD + i, 4); if (a != b) return 0; }
    for (; i < sizeof HEAD; i++) if (p[i] != HEAD[i]) return 0;
    u32 main = le32(p + 62), size = le32(p + 78), off = le32(p + 82);
    return !le32(p + 66) && le32(p + 70) == 2 && le32(p + 74) == 0x40010002u && !le32(p + 86) &&  /* entry 2: preview */
           size && size < main && off >= 98 && off < main && off + size > off && p[96] == 0xff && p[97] == 0xd8;
}

/* ================================================================== 3. marker read hook */
static int pb_read(const u32 *st, u32 n, u8 *out, u32 *got)
{
    int r = ((int (*)(const u32 *, u32, u8 *, u32 *))READ)(st, n, out, got);
    if (r || n != 1 || *got != 1 || *out != 0xe2) return r;
    u32 pos = st[2], len = st[1];                                 /* position is just after FF E2 */
    if (pos < 2 || pos > len || len - pos < 96 || st[0] > ~0u - len) return r;
    if (pb_preview((const u8 *)st[0] + pos - 2, len - pos + 2) && !p_recording()) *out = 0xef;
    return r;
}

/* ================================================================== 4. on / off (bl patch at SITE) */
static int bl_ok(u32 from, u32 to) { i32 off = (i32)((to & ~1u) - (from + 4)); return off >= -0x1000000 && off < 0x1000000; }
static void bl_enc(u32 from, u32 to, u8 *o)
{
    i32 off = (i32)((to & ~1u) - (from + 4));
    u32 s = ((u32)off >> 24) & 1, i1 = ((u32)off >> 23) & 1, i2 = ((u32)off >> 22) & 1;
    u32 j1 = (~(i1 ^ s)) & 1, j2 = (~(i2 ^ s)) & 1;
    u32 hi = 0xf000 | (s << 10) | (((u32)off >> 12) & 0x3ff), lo = 0xd000 | (j1 << 13) | (j2 << 11) | (((u32)off >> 1) & 0x7ff);
    o[0] = (u8)hi; o[1] = (u8)(hi >> 8); o[2] = (u8)lo; o[3] = (u8)(lo >> 8);
}
static int is4(u32 a, const u8 *b) { return p_peek8(a) == b[0] && p_peek8(a + 1) == b[1] && p_peek8(a + 2) == b[2] && p_peek8(a + 3) == b[3]; }

/* 0 = done, -1 = firmware bytes differ (nothing written), -3 = hook out of branch range */
int pb_hq_set(int on)
{
    u8 b[4];
    if (!bl_ok(SITE, (u32)pb_read)) return -3;
    bl_enc(SITE, (u32)pb_read, b);
    if (!is4(SITE, ORIG) && !is4(SITE, b)) return -1;
    if (on && !is4(SITE, b)) p_code_patch(SITE, b, 4);
    if (!on && is4(SITE, b)) p_code_patch(SITE, ORIG, 4);
    return 0;
}
