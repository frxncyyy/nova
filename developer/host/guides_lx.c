/* Checks the guides and the viewfinder rendering on the PC. guides_lx <osd0.bin> <folder>: real capture of live view (864x480, 16:9). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/lx100ii.h"
#include "../src/menu.h"
#include "../src/feat.h"
u32 lx_band[SCR_W * BAND_H], lx_frame[SCR_H][ROW_WORDS];
static u32 now = 1000, cam[LX_STRIDE * EVF_H], osd[LX_STRIDE * EVF_H], two[LX_STRIDE * EVF_H];
u32 p_ticks(void) { return now; }
/* nothing from the card or the camera here */
static int recording; int lx_recording(void) { return recording; } int lx_cam_lang(void) { return 1; }
int p_fopen(const char *p) { return -1; } int p_fread(void *d, u32 n) { return -1; } int p_fseek(u32 o) { return -1; } int p_fsize(void) { return -1; } void p_fclose(void) {}
int p_file_read(const char *p, void *d, u32 n) { return -1; } int p_file_write(const char *p, const void *s, u32 n) { return -1; } int p_file_remove(const char *p) { return -1; }
int lx_ui_app(void) { return 1; } int nova_fs_ok(void) { return 0; } u32 nova_raw_keys(void) { return 0; } int nova_running(void) { return 1; } int lx_limit(int off) { return off; } int lx_sscan(int h) { return 1; } int lx_grain(int l, int r) { return 1; } int lx_expo(int m, int c, int s) { return 1; } int lx_iso_min(int i) { return 1; } int lx_alc(int o) { return 1; } u32 lx_shots(void) { return 1350; } int lx_mode_sm(void) { return 1; } int lx_night(int l, int e, int y) { return 1; }
extern const u8 rec_standard[]; u32 lx_card_events;
const u8 *lx_rom_curve(int s) { return rec_standard; } const u8 *lx_rom_family(int f) { static u8 z[LX_FAMILY]; return z; }
int lx_look_ready(void) { return 1; } int lx_look_active(void) { return 0; } void lx_look_refresh(void) {} void lx_look_set(const u8 *c, const u8 *f) {} void lx_plan_set(const u16 *p, int wb, int r, int g, int b, int t) {}
int fs_get_volume(int d, void **v) { return -1; } int fs_find(void *v, void *s, int *h, void *a, int *n, u32 l, int *h2) { return -1; } int fs_find_close(int h, int h2) { return 0; }
static int bad;
static void check(const char *n, int ok) { printf("  %s  %s\n", ok ? "PASS" : "FAIL", n); bad |= !ok; }
static void save(const char *dir, const char *name, const u32 *o, int w, int h)
{
    char p[300]; snprintf(p, sizeof p, "%s/%s.ppm", dir, name); FILE *f = fopen(p, "wb"); if (!f) exit(3); fprintf(f, "P6\n%d %d\n255\n", w, h);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { u32 q = o[y * LX_STRIDE + x], a = q & 255; for (int s = 24; s; s -= 8) { int bg = s == 24 ? 120 : s == 16 ? 130 : 110; fputc(((q >> s & 255) * a + bg * (255 - a)) / 255, f); } }
    fclose(f);
}
void feat_note(const char *m, u32 ms);
int main(int c, char **v)
{
    static const lx_view V[] = { {864,480,0,38,864,404}, {864,480,0,0,864,480}, {864,480,144,0,576,480}, {864,480,48,0,768,480}, {1280,720,140,12,998,666} };
    static const double R[9] = { 0, 2.39, 2, 1.85, 16 / 9., 4 / 3., 1, .8, 9 / 16. };
    if (c < 3) return 2;
    FILE *f = fopen(v[1], "rb"); if (!f || fread(cam, 0x1400, 480, f) != 480) return 2; fclose(f);
    int under = 1, same = 1, gone = 1, twice = 1, inside = 1, ratio = 1, drawn = 0;
    static u32 shot[LX_STRIDE * EVF_H]; memcpy(shot, cam, sizeof cam);
    for (int k = 0; k < 5; k++) for (int g = 0; g < 9; g++) for (int d = 0; d < 6; d += 5) for (int s = 0; s < 3; s++) {
        if (k == 4) memset(cam, 0, sizeof cam);               /* no viewfinder capture: empty background */
        const lx_view *w = &V[k]; cfg.guides = g; cfg.guide_dim = d; cfg.safe = s; if (!lx_guides_on()) continue;
        memcpy(osd, cam, sizeof osd); memcpy(two, cam, sizeof two); lx_guides_draw(osd, two, (uptr)w); same &= !memcmp(osd, two, sizeof osd);
        int lo = 9999, hi = -1, top = 9999, bot = -1;
        for (int y = 0; y < EVF_H; y++) for (int x = 0; x < LX_STRIDE; x++) { u32 a = cam[y * LX_STRIDE + x], b = osd[y * LX_STRIDE + x];
            if (a && a != b) under = 0;
            if (a != b) { drawn++; if (x < w->x || x >= w->x + w->iw || y < w->y || y >= w->y + w->ih) inside = 0;
                if ((b & 255) == 253) { if (x < lo) lo = x; if (x > hi) hi = x; if (y < top) top = y; if (y > bot) bot = y; } } }
        if (g && !s && hi >= 0) { double pw = (hi - lo + 1) * (w->w == LX_W ? 5 / 6. : 1), ph = bot - top + 1, e = pw / ph / R[g]; if (e < .985 || e > 1.015) { ratio = 0; printf("view %d frame %d : %.3f\n", k, g, pw / ph); } }
        lx_guides_draw(osd, osd, (uptr)w); twice &= !memcmp(osd, two, sizeof osd);
        lx_guides_erase(osd, two, (uptr)w); gone &= !memcmp(osd, cam, sizeof osd) && !memcmp(two, cam, sizeof two); }
    check("the camera's pixels are never modified", under); check("two identical buffers", same); check("everything stays inside the picture", inside && drawn);
    check("frame proportions within 1.5 %", ratio); check("drawing again does not darken further", twice); check("erasing gives back the original capture", gone);
    memcpy(cam, shot, sizeof cam);
    cfg.guides = 1; cfg.guide_dim = 3; cfg.safe = 0; memcpy(osd, cam, sizeof osd); lx_guides_draw(osd, osd, (uptr)&V[0]); save(v[2], "g0", osd, 864, 480);
    cfg.guides = 6; cfg.guide_dim = 4; memcpy(osd, cam, sizeof osd); lx_guides_draw(osd, osd, (uptr)&V[0]); save(v[2], "g1", osd, 864, 480);
    cfg.guides = 7; cfg.guide_dim = 0; memcpy(osd, cam, sizeof osd); lx_guides_draw(osd, osd, (uptr)&V[0]); save(v[2], "g2", osd, 864, 480);
    cfg.guides = 0; cfg.safe = 1; memcpy(osd, cam, sizeof osd); lx_guides_draw(osd, osd, (uptr)&V[0]); save(v[2], "g3", osd, 864, 480);
    cfg.safe = 0;
    /* chip and red frame, on the same capture */
    lx_view lcd = V[0], evf = V[4]; int ok = 1, back = 1, yes = 1;
    for (int t = 0; t < 5; t++) {
        cfg.hud = 1; cfg.splash = 2; cfg.look = t == 1 || t == 4 ? 9 : t == 3 ? 30 : 0; cfg.t_contrast = t == 4 ? 10 : 0; cfg.rec_limit_off = t == 3; recording = cfg.rec_frame2 = t == 2; cfg.guides = t == 4 ? 1 : 0; cfg.guide_dim = 3;
        if (!t) lx_boot_ready(); if (t == 2) feat_note("29:59 limit restored", 1800); lx_chip_next(1); yes &= lx_chip_on() != 0; lx_chip_draw(0);
        memcpy(osd, cam, sizeof osd); memcpy(two, cam, sizeof two); lx_guides_draw(osd, two, (uptr)&lcd); char nm[4] = { 'c', (char)('0' + t), 0 }; save(v[2], nm, osd, 864, 480);
        for (int i = 0; i < LX_STRIDE * 480; i++) ok &= !cam[i] || osd[i] == cam[i]; ok &= !memcmp(osd, two, sizeof osd) && memcmp(osd, cam, sizeof osd);
        memcpy(shot, osd, sizeof osd); lx_guides_draw(osd, two, (uptr)&lcd); back &= !memcmp(osd, shot, sizeof osd);
        lx_guides_erase(osd, two, (uptr)&lcd); back &= !memcmp(osd, cam, sizeof osd) && !memcmp(two, cam, sizeof osd); now += 4000; lx_chip_next(1); }
    check("chip: a text in each case", yes); check("chip and red frame: icons intact, two equal buffers", ok); check("drawing again changes nothing, erasing gives back the capture", back);
    cfg.guides = cfg.t_contrast = 0; cfg.look = 9; lx_chip_next(1); lx_chip_draw(0); memcpy(osd, cam, sizeof osd); memcpy(two, cam, sizeof two); lx_guides_draw(osd, two, (uptr)&lcd);
    int x = 60 * LX_STRIDE + 400; memcpy(osd, cam, sizeof osd); osd[x] = 0xC8C8C8FF; memcpy(shot, osd, sizeof osd); lx_guides_draw(osd, two, (uptr)&lcd);
    check("a camera icon in its place: the chip gives way", !memcmp(osd, shot, sizeof osd) && !memcmp(two, cam, sizeof two));
    memset(osd, 0, sizeof osd); osd[x] = 0xC8C8C8FF; lx_guides_draw(osd, osd, (uptr)&lcd); check("without the grid: it takes the next place", osd[132 * LX_STRIDE + 300] && !osd[60 * LX_STRIDE + 450]);
    memset(osd, 0, sizeof osd); recording = cfg.rec_frame2 = 1; lx_chip_draw(1); lx_guides_draw(osd, osd, (uptr)&evf); save(v[2], "c5", osd, 1280, 720); check("viewfinder: complete outline", osd[0] && osd[1279] && osd[719 * LX_STRIDE] && osd[719 * LX_STRIDE + 1279]);
    cfg.hud = 0; recording = 0; cfg.look = 0; lx_chip_next(1); check("everything off: nothing to draw", !lx_guides_on());
    memset(two, 0, sizeof two); lx_ui_init(); menu_open(); int eq = 1;
    for (int n = 0; n < 60; n++) { now += 40; if (n == 20) menu_key(K_MENU, 0); if (n == 45) menu_key(K_RIGHT, 0); lx_ui_render(now); lx_ui_blit(two, two, BLIT_EVF | (n ? BLIT_CHANGED : 0)); lx_ui_blit(osd, osd, BLIT_EVF); eq &= !memcmp(osd, two, sizeof osd); }
    int full = 1; for (int i = 0; i < LX_STRIDE * EVF_H; i++) full &= (osd[i] & 255) == 255;
    check("viewfinder: 1280x720 fully covered", full); check("viewfinder: changed lines only = complete picture", eq); save(v[2], "evf", osd, 1280, 720);
    puts(bad ? "RESULT: FAIL" : "RESULT: PASS"); return bad;
}
