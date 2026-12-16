/* NOVA's films on the LX100 II: curve, colour family, 3D LUT and white balance, taken from feat.c (NOVA, MIT +
 * Commons Clause), with Live LUT (project file, .GX3, .cube), tone tuner, colour mixer, grain and texture.
 * NOVA's task only; every write into the camera is in lx100ii_hw.c (lx_look_set, lx_plan_set). */
#include "lx100ii.h"
#include "feat.h"
#include "lut3d.h"
#include "lutc.h"
#include "cube.h"
#include "lutgroups.h"
#include "menu.h"
#include "vlogluts.h"

static const char *status = "";
const char *feat_status(void) { return status; }
static int failed;
int lx_film_failed(void) { return failed; }                     /* the last load failed: reason in feat_status() */

/* ---------- tone curves (feat.c) ---------- */
static const u8 LAYOUT[28] = {6,6,7,7,7,7,7,7,7,7,7,7,7,7,8,8,8,8,8,8,9,9,9,9,10,11,12,12};
typedef struct { int x[29], y[29]; } knots;
static void rec_decode(const u8 *r, knots *k)
{
    k->x[0] = 0; k->y[0] = 0;
    for (int i = 0; i < 28; i++) { int n = (r[i / 2] >> (4 * (i & 1))) & 15; k->x[i + 1] = k->x[i] + (1 << n); k->y[i + 1] = k->y[i] + 32 * r[14 + i]; }
}
static int knots_at(const knots *k, int x)
{
    if (x <= 0) return 0;
    for (int i = 0; i < 28; i++) if (x <= k->x[i + 1]) return k->y[i] + (k->y[i + 1] - k->y[i]) * (x - k->x[i]) / (k->x[i + 1] - k->x[i]);
    return k->y[28];
}
static int g_tune; static int tune(int y);
static void rec_blend(const u8 *a, const u8 *b, int pct, u8 *out)      /* out = a*(100-pct) + b*pct, in the standard layout */
{
    if (!g_tune && (pct >= 100 || pct <= 0)) { const u8 *src = pct >= 100 ? b : a; for (int i = 0; i < 42; i++) out[i] = src[i]; return; }   /* pass the record through byte-exact:
                                                     re-encoding evaluated the last segment at x = 16384 although the layout ends at 16512 (one step lost at white) */
    knots ka, kb; rec_decode(a, &ka); rec_decode(b, &kb);
    for (int i = 0; i < 14; i++) out[i] = (u8)(LAYOUT[2 * i] | (LAYOUT[2 * i + 1] << 4));
    int x = 0, acc = 0;
    for (int i = 0; i < 28; i++) {
        x += 1 << LAYOUT[i]; int xe = x > 16384 ? 16384 : x;
        int y = (knots_at(&ka, xe) * (100 - pct) + knots_at(&kb, xe) * pct) / 100;
        if (g_tune) y = tune(y);
        int t = (y + 16) / 32, d = t - acc; if (d < 0) d = 0; if (d > 255) d = 255;
        out[14 + i] = (u8)d; acc += d;
    }
}
int mixer_active(void) { const int *p = &cfg.cm_s0; for (int i = 0; i < 16; i++) if (p[i]) return 1; return 0; }
int tone_active(void) { return cfg.t_contrast || cfg.t_shadows || cfg.t_highlights || cfg.t_black || cfg.t_white || cfg.t_mid; }
/* output-referred grade in Q14 (16384 = white); every term keeps black and white anchored except the two level controls */
static int tune(int y)
{
    /* Q14 throughout; every product below stays inside 32 bits (no 64-bit division: there is no runtime library) */
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int n = 16384 - y;
    if (cfg.t_mid) y += ((y * n) >> 14) * cfg.t_mid * 6 / 250;                                   /* brightness: bends the middle */
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_contrast) { int s = ((((y - 7373) * y) >> 14) * n) >> 14; y += s * cfg.t_contrast * 2 / 50; }   /* pivot 0.45 */
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_shadows) { int s = ((((((y * n) >> 14) * n) >> 14) * n) >> 14); y += s * cfg.t_shadows * 3 / 50; }
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_highlights) { int s = ((((((y * y) >> 14) * y) >> 14) * n) >> 14); y += s * cfg.t_highlights * 3 / 50; }
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int lo = cfg.t_black * 164, hi = 16384 - cfg.t_white * 164;                                 /* each step = 1 % */
    return lo + (((hi - lo) * y) >> 14);
}
static void fam_mixer(u8 *fam)                        /* feat.c, on our copy of the family instead of the camera's memory */
{
    static const signed char BAND[16] = {5, 6, 7, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 5};   /* sector -> band */
    const int *ms = &cfg.cm_s0, *mh = &cfg.cm_h0;
    for (int i = 0; i < 16; i++) { int b = BAND[i];
        for (int k = 0; k < 2; k++) for (int t = 0; t < 2; t++) {
            u8 *s = fam + (t ? 0x60 : 0x40) + 2 * i + k, *h = fam + (t ? 0xa0 : 0x80) + 2 * i + k;
            int v = *s * (100 + ms[b]) / 100; if (v > 255) v = 255; if (v < 0) v = 0; *s = (u8)v;
            v = (signed char)*h + mh[b]; if (v > 127) v = 127; if (v < -128) v = -128; *h = (u8)v;
        } }
}
const look *look_get(int i) { return &looks[i - 1]; }
int look_count(void) { return n_looks; }

/* ---------- NOVALUTS.BIN (feat.c) ---------- */
#define LUT_REC 2212
static const char LUT_PATH[] = "a:\\NOVALUTS.BIN";
int n_luts; char lut_name[MAXLUT][20]; unsigned char lut_group[MAXLUT];
static int n_pack_luts; static u8 user_lut_no[16];         /* LUTs after the pack: the built-in V-Log tables, then a:\\LUTnn.GX3 (tools/cube2gx3.py) */
static int first_gx3;                                       /* index of the first .GX3 file (= n_pack_luts + N_VLOG_LUTS) */
#define MAXCUBE 32
static char cube_names[MAXCUBE][CUBE_NAME_LEN]; static int n_cubes, first_cube;   /* standard .cube files in a:\\LUTS (8.3 names) */
static void luts_scan_card(void); static void cube_cache_reset(void);
static int luts_scan(void)                        /* names and groups of every LUT in the pack; 0 = no file and list already made */
{
    u32 wl; u8 *rec = p_scratch(&wl), hd[8]; int file = p_fopen(LUT_PATH) == 0;
    if (!file && n_luts) return 0;
    n_luts = 0;
    if (file) {                                                        /* b21: card LUTs are listed also without the pack */
        if (p_fread(hd, 8) == 8 && hd[0] == 'N' && hd[1] == 'L' && hd[2] == 'U' && hd[3] == 'T' && (hd[6] | hd[7] << 8) == LUT_REC) {
            int n = hd[4] | hd[5] << 8; if (n > MAXLUT - N_VLOG_LUTS) n = MAXLUT - N_VLOG_LUTS;
            for (int i = 0; i < n; i++) { if (p_fread(rec, LUT_REC) != LUT_REC) break; for (int k = 0; k < 19; k++) lut_name[i][k] = (char)rec[k]; lut_name[i][19] = 0; lut_group[i] = rec[20] < LUT_GROUP_CARD ? rec[20] : 0; n_luts++; }
        }
        p_fclose(); if (!nova_fs_ok()) n_luts = 0; }                         /* interrupted: a list to be made again, not a short one */
    n_pack_luts = n_luts;
    for (int i = 0; i < N_VLOG_LUTS; i++) { const char *q = vlog_lut_name[i]; int k = 0; for (; q[k] && k < 19; k++) lut_name[n_luts][k] = q[k]; lut_name[n_luts][k] = 0; lut_group[n_luts] = 0; n_luts++; }
    luts_scan_card(); return 1;
}
/* b21 (D.24): only the card part (.GX3 files and \LUTS\*.cube) again: cheap (16 opens + one directory listing); run at
 * start, when the card comes back and when NOVA's menu opens. Keeps the selected card LUT only if its name is unchanged. */
static void luts_scan_card(void)
{
    n_luts = n_pack_luts + N_VLOG_LUTS; if (n_luts > MAXLUT) n_luts = MAXLUT;
    cube_cache_reset();                                                  /* b24: converted again in the background */
    first_gx3 = n_luts;
    static char path[] = "a:\\LUT00.GX3"; static u8 hd2[16];
    for (int i = 1; i <= 16 && n_luts < MAXLUT; i++) {
        path[6] = (char)('0' + i / 10); path[7] = (char)('0' + i % 10);
        if (p_fopen(path)) continue;
        if (p_fread(hd2, 16) == 16 && hd2[0] == 'G' && hd2[1] == 'X' && hd2[2] == '3' && hd2[3] == 'L') {
            for (int k = 0; k < 10; k++) lut_name[n_luts][k] = (char)hd2[6 + k]; lut_name[n_luts][10] = 0; if (!lut_name[n_luts][0]) { lut_name[n_luts][0] = 'L'; lut_name[n_luts][1] = 'U'; lut_name[n_luts][2] = 'T'; lut_name[n_luts][3] = 0; }
            lut_group[n_luts] = LUT_GROUP_CARD; user_lut_no[n_luts - first_gx3] = (u8)i; n_luts++; }
        p_fclose();
    }
    u32 wl; void *cube_work = p_scratch(&wl);                           /* the renderer's band buffer: free between frames */
    first_cube = n_luts; n_cubes = cube_list(cube_names, MAXCUBE, cube_work, wl); if (n_cubes < 0) n_cubes = 0;
    for (int i = 0; i < n_cubes && n_luts < MAXLUT; i++) { cube_display_name(lut_name[n_luts], cube_names[i]); lut_group[n_luts] = LUT_GROUP_CARD; n_luts++; }
}
static int lut_vbase(void);
/* b24: card .cube tables converted ONCE (per card scan) to 9x9x9 by a background step in NOVA's task (file gate, one file
 * per step, only while the menu is closed or the cursor has rested 300 ms), so scrolling the Custom list never parses a
 * file. cube_rc[] = the last cube_convert result per file (USB: symbol cube_rc; 0 ok, <0 CUBE_E_*). */
#define CUBE_CACHE 12                             /* = the free LUT slots (MAXLUT 340, pack 326 + 2 built-in) */
static u8 cube_title_vlog[MAXCUBE];               /* 1 = TITLE mentions V-Log (set by the background converter) */
static int has_vlog(const char *t);
static u8 cube_cache[CUBE_CACHE][1641] FAR;            /* 2187 node values of 6 bits each, packed (memory: the PC-loaded build must stay below the journal) */
static void pk6(u8 *d, const u8 *t) { u32 acc = 0; int nb = 0, o = 0; for (int i = 0; i < 2187; i++) { acc |= (u32)(t[i] & 63) << nb; nb += 6; while (nb >= 8) { d[o++] = (u8)acc; acc >>= 8; nb -= 8; } } if (nb) d[o] = (u8)acc; }
static void up6(u8 *t, const u8 *d) { u32 acc = 0; int nb = 0, o = 0; for (int i = 0; i < 2187; i++) { while (nb < 6) { acc |= (u32)d[o++] << nb; nb += 8; } t[i] = (u8)(acc & 63); acc >>= 6; nb -= 6; } } static signed char cube_cache_ok[CUBE_CACHE];   /* 0 pending, 1 ok, -1 failed */
volatile int cube_rc[MAXCUBE]; static int cube_preview_only;
static void cube_cache_reset(void) { for (int i = 0; i < CUBE_CACHE; i++) cube_cache_ok[i] = 0; for (int i = 0; i < MAXCUBE; i++) cube_title_vlog[i] = 0; }
static void cube_cache_step(void)                 /* converts at most one pending file */
{
    for (int c = 0; c < n_cubes && c < CUBE_CACHE; c++) if (!cube_cache_ok[c]) {
        if (!nova_fs_ok()) return;
        char path[24], title[64]; u32 wl; void *w = p_scratch(&wl); cube_path(path, cube_names[c]); title[0] = 0;
        u8 *tab = (u8 *)w + (wl - 2560u); int rc = cube_convert(path, tab, 0, w, wl - 2560u, title);   /* table in the band buffer's tail (no BSS) */ cube_rc[c] = rc; if (rc == CUBE_OK) pk6(cube_cache[c], tab);
        if (rc != CUBE_OK && !nova_fs_ok()) return;                      /* recording started or card removed while reading: try again */
        cube_cache_ok[c] = rc == CUBE_OK ? 1 : -1; title[31] = 0;
        if (rc == CUBE_OK && has_vlog(title)) { int sel = cfg.lut == first_cube + c + 1 && !lut_vbase() ? cfg.lut : 0; cube_title_vlog[c] = 1;
            if (sel && lut_vbase()) { cfg.lut = 0; feat_lut_select(sel); } }  /* its base was not known yet: apply it now */
        return;
    }
}
static int six_bits(const u8 *t) { for (int i = 0; i < LUT9_BYTES; i++) if (t[i] > 63) return 0; return 1; }   /* anything else = damaged file */
/* any LUT as a 9x9x9 table: pack, built-in, .GX3 file or .cube file (also used by the menu's preview) */
int feat_lut_table(int idx, u8 *dst)
{
    u8 hd[8]; int ok = 0;
    if (idx < 0 || idx >= n_luts) return 0;
    if (idx >= first_cube && idx - first_cube < n_cubes) {              /* a .cube file: from the cache (b24), else parsed here */
        int c = idx - first_cube;
        if (c < CUBE_CACHE && cube_cache_ok[c] == 1) { up6(dst, cube_cache[c]); return 1; }
        if (cube_preview_only) return 0;                                 /* the menu preview never parses (lag on the camera) */
        char path[24]; u32 wl; void *cube_work = p_scratch(&wl); cube_path(path, cube_names[c]);
        int rc = cube_convert(path, dst, 0, cube_work, wl, 0); if (c < MAXCUBE) cube_rc[c] = rc;
        return rc == CUBE_OK;
    }
    if (idx >= n_pack_luts && idx < first_gx3) { const u8 *t = vlog_lut[idx - n_pack_luts]; for (int i = 0; i < 2187; i++) dst[i] = t[i]; return 1; }
    if (idx >= first_gx3) {                                              /* a single .GX3 file */
        static char path[] = "a:\\LUT00.GX3"; int no = user_lut_no[idx - first_gx3]; path[6] = (char)('0' + no / 10); path[7] = (char)('0' + no % 10);
        if (p_fopen(path)) return 0;
        ok = p_fread(hd, 8) == 8 && p_fread(hd, 8) == 8 && p_fread(dst, 2187) == 2187; p_fclose();
        return ok && six_bits(dst);
    }
    if (p_fopen(LUT_PATH)) return 0;
    ok = !p_fseek(8u + (u32)idx * LUT_REC + 24u) && p_fread(dst, 2187) == 2187; p_fclose();   /* build 2: one seek, one read */
    return ok && six_bits(dst);
}

/* ---------- LUT films (feat.c) ---------- */
static u8 film_tab[LUT9_BYTES] FAR, comp_tab[LUT9_BYTES] FAR;
static int film_key = -1, film_ok;                    /* film_key = look * 8 + variant of film_tab */
static int name19(const char *a, const char *b) { for (int i = 0; i < 19; i++) { if (a[i] != b[i]) return 0; if (!a[i]) return 1; } return 1; }
int feat_film_lut_index(int lk, int var)              /* pack index of film lk (variant var, 0 = canonical); -1 none, -2 missing */
{
    if (lk <= 0 || lk > n_looks) return -1;
    const look *L = &looks[lk - 1]; if (L->lut < 0) return -1;
    int idx = L->lut, shift = 0;
    if (!(idx < n_pack_luts && L->lutname && name19(lut_name[idx], L->lutname))) {
        idx = -2; for (int i = 0; L->lutname && i < n_pack_luts; i++) if (name19(lut_name[i], L->lutname)) { idx = i; break; }
        if (idx < 0) return -2;
        shift = 1;                                     /* another pack: variants unreliable */
    }
    if (var > 0 && var <= L->nvar && !shift && L->var[var - 1] >= 0 && L->var[var - 1] < n_pack_luts) idx = L->var[var - 1];
    return idx;
}
int feat_film_is_lut(int lk) { return lk > 0 && lk <= n_looks && looks[lk - 1].lut >= 0; }
int feat_film_nvar(int lk) { return lk > 0 && lk <= n_looks ? looks[lk - 1].nvar : 0; }
const char *feat_film_var_name(int lk, int var) { int i = feat_film_lut_index(lk, var); return i >= 0 ? lut_name[i] : "-"; }
/* the film's table (variant var) at 100 %: for the detail screen's previews too; 1 = ok */
int feat_film_table(int lk, int var, u8 *dst) { lx_luts_names(); int i = feat_film_lut_index(lk, var); return i >= 0 && feat_lut_table(i, dst); }
static int film_load(int lk, int var)
{
    int key = lk * 8 + var; if (key == film_key) return film_ok;
    film_ok = feat_film_table(lk, var, film_tab); film_key = film_ok ? key : -1; return film_ok;   /* failed: read again next time */
}
static int lutfilm_active(void) { return feat_film_is_lut(cfg.look) && film_ok && film_key == cfg.look * 8 + cfg.film_var; }
int feat_film_curve_y(const u8 *tab, int s, int x)
{
    knots k; rec_decode(rec_standard, &k); int y = knots_at(&k, x);
    if (tone_active()) y = tune(y);
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int c16 = y * 255 / 1024;                          /* 8-bit code in Q4 */
    int a = c16 >> 4, f = c16 & 15, l0 = lut9_luma_q4(tab, a), l1 = lut9_luma_q4(tab, a < 255 ? a + 1 : 255);
    int out16 = (l0 * (16 - f) + l1 * f) >> 4;         /* Q4 code */
    out16 = c16 + (out16 - c16) * s / 100;
    return out16 * 1024 / 255;
}
int look_curve_y(int look, int x)
{
    knots k; u8 tmp[42];
    if (look < 0) { rec_decode(rec_standard, &k); return knots_at(&k, x); }
    if (look > 0 && look == cfg.look && lutfilm_active()) return feat_film_curve_y(film_tab, cfg.look_strength, x);
    g_tune = tone_active();
    rec_blend(rec_standard, look ? look_get(look)->rec : rec_standard, look ? cfg.look_strength : 0, tmp);
    g_tune = 0; rec_decode(tmp, &k);
    return knots_at(&k, x);
}

/* ---------- white balance (feat.c) ---------- */
int film_wb_on = 1, wb_shift_ab = 0, wb_shift_gm = 0;
static void film_wb_of(int lk, int *ab, int *gm)
{
    static const struct { u8 id; signed char ab, gm; } T[] = {
        { 2, +3,  0},   /* Portrait 160 NC */
        { 4, +4, -1},   /* Portrait 400 */
        { 8, +4,  0},   /* Portrait 800 */
        { 9, +3, -1},   /* Fine Neg 100 (Ektar) */
        {10, +7, +1},   /* Golden 200 (Kodak Gold 200) */
        {11, +6,  0},   /* Max 400 (Kodak UltraMax 400) */
        {12, +4,  0},   /* Consumer 200 (Elite Color 200) */
        {13, +3,  0},   /* Consumer 400 (Elite Color 400) */
        {18, +1, +2},   /* Super 100 (Fuji Superia 100) */
        {19, +1, +2},   /* Super 200 (Fuji Superia 200) */
        {20, +1, +2},   /* Super 400 (Fuji Superia 400) */
        {24, +4, -1},   /* Street 200 (Agfa Vista 200) */
        {34, +3,  0},   /* Doc Chrome (Classic Chrome) */
        {35, +5,  0},   /* Chrome 25 (Kodachrome 25) */
        {36, +4, +1},   /* Chrome 64 (Kodachrome 64) */
        {37, +2,  0},   /* Chrome 200 (Kodachrome 200) */
        {38, +5,  0},   /* E-Slide (Kodak E100GX warm) */
        {67, -7, +1},   /* Tungsten 800 (CineStill 800T) */
        {68, +3,  0},   /* Daylight 50 (CineStill 50D) */
    };
    *ab = 0; *gm = 0;
    for (int i = 0; i < (int)(sizeof T / sizeof T[0]); i++) if (T[i].id == lk) { *ab = T[i].ab; *gm = T[i].gm; return; }
}

/* ---- Real Time LUT model (Lumix S5 II / S9): a Live LUT = LUT + BASE + OPACITY ----
 * Base "Camera style" (pack and built-in LUTs are Rec.709 LUTs): the table goes on top of whatever Photo Style or film is
 * selected. Base "V-Log L" (default for card LUTs, a:\LUTS\*.CUB and LUTnn.GX3, as on Lumix cameras; per file in
 * NOVA.CFG): NOVA installs the V-Log L record on every style row (pstyle) and sends the composition T(node) =
 * userLUT(lift(node)) to the hardware, because the record outputs V-Log without its 12.5 % black lift while the user's
 * LUT expects real V-Log code: lift = Y' = 32 + 0.875 Y, Cb/Cr' = 128 + 0.875 (Cb/Cr - 128) (8-bit units). Opacity
 * (ui_lut_strength) blends the composed table towards "base only": the plain lift table for V-Log, identity otherwise.
 * Loading a film while a V-Log-base LUT is on replaces the base (the LUT goes off, as on Lumix when the Photo Style
 * changes); switching the LUT off puts the previous film back. */
#define MAXBASE 32
static char base_name[MAXBASE][CUBE_NAME_LEN]; static u8 base_val[MAXBASE]; static int n_base;
static int look_stash, stash_on;
int feat_lut_is_card(int idx) { return idx >= first_gx3 && idx < n_luts; }
static void card_name(int idx, char *d)          /* file name as stored in NOVA.CFG */
{
    if (idx >= first_cube && idx - first_cube < n_cubes) { const char *q = cube_names[idx - first_cube]; int k = 0; for (; q[k] && k < CUBE_NAME_LEN - 1; k++) d[k] = q[k]; d[k] = 0; return; }
    int no = user_lut_no[idx - first_gx3]; d[0] = 'L'; d[1] = 'U'; d[2] = 'T'; d[3] = (char)('0' + no / 10); d[4] = (char)('0' + no % 10); d[5] = '.'; d[6] = 'G'; d[7] = 'X'; d[8] = '3'; d[9] = 0;
}
static int name_eq(const char *a, const char *b) { while (*a && (*a | 32) == (*b | 32)) a++, b++; return !*a && !*b; }
/* b24 (D.24): on the camera a Rec.709 creative .cube (SUPERIA, TEALORNG) looked flat: card LUTs defaulted to base V-Log,
 * i.e. the cube was sampled at the V-Log-lifted points although the camera feeds it its normal (Photo Style) picture.
 * Default now: camera style, unless the file name contains VLOG / V-LOG / V709 / VLG, or its TITLE line mentions V-Log
 * (known after its first conversion). The per-LUT base switch is unchanged and still stored in NOVA.CFG. */
static int has_vlog(const char *t)
{
    for (int i = 0; t[i]; i++) {
        char a = (char)(t[i] | 0x20), b = (char)(t[i + 1] | 0x20);
        if (a == 'v' && (b == 'l' || ((t[i + 1] == '-' || t[i + 1] == ' ' || t[i + 1] == '_') && (t[i + 2] | 0x20) == 'l')) && t[i + 1]) {
            const char *q = t + i + (b == 'l' ? 1 : 2);
            if (((q[1] | 0x20) == 'o' && (q[2] | 0x20) == 'g') || (q[1] | 0x20) == 'g') return 1; }
        if (a == 'v' && t[i + 1] == '7' && t[i + 2] == '0' && t[i + 3] == '9') return 1;
    }
    return 0;
}
static int card_vlog_hint(int idx, const char *name)
{
    if (has_vlog(name)) return 1;
    if (idx >= first_cube && idx - first_cube < n_cubes && cube_title_vlog[idx - first_cube]) return 1;
    return 0;
}
int feat_lut_base(int idx)                       /* 1 = V-Log L, 0 = camera style */
{
    if (!feat_lut_is_card(idx)) return 0;
    char n[CUBE_NAME_LEN]; card_name(idx, n);
    for (int i = 0; i < n_base; i++) if (name_eq(base_name[i], n)) return base_val[i];
    return card_vlog_hint(idx, n);                /* b24: default = camera style unless the name / TITLE says V-Log */
}
static void base_store(const char *n, int v)
{
    int i = 0; while (i < n_base && !name_eq(base_name[i], n)) i++;
    if (i == n_base) { if (n_base >= MAXBASE) return; n_base++; }
    int k = 0; for (; n[k] && k < CUBE_NAME_LEN - 1; k++) base_name[i][k] = n[k]; base_name[i][k] = 0; base_val[i] = (u8)(v ? 1 : 0);
}
static int lut_vbase(void) { return cfg.lut > 0 && cfg.lut <= n_luts && feat_lut_base(cfg.lut - 1); }
/* bilinear-in-each-axis (trilinear) sample of a 9x9x9 table at 8-bit YCbCr (y, cb, cr) given in Q8 */
static int lat(int v8q, int *f)                  /* lattice cell of a Q8 8-bit value: nodes at 0,32,..,224,255 */
{
    if (v8q >= 224 << 8) { *f = ((v8q - (224 << 8)) * 256 / 31) >> 8; if (*f > 256) *f = 256; return 7; }
    if (v8q < 0) { *f = 0; return 0; }
    *f = (v8q & ((32 << 8) - 1)) >> 5; return v8q >> 13;
}
static void resample_lift(const u8 *src, u8 *dst)   /* dst(node) = src(lift(node)), integer trilinear */
{
    for (int iy = 0, i = 0; iy < 9; iy++) for (int ib = 0; ib < 9; ib++) for (int ir = 0; ir < 9; ir++, i += 3) {
        int y = iy * 32 > 255 ? 255 : iy * 32, cb = ib * 32 > 255 ? 255 : ib * 32, cr = ir * 32 > 255 ? 255 : ir * 32;
        int fy, fb, fr, ky = lat((32 << 8) + y * 224, &fy), kb = lat((128 << 8) + (cb - 128) * 224, &fb), kr = lat((128 << 8) + (cr - 128) * 224, &fr);
        for (int c = 0; c < 3; c++) { int acc = 0;
            for (int a = 0; a < 2; a++) for (int b = 0; b < 2; b++) for (int d = 0; d < 2; d++) {
                int w = (a ? fy : 256 - fy) * (b ? fb : 256 - fb) * (d ? fr : 256 - fr);                /* <= 2^24 */
                if (w) acc += w * src[(((ky + a) * 9 + kb + b) * 9 + kr + d) * 3 + c]; }                 /* <= 63 * 2^24 < 2^31 */
            dst[i + c] = (u8)((acc + (1 << 23)) >> 24); }
    }
}
/* the table that goes to the hardware for LUT idx before opacity: base applied (V-Log: composed with the lift) */
int feat_lut_hw_table(int idx, u8 *dst)
{
    int vb = feat_lut_base(idx);
    if (vb && idx >= first_cube && idx - first_cube < n_cubes && !cube_preview_only) {   /* .cube: sampled at the lifted points directly (not in the preview) */
        char path[24]; u32 wl; void *cube_work = p_scratch(&wl); cube_path(path, cube_names[idx - first_cube]);
        int rc = cube_convert(path, dst, CUBE_VLOG_LIFT, cube_work, wl, 0); cube_rc[idx - first_cube] = rc; return rc == CUBE_OK;
    }
    if (!vb) return feat_lut_table(idx, dst);
    u32 wl; u8 *raw = (u8 *)p_scratch(&wl);                              /* the band buffer: free between menu frames */
    if (!feat_lut_table(idx, raw)) return 0;
    resample_lift(raw, dst); return 1;
}
static u8 lut_tab[LUT9_BYTES] FAR; static int lut_loaded = -1, lut_loaded_base = -1;
static int lut_load(int idx)
{
    int vb = feat_lut_base(idx);
    if (idx == lut_loaded && vb == lut_loaded_base) return 1;
    int ok = feat_lut_hw_table(idx, lut_tab); lut_loaded = ok ? idx : -1; lut_loaded_base = vb; return ok;
}
/* Live LUT opacity (ui_lut_strength, 0..100, menu.h): blend the table towards "base only" before packing. With the flags
 * byte 0x07 the hardware outputs node values absolutely, so "camera style" is the absolute identity: node (iy, icb, icr)
 * = {8*iy, 8*icb, 8*icr} clipped to 63 (lut3d.h); "V-Log" is the plain lift table. Integer maths only. */
static u8 lut_mix[2187] FAR;
static void lut_blend(const u8 *src, u8 *dst, int s, int vbase)
{
    if (s < 0) s = 0; if (s > 100) s = 100;
    const u8 *lift = vlog_lut[VLOG_LIFT];
    for (int iy = 0, i = 0; iy < 9; iy++) for (int ib = 0; ib < 9; ib++) for (int ir = 0; ir < 9; ir++, i += 3) {
        int id[3] = { iy * 8 > 63 ? 63 : iy * 8, ib * 8 > 63 ? 63 : ib * 8, ir * 8 > 63 ? 63 : ir * 8 };
        for (int c = 0; c < 3; c++) { int t = vbase ? lift[i + c] : id[c], v = t + ((int)src[i + c] - t) * s / 100; dst[i + c] = (u8)(v < 0 ? 0 : v > 63 ? 63 : v); }
    }
}
/* the menu's preview: composed table at the current opacity (returns the base: the menu then feeds the chart through
 * the V-Log curve first) */
int feat_lut_preview(int idx, u8 *dst)
{
    cube_preview_only = 1; int ok = feat_lut_hw_table(idx, dst); cube_preview_only = 0;
    if (!ok) return -1;
    int vb = feat_lut_base(idx); lut_blend(dst, dst, ui_lut_strength, vb); return vb;   /* element-wise: in place is fine */
}
/* select a Live LUT (1-based, 0 = off) with the base rules above; also used for the base switch of a card LUT */
void feat_lut_select(int lut1)
{
    int was = lut_vbase();
    cfg.lut = lut1 < 0 || lut1 > n_luts ? 0 : lut1;
    int now = lut_vbase();
    if (now && !was) { look_stash = cfg.look; stash_on = 1; cfg.look = 0; }            /* the V-Log base replaces the film */
    if (!now && was && stash_on) { cfg.look = look_stash; stash_on = 0; }             /* LUT off: the previous film comes back */
    feat_apply_look();                                                                /* curve + colour, then the engine plan */
}
void feat_lut_set_base(int idx, int vlog)
{
    if (!feat_lut_is_card(idx)) return;
    int active = cfg.lut == idx + 1; char n[CUBE_NAME_LEN]; card_name(idx, n);
    if (active) feat_lut_select(0);
    base_store(n, vlog);
    if (active) feat_lut_select(idx + 1);
}
const u8 *feat_vlog_preview(void) { return vlog_preview; }
/* grain (feat.c): never at start-up, only after a film was loaded or Grain was changed in this session */
static int grain_session;
int feat_grain_level(void)
{
    if (cfg.grain > 0) return cfg.grain - 1;
    return cfg.look > 0 && cfg.look <= n_looks ? looks[cfg.look - 1].grain : 0;
}
static int grain_apply(void)
{
    int lv = feat_grain_level(), ok = !grain_session || lx_grain(lv, cfg.grain_type);
    if (!ok) { cfg.grain = 1; lx_grain(0, 0); } return ok;
}
void feat_grain_changed(void) { grain_session = 1; if (!grain_apply()) menu_toast("Grain: firmware bytes differ, left off", 1400); }
void feat_film_loading(void) { if (lut_vbase()) { cfg.lut = 0; stash_on = 0; } grain_session = 1; cfg.film_var = 0; }

/* ---------- application (feat.c : feat_apply_look, feat_apply_engine, companion_lut) ---------- */
static int pfx(const char *s, const char *w) { while (*w) if (*s++ != *w++) return 0; return 1; }
int feat_vlog_companion(int lk)
{
    if (lk <= 0 || lk > n_looks) return -1;
    const char *n = look_get(lk)->name;
    if (pfx(n, "V-Log L (709")) return VLOG_LIFT; if (pfx(n, "V-Log L") && !n[7]) return VLOG_VGO; return -1;
}
static int auto_look, auto_lut, lut_before;
static void companion_lut(void)
{
    int comp = feat_vlog_companion(cfg.look);
    if (comp >= 0) {
        if (auto_look != cfg.look) {                                     /* a V-Log film was just loaded */
            if (!auto_look) lut_before = cfg.lut == n_pack_luts + comp + 1 ? 0 : cfg.lut;                        /* the user's own choice (kept across V-Log films) */
            cfg.lut = n_pack_luts + comp + 1; auto_lut = cfg.lut; auto_look = cfg.look;
        }                                                                /* same film again (tuning): leave the LUT as it is */
    } else if (auto_look) { if (cfg.lut == auto_lut) cfg.lut = lut_before; auto_look = 0; auto_lut = 0; }
}
static int clamp15(int v) { return v < -15 ? -15 : v > 15 ? 15 : v; }
void feat_apply_engine(void)
{
    static u16 packed[LUT3D_PACKED_U16] FAR __attribute__((aligned(4)));
    int lut = cfg.lut > 0 && cfg.lut <= n_luts, film = lutfilm_active() && !lut_vbase(), fab = 0, fgm = 0;
    if (lut && !lut_load(cfg.lut - 1)) { feat_lut_select(0); failed = 1; status = "Could not read that LUT (file missing or not a 3D .cube)"; return; }   /* also gives back the previous curve and film */
    if (film_wb_on && film) {
        film_wb_of(cfg.look, &fab, &fgm);
        fab = (fab * cfg.look_strength + (fab >= 0 ? 50 : -50)) / 100;
        fgm = (fgm * cfg.look_strength + (fgm >= 0 ? 50 : -50)) / 100;
    }
    int ab = clamp15(fab + wb_shift_ab), gm = clamp15(fgm + wb_shift_gm);
    if (film) {                                        /* film at its strength, then the user's camera-style LUT at its opacity on top */
        lut9_strength(film_tab, comp_tab, cfg.look_strength);
        if (lut) { lut_blend(lut_tab, lut_mix, ui_lut_strength, 0); lut9_compose(comp_tab, lut_mix, comp_tab); }
        lut3d_pack(packed, comp_tab);
    } else if (lut) { lut_blend(lut_tab, lut_mix, ui_lut_strength, lut_vbase()); lut3d_pack(packed, lut_mix); }
    lx_plan_set(film || lut ? packed : 0, ab || gm, 100 + 2 * ab - gm, 100 + gm, 100 - 2 * ab - gm, cfg.texture);
}
void feat_apply_look(void)
{
    static u8 curve[LX_STYLES][42], fam[LX_FAMILIES][LX_FAMILY];
    int missing = 0; failed = 0;
    if (cfg.look > n_looks) cfg.look = 0;
    if ((cfg.look || cfg.lut) && !n_luts) luts_scan();
    int vb = lut_vbase(), want = cfg.look > 0 && !vb, tone = tone_active(), mix = mixer_active(), any = want || vb || tone || mix;
    if ((any || lx_look_active()) && !lx_look_ready()) {
        cfg.look = 0; if (vb) cfg.lut = 0;             /* without the curve, neither film nor V-Log base */
        companion_lut(); feat_apply_engine(); failed = 1; status = "Image-engine hook site not as expected: live features off"; return; }
    const look *L = want ? look_get(cfg.look) : 0; int lutfilm = L && L->lut >= 0, famed = L && (cfg.look_colour || lutfilm);
    if (any || lx_look_active()) {                     /* tone: look blended over each style's own curve, then the tuner */
        g_tune = tone;
        for (int s = 0; (want || vb || tone) && s < LX_STYLES; s++) { const u8 *rom = lx_rom_curve(s);
            rec_blend(rom, vb ? vlog_rec : want ? L->rec : rom, vb || lutfilm ? 100 : want ? cfg.look_strength : 0, curve[s]); }   /* a V-Log-base LUT brings its own curve */
        g_tune = 0;
        for (int f = 0; (famed || mix) && f < LX_FAMILIES; f++) {
            p_memcpy(fam[f], lx_rom_family(!famed ? f : L->family_src >= 0 ? L->family_src : L->has_fam ? 0 : f), LX_FAMILY);
            if (famed && L->family_src < 0 && L->has_fam) { p_memcpy(fam[f] + 0x10, L->fam, 16); p_memcpy(fam[f] + 0x40, L->fam + 16, 128); }
            if (mix) fam_mixer(fam[f]); }
        if (lutfilm) { if (cfg.film_var < 0 || cfg.film_var > L->nvar) cfg.film_var = 0; missing = !film_load(cfg.look, cfg.film_var); }
        lx_look_set(want || vb || tone ? curve[0] : 0, famed || mix ? fam[0] : 0); lx_look_refresh(); }
    companion_lut(); feat_apply_engine(); grain_apply();
    if (missing) failed = 1; else if (failed) return;  /* unreadable LUT: its reason stays in status */
    status = missing ? "Film LUT not found: copy the build-2 NOVALUTS.BIN to the card" : vb ? "V-Log L base for the Live LUT" : want ? "Film loaded" : tone ? "Tone tuner applied" : mix ? "Colour mixer" : "Camera style restored";
}

/* ---------- LUT list: start-up, card change, background conversion (feat.c: feat_tick) ---------- */
static void luts_relist(int pack)                      /* the selected LUT is found again by name, or switched off */
{
    char keep[20]; int sel = cfg.lut > 0 && cfg.lut <= n_luts, card = sel && feat_lut_is_card(cfg.lut - 1); if (sel) p_memcpy(keep, lut_name[cfg.lut - 1], 20);
    if (pack) { if (!luts_scan()) return; } else if (!n_luts) return; else luts_scan_card();
    lut_loaded = -1;
    if (sel) { int f = 0; for (int i = card ? first_gx3 : 0; i < n_luts && !f; i++) if (name19(lut_name[i], keep)) f = i + 1;
        if (f != cfg.lut) feat_lut_select(f); else if (card) feat_apply_engine(); }
}
void lx_luts_names(void) { if (!n_pack_luts) luts_relist(1); }  /* like NOVA: at start-up, 326 reads; otherwise when first needed */
void lx_luts_tick(void)                                 /* only while the menu is closed */
{
    static u32 seen; if (!n_luts || !nova_fs_ok()) return;
    if (lx_card_events != seen) { seen = lx_card_events; luts_relist(0); return; }
    cube_cache_step();
}
void lx_luts_reset(void) { auto_look = auto_lut = lut_before = 0; stash_on = 0; n_base = 0; }
/* NOVA.CFG: the LUT is stored by name, as the list depends on the card; then the base chosen for each file */
char *lx_luts_save(char *p)
{
    if (cfg.lut > 0 && cfg.lut <= n_luts) { p = s_cat(p, "lutname="); p = s_cat(p, lut_name[cfg.lut - 1]); *p++ = '\n'; *p = 0; }
    for (int i = 0; i < n_base; i++) { p = s_cat(p, "lutbase."); p = s_cat(p, base_name[i]); *p++ = '='; *p++ = (char)('0' + base_val[i]); *p++ = '\n'; *p = 0; }
    return p;
}
void lx_luts_base_line(const char *n, int len, int v) { char b[CUBE_NAME_LEN]; if (len < 1 || len >= CUBE_NAME_LEN) return; p_memcpy(b, n, len); b[len] = 0; base_store(b, v); }
void lx_luts_named(const char *name)                    /* after NOVA.CFG was read */
{
    if (!cfg.lut) return;
    lx_luts_names();
    if (name[0] && (cfg.lut > n_luts || !name19(lut_name[cfg.lut - 1], name))) { int f = 0; for (int i = 0; i < n_luts && !f; i++) if (name19(lut_name[i], name)) f = i + 1; cfg.lut = f; }
    if (cfg.lut > n_luts) cfg.lut = 0;
}
