/* PC simulator of the LX100 II menu: same menu code and same 864x480 composition as the camera.
 * sim_lx <folder> "<script>" [camera language]: U D L R S(MENU/SET) B(trash) I(DISP) Q(Q.MENU), @x,y touch, ~x0,y0,x1,y1 drag, NOVALANG.BIN read from <folder>; !name = wait until still, then <folder>/name.ppm */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/lx100ii.h"
#include "../src/menu.h"
#include "../src/looks.h"
static int cam_lang = 1;
int lx_cam_lang(void) { return cam_lang; }
static FILE *lang;                               /* NOVALANG.BIN in the folder; missing: English, as on the camera */
static char dir[260];
int p_fopen(const char *p) { char b[300]; snprintf(b, sizeof b, "%s/%s", dir, p + 3); return (lang = fopen(b, "rb")) ? 0 : -1; }
int p_fread(void *d, u32 n) { return (int)fread(d, 1, n, lang); }
int p_fseek(u32 o) { return fseek(lang, (long)o, SEEK_SET); }
int p_fsize(void) { long a = ftell(lang); fseek(lang, 0, SEEK_END); long n = ftell(lang); fseek(lang, a, SEEK_SET); return (int)n; }
void p_fclose(void) { if (lang) fclose(lang); lang = 0; }
int p_file_read(const char *p, void *d, u32 n) { return -1; }
int p_file_write(const char *p, const void *s, u32 n) { return -1; }
int p_file_remove(const char *p) { return -1; }
int lx_ui_app(void) { return 1; } int lx_recording(void) { return 0; } int nova_fs_ok(void) { return 1; } u32 nova_raw_keys(void) { return 0; } int nova_running(void) { return 1; }
extern void feat_autosave_tick(u32 now, int open);
const u8 *lx_rom_curve(int s) { return rec_standard; } const u8 *lx_rom_family(int f) { static u8 z[LX_FAMILY]; return z; }
int lx_look_ready(void) { return 1; } int lx_look_active(void) { return 0; } void lx_look_refresh(void) {} void lx_look_set(const u8 *c, const u8 *f) {}
void lx_plan_set(const u16 *p, int wb, int r, int g, int b, int t) {}
u32 lx_card_events;
#include <io.h>                                   /* LUTS folder: same shape of answer as the camera (cube.c) */
typedef struct { const char *path; u16 flags, max; u32 zero; int (*cb)(const u8 *, u32 *); u32 user; } find_spec;
int fs_get_volume(int d, void **v) { *v = dir; return 0; } int fs_find_close(int h, int h2) { return 0; }
int fs_find(void *v, find_spec *s, int *h, void *a, int *n, u32 lim, int *h2)
{
    char b[300]; struct _finddata_t f; snprintf(b, sizeof b, "%s%s", dir, s->path); intptr_t k = _findfirst(b, &f); *n = 0; if (k < 0 || !s->cb) return 0xa508;
    do { u8 e[128] = {0}; if (strlen(f.name) > 12) continue; strcpy((char *)e, f.name); e[0x58] = f.attrib & _A_SUBDIR ? 0x10 : 0x20; ++*n; s->cb(e, 0); } while (!_findnext(k, &f)); _findclose(k); return 0xa508;
}
int lx_limit(int off) { return off; } int lx_sscan(int h) { return 1; } int lx_grain(int l, int r) { return 1; } int lx_expo(int m, int c, int s) { return 1; } int lx_iso_min(int i) { return 1; } int lx_alc(int o) { return 1; } u32 lx_shots(void) { return 1350; } int lx_fn(const int *b, const int *f) { return 0; } int lx_fn_button(int k) { return 0; } int lx_fn_locked(void) { return 0; } int lx_mode_sm(void) { return 1; } int lx_night(int l, int e, int y) { return 1; }            /* no camera here */
u32 lx_band[SCR_W * BAND_H], lx_frame[SCR_H][ROW_WORDS];
static u32 now = 1000, osd[LX_STRIDE * LX_H];
u32 p_ticks(void) { return now; }
static void settle_n(int n) { while (n--) { now += 40; feat_autosave_tick(now, 1); lx_ui_render(now); } }
static void settle(void) { int n = 0; do { now += 40; feat_autosave_tick(now, 1); lx_ui_render(now); } while (menu_animating() && ++n < 500); if (n >= 500) { puts("animation never ends"); exit(1); } }
int main(int c, char **v)
{
    static const char K[] = "UDLRSBIQ"; static const u32 M[] = { K_UP, K_DOWN, K_LEFT, K_RIGHT, K_MENU, K_FN2, K_DISP, K_PLAY };
    if (c < 3) return 2;
    if (c > 3) cam_lang = atoi(v[3]);
    snprintf(dir, sizeof dir, "%s", v[1]); lx_ui_init(); lx_ui_apply(); for (int i = 0; i < 12; i++) lx_luts_tick(); lx_ui_open(); settle();
    for (char *t = strtok(v[2], " "); t; t = strtok(0, " ")) {
        if (*t == '!') {
            char p[300]; snprintf(p, sizeof p, "%s/%s.ppm", v[1], t + 1); FILE *f = fopen(p, "wb"); if (!f) { perror(p); return 1; }
            lx_ui_blit(osd, osd, 0); fprintf(f, "P6\n%d %d\n255\n", LX_W, LX_H);
            for (int y = 0; y < LX_H; y++) for (int x = 0; x < LX_W; x++) { u32 q = osd[y * LX_STRIDE + x]; if (!q) q = (menu_compact() ? 0x406080u + (u32)(x / 8) * 0x10000u + (u32)(y / 8) : 0xff00ff) << 8 | 255;   /* peek: made-up live view; elsewhere, a hole */ if ((q & 255) != 255) return 3; fputc(q >> 24, f); fputc(q >> 16 & 255, f); fputc(q >> 8 & 255, f); }
            fclose(f); continue; }
        int x, y, x1, y1;
        if (sscanf(t, "@%d,%d", &x, &y) == 2) { now += 400; menu_touch(x, y, 1); settle_n(2); menu_touch(x, y, 2); settle(); continue; }
        if (sscanf(t, "~%d,%d,%d,%d", &x, &y, &x1, &y1) == 4) {
            now += 400; menu_touch(x, y, 1); settle_n(1);
            for (int i = 1; i <= 8; i++) { menu_touch(x + (x1 - x) * i / 8, y + (y1 - y) * i / 8, 3); settle_n(1); }
            menu_touch(x1, y1, 2); settle(); continue; }
        for (; *t; t++) { const char *k = strchr(K, *t); if (!k) { printf("key %c ?\n", *t); return 2; } menu_key(M[k - K], 0); settle(); }
    }
    extern int g_text_cut; if (c > 3) printf("cut %d ", g_text_cut);
    printf("screen %d\n", menu_test_screen()); return 0;
}
