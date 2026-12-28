/* opengate.c — NOVA open gate (GX80 firmware v1.2): 4:3 24p movie from the full-height sensor readout.
 * Findings: map/video-fix.md (§§23–30), map/sensor-readout-handoff.md. RAM-only; every site is checked against its
 * v1.2 bytes before anything is written; everything is restored by og_set(OG_OFF) or a power cycle.
 *
 * Chain (all proven on the camera, build 15/21):
 *  - qid 0x28 (Rec Quality 4K 24p) -> key 0x94 (0x32b508): the firmware's own 3328x2496 4:3 24.00p key, engine mode 41,
 *    encoder entry 21; not a 4K-Photo key (key 0x7c stayed 29.97-labelled and stopped after ~4 s). 23.976: key 0x94's
 *    key-table row (postboot2 0x1037c44/48) 41 -> 46 = entry 26.
 *  - "pro" range of 0x2d7340 cut (0x2d734a) so key 0x94 gets AAC like a normal movie key.
 *  - 0x36bc7a: movie aspect 0x100 for qid 0x28; 0xfa7fa: capture-window 16:9 request -> 4:3 index.
 *  - sensor: the 24p full-width set of expo.c (camera id 0x0d -> row 14 -> LVM 35, sensor drive id 0x40000024, timing
 *    row 21 at 24.000 / 23.976) with sensor mode 1 (full-height descriptor) = c24_full, and the sensor's own window in
 *    driver case 5 (0x1090f8): movw first row / last row / N-1 / N at 0x1091fa / 0x109200 / 0x10920a / 0x109216.
 *  - capture request 4128x3096 (0xf97a4 width movw, 0xf98dc 4:3 height movw): 307 Mpx/s at 24p; the full 4592x3448
 *    (380 Mpx/s) loses the bottom of many frames (pipeline throughput), 4128x3096 is clean (owner).
 * og24_allow: 6 = 24.00 (default), 7 = 23.976, 4 / 5 = internal fallback without the sensor/window part (3650x2740,
 * 24.00 / 23.976), 0 = refused. og_win_w / og_win_h, og_fh_start / og_fh_end / og_fh_n: tunable over USB (write through
 * the CPU, then switch the open gate off/on). og_uv ("Ultraviolet"): even start row = swapped Bayer phase. */
#include "plat.h"

enum { OG_OFF = 0, OG_43 = 1, OG_25 = 2 };
extern int c24_25p;
int c24_fw_raw(int on, int exact24); extern int c24_full;
int c24_state_get(void);

typedef struct { u32 addr; u8 n; u8 orig[4]; u8 val[4]; } og_w;
static int og_match(u32 a, const u8 *b, u32 n) { for (u32 i = 0; i < n; i++) if (p_peek8(a + i) != b[i]) return 0; return 1; }
static void og_put(u32 a, const u8 *b, u32 n) { if (!og_match(a, b, n)) p_code_patch(a, b, n); }

static const og_w GC[] = {
    { 0x0032b508, 2, {0x79,0x20}, {0x94,0x20} },   /* qid 0x28 -> key 0x94 */
    { 0x0036bc7a, 2, {0x4a,0x28}, {0x28,0x28} },   /* movie aspect 0x100 for qid 0x28 */
    { 0x000fa7fa, 2, {0x02,0x20}, {0x00,0x20} },   /* capture window: 16:9 request -> 4:3 index */
    { 0x002d734a, 2, {0x11,0x28}, {0x09,0x28} },   /* "pro" range 0x89..0x92: key 0x94 -> AAC */
    { 0x000f96cc, 4, {0x4f,0xf0,0x01,0x08}, {0x4f,0xf0,0x00,0x08} },  /* capture size: Creative Video takes the photo-mode route (else fixed 4128x2322, stretched) */
};
static const og_w G23[] = {                         /* 23.976: key 0x94 -> engine mode 46 (entry 26) */
    { 0x01037c44, 4, {41,0,0,0}, {46,0,0,0} },
    { 0x01037c48, 4, {41,0,0,0}, {46,0,0,0} },
};
/* 25p (test): built on the camera's own Rec Quality 4K 25p (qid 0x25), so file rate, audio and the mode request are
 * 25 natively.  qid 0x25 -> key 0x93 (3328x2496 4:3, engine mode 32 = 25p, entry 12; 0x95 was
 * 1:1, a 2880x2880 file); 4:3 aspect for that qid; rate class
 * 25 asks for camera id 0x0a -> 0x0d, and the 25p group's id-0x0d row (LVM 34, stock 4K Photo readout) -> LVM 35
 * (full-height sensor mode 1 at 25 fps, set by c24_fw_raw). */
static const og_w G25[] = {
    { 0x0032b4b0, 4, {0xd1,0xf8,0x70,0x01}, {0x93,0x20,0xa4,0xe7} },   /* case 0x25: movs r0,#0x93; b <return> */
    { 0x0036bc7a, 2, {0x4a,0x28}, {0x25,0x28} },                       /* cmp r0,#0x4a -> #0x25: movie aspect 4:3 */
    { 0x002809fc, 2, {0x0a,0x20}, {0x0d,0x20} },                       /* camera id 0x0a -> 0x0d */
    { 0x006b5b18, 4, {0x22,0,0,0}, {0x23,0,0,0} },                     /* 25p group, id 0x0d: LVM 34 -> 35 */
};
static u32 og_qid = 0x28u;                           /* the Rec Quality the applied open gate sits on */
u32 og_want_qid(void) { return og_qid; }
/* sensor window (case 5) and capture request: movw sites, register, original bytes */
static const u32 FH_ADDR[6] = { 0x001091fa, 0x00109200, 0x0010920a, 0x00109216, 0x000f97a4, 0x000f98dc };
static const u8 FH_RD[6] = { 0, 0, 1, 7, 7, 0 };
static const u8 FH_ORIG[6][4] = { {0x40,0xf2,0xa1,0x10}, {0x40,0xf6,0x55,0x40}, {0x40,0xf6,0xc5,0x21}, {0x40,0xf6,0xc6,0x27},
                                  {0x41,0xf2,0xf0,0x17}, {0x40,0xf6,0x78,0x50} };
#define NA(a) (sizeof (a) / sizeof (a)[0])

volatile u32 og24_allow = 6;
volatile u32 og_fh_start = 0x23, og_fh_end = 0xde3, og_fh_n = 0xdce, og_win_w = 4128, og_win_h = 3096;
int og_uv;
static int applied, kind;

static void enc_movw(u8 *o, u32 rd, u32 imm)
{
    u32 h1 = 0xf240u | (((imm >> 11) & 1u) << 10) | ((imm >> 12) & 0xfu), h2 = (((imm >> 8) & 7u) << 12) | (rd << 8) | (imm & 0xffu);
    o[0] = (u8)h1; o[1] = (u8)(h1 >> 8); o[2] = (u8)h2; o[3] = (u8)(h2 >> 8);
}
static int fh_ok(void)
{
    return (og_fh_start & 1u) && og_fh_end > og_fh_start && og_fh_n < 0xfff0u
        && og_win_w >= 2000u && og_win_w <= 4592u && og_win_h >= 1500u && og_win_h <= 3448u && !(og_win_w & 1u) && !(og_win_h & 1u);
}
static void fh_write(void)                          /* write the six movw from the current variables */
{
    u32 v[6] = { og_uv ? og_fh_start - 1u : og_fh_start, og_fh_end, og_fh_n - 1u, og_fh_n, og_win_w, og_win_h }; u8 b[4];
    if (kind == 8) {                                /* 96 rows off the top and bottom, 3968x2976 (295 Mpx/s at 25p) */
        v[0] += 96; v[1] -= 96; v[2] -= 192; v[3] -= 192; v[4] = 3968; v[5] = 2976; }
    for (u32 i = 0; i < 6; i++) {
        if (i >= 4 && og_win_w == 4592u && og_win_h == 3448u) { og_put(FH_ADDR[i], FH_ORIG[i], 4); continue; }   /* stock full request */
        enc_movw(b, FH_RD[i], v[i]); og_put(FH_ADDR[i], b, 4);
    }
}
/* Creative Video standby preview (from upstream frxncyyy/nova PR 18 / issue 17, by Elaina0510): the camera's aspect
 * helper 0x2639b6 answers 16:9 in standby, so the 4:3 readout showed squeezed. b.w to our copy that answers 4:3 (0x123)
 * in standby only; during recording it must stay as stock (forcing it there froze live view on the upstream author's GX85). */
#define ASP_AT 0x002639b6u
static const u8 ASP_ORIG[4] = { 0x10, 0xb5, 0x1d, 0xf0 };
/* second half: the display-size helper stores 4128x2322 in standby; 0xf97d4 (movw r1,#0x1020) b.w og_disp_h_tramp */
#define DH_AT 0x000f97d4u
static const u8 DH_ORIG[4] = { 0x41, 0xf2, 0x20, 0x01 };
void og_disp_h_tramp(void);
static int og_standby(void)
{
    return applied && !p_recording() && !p_peek8(0x020709b8u + 0x120u) && p_peek8(0x02070870u + 0x12cu) == 0
        && p_peek8(0x01f56a58u + 2u) == 1                                              /* Creative Video only */
        && p_peek8(0x01f600c8u + 0x15cu) == 5 && (p_peek8(0x01f600c8u + 0x1dbu) & 0x7fu) == og_qid;
}
u32 og_disp_h(const u32 *state) { return (*state == 0 && og_standby()) ? 3096u : 0u; }   /* 0 = keep stock */
static u32 og_aspect_hook(u32 a)
{
    if (og_standby()) return 0x123u;
    return ((u32 (*)(u32))(0x0028124au | 1u))(a) ? 0x123u : 0x315u;                    /* the stock body */
}
static void bw_put(u32 at, u32 to)
{
    u32 imm = (to & ~1u) - (at + 4u);
    u32 s = (imm >> 24) & 1u, j1 = ((imm >> 23) & 1u) ^ s ^ 1u, j2 = ((imm >> 22) & 1u) ^ s ^ 1u;
    u32 h1 = 0xf000u | (s << 10) | ((imm >> 12) & 0x3ffu), h2 = 0x9000u | (j1 << 13) | (j2 << 11) | ((imm >> 1) & 0x7ffu);
    u8 b[4] = { (u8)h1, (u8)(h1 >> 8), (u8)h2, (u8)(h2 >> 8) };
    og_put(at, b, 4);
}
static void restore_all(void)
{
    og_put(ASP_AT, ASP_ORIG, 4);
    og_put(DH_AT, DH_ORIG, 4);
    for (u32 i = 0; i < NA(GC); i++) og_put(GC[i].addr, GC[i].orig, GC[i].n);
    for (u32 i = 0; i < NA(G23); i++) og_put(G23[i].addr, G23[i].orig, G23[i].n);
    for (u32 i = 0; i < NA(G25); i++) og_put(G25[i].addr, G25[i].orig, G25[i].n);
    for (u32 i = 0; i < 6; i++) og_put(FH_ADDR[i], FH_ORIG[i], 4);
    c24_fw_raw(0, 0);
    applied = 0; kind = 0;
}
/* 25p sits on 4K 25p, for which 0x2b19bc may answer 1 on its own: there only the drive-mode bit counts */
static int drive_4kphoto(void) { return (p_peek32(0x01f600c8 + 0x170) & (1u << 25)) || (og_qid == 0x28u && p_call(0x002b19bcu | 1, 0, 0, 0, 0) == 1); }

int og_state(void) { return applied ? (kind == 8 ? OG_25 : OG_43) : OG_OFF; }
int og_is24(void) { return applied; }
int og_is24c(void) { return applied && (kind == 4 || kind == 6); }      /* 24.00p files (need the playback fix) */
int og_is24c23(void) { return applied && (kind == 5 || kind == 7); }
int og_fh_active(void) { return applied && kind >= 6; }

/* mode: OG_OFF restores. Returns 0 ok, <0 refused (nothing written). */
int og_set(int mode)
{
    if (mode == OG_OFF) { if (!applied) return 0; if (p_recording()) return -2; restore_all(); return 0; }
    if (applied) return 0;
    if (p_recording()) return -2;
    og_qid = mode == OG_25 ? 0x25u : 0x28u;
    if (p_peek8(0x01f600c8 + 0x15c) != 5) return -3;                       /* Rec Format MP4 */
    if (drive_4kphoto()) return -4;                                          /* case 5 belongs to 4K Photo then */
    if ((p_peek16(0x01f5d0c8 + 0x34e) & 0xf00) != 0x100u) return -6;        /* still Aspect Ratio 4:3 */
    if ((p_peek8(0x01f600c8 + 0x1db) & 0x7f) != og_qid) return -7;           /* Rec Quality 4K 24p (25p: 4K 25p) */
    if (c24_state_get()) return -9;
    u32 k = og24_allow;
    if (k < 4 || k > 7) return -10;
    if (mode == OG_25) k = 8;
    if (k >= 6 && !fh_ok()) return -11;
    for (u32 i = 0; i < NA(GC); i++) if (!og_match(GC[i].addr, GC[i].orig, GC[i].n)) return -1;
    for (u32 i = 0; i < NA(G23); i++) if (!og_match(G23[i].addr, G23[i].orig, G23[i].n)) return -1;
    for (u32 i = 0; i < 6; i++) if (!og_match(FH_ADDR[i], FH_ORIG[i], 4)) return -1;
    if (!og_match(ASP_AT, ASP_ORIG, 4) || !og_match(DH_AT, DH_ORIG, 4)) return -1;
    if (mode == OG_25) for (u32 i = 0; i < NA(G25); i++) if (!og_match(G25[i].addr, G25[i].orig, G25[i].n)) return -1;
    c24_full = k >= 6; c24_25p = k == 8;
    int r = c24_fw_raw(1, k == 4 || k == 6);
    c24_full = 0; c24_25p = 0;
    if (r < 0) return r == -9 ? -9 : -1;
    if (k == 5 || k == 7) for (u32 i = 0; i < NA(G23); i++) og_put(G23[i].addr, G23[i].val, G23[i].n);
    for (u32 i = 0; i < NA(GC); i++) if (k != 8 || (GC[i].addr != 0x0032b508u && GC[i].addr != 0x0036bc7au)) og_put(GC[i].addr, GC[i].val, GC[i].n);
    if (k == 8) for (u32 i = 0; i < NA(G25); i++) og_put(G25[i].addr, G25[i].val, G25[i].n);
    kind = (int)k; if (k >= 6) fh_write();
    applied = 1;
    bw_put(ASP_AT, (u32)&og_aspect_hook);
    bw_put(DH_AT, (u32)&og_disp_h_tramp);
    return 0;
}
/* re-write the sensor/window instructions from the variables (Ultraviolet toggle, USB tuning); not while recording */
void og_uv_changed(void) { if (applied && kind >= 6 && !p_recording() && fh_ok()) fh_write(); }
/* slow loop: never leave case 5 patched in stock 4K Photo */
int og_fh_poll(void) { if (applied && !p_recording() && drive_4kphoto()) { restore_all(); return 1; } return 0; }
