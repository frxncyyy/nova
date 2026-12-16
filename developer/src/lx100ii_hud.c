/* LX100 II: on-screen chip while the menu is closed (NOVA's feat.c and ovl.c): ready at start-up, messages, active look.
 * Drawn with the guides (lx100ii_ui.c), only where the camera's display is empty; otherwise it gives way.
 * Missing: start-up progress (the settings are read once everything is ready). Lamp: lx100ii_hw.c. */
#include "lx100ii.h"
#include "menu.h"
#include "feat.h"
#include "gfx.h"
#include "assets.h"
#include "i18n.h"
#include "looks.h"
extern int n_luts; extern char lut_name[][20];
static char note_txt[80]; static u32 note_until;
void feat_note(const char *m, u32 ms) { int i = 0; while (m[i] && i < 78) { note_txt[i] = m[i]; i++; } note_txt[i] = 0; note_until = p_ticks() + (ms < 1200 ? 1200 : ms); if (!note_until) note_until = 1; }

#define BC_READY_MS 2500
#define BC_FADE_MS 500
#define BC_WAIT_MS 3000
static int bc_state, live; static u32 bc_t0, bc_run;      /* 2 = ready, waiting or shown */
void lx_boot_ready(void) { bc_state = 2; bc_t0 = 0; bc_run = p_ticks(); }
static int feat_boot_chip(int *kind, int *alpha)
{
    if (!bc_state || cfg.splash < 2) return 0;              /* Screen (2) or LED + Screen (3) only */
    u32 now = p_ticks();
    if (!bc_t0) {                                          /* wait for the shooting screen, at most BC_WAIT_MS */
        if (live) bc_t0 = now ? now : 1;
        else { if (now - bc_run >= BC_WAIT_MS) bc_state = 0; return 0; }
    }
    u32 el = now - bc_t0;
    if (el >= BC_READY_MS + BC_FADE_MS) { bc_state = 0; return 0; }
    *kind = 6; *alpha = el <= BC_READY_MS ? 255 : 255 - (int)((el - BC_READY_MS) * 255 / BC_FADE_MS);
    *alpha &= ~15; return 1;                               /* 16 fade steps: each one redraws the chip once */
}
int feat_sscan_text(char *b)                     /* "SS 50.00 Hz"; 0 = off */
{
    if (!cfg.sscan) { b[0] = 0; return 0; }
    char *p = s_cat(b, "SS "); p += fmt_int(p, cfg.sscan_hz / 100); *p++ = '.'; *p++ = (char)('0' + cfg.sscan_hz / 10 % 10); *p++ = (char)('0' + cfg.sscan_hz % 10); s_cat(p, " Hz");
    return 1;
}
int feat_chip_text(char *b)
{
    u32 now = p_ticks(); b[0] = 0;
    { int k, a; if (feat_boot_chip(&k, &a)) {
        s_cat(b, tr("NOVA ready"));                        /* the HUD chip slot is 176 px wide: no room for a hint */
        return 6 | (a << 8); } }
    if (note_until && (int)(now - note_until) < 0) { s_cat(b, note_txt); return 3; }
    note_until = 0;
    if (cfg.hud && cfg.sscan) { feat_sscan_text(b); if (cfg.look) { s_cat(b, "  ·  "); s_cat(b, look_get(cfg.look)->name); } return 1; }   /* Synchro Scan first: the camera shows the standard Tv */
    if (cfg.hud && (cfg.look || (cfg.lut > 0 && cfg.lut <= n_luts) || tone_active() || cfg.rec_limit_off)) {
        s_cat(b, cfg.look ? look_get(cfg.look)->name : (tone_active() ? "Tone" : "")); if (cfg.look && tone_active()) s_cat(b, tr(" +tone"));
        if (cfg.lut > 0 && cfg.lut <= n_luts) { if (b[0]) s_cat(b, "  ·  "); s_cat(b, tr("LUT ")); s_cat(b, lut_name[cfg.lut - 1]); }
        if (cfg.rec_limit_off) s_cat(b, b[0] ? "  ·  no limit" : "No limit");
        return 1;
    }
    return 0;
}
static void chip_alpha(int w, int h, int a)               /* fade: scale the alpha of every pixel of the chip sprite */
{
    int y0, y1; g_clip(0, 0, w, h); if (!g_rows(&y0, &y1)) return;
    for (int y = y0; y < y1; y++) { u32 *r = g_row(y); for (int x = 0; x < w; x++) { u32 c = r[x], al = (c >> 24) * (u32)a / 255; r[x] = (c & 0xffffff) | al << 24; } }
}
void feat_draw_chip(int w, int h, const char *b, int kind)
{
    g_clear(0); g_clip(0, 0, w, h);
    int y = (h - 24) / 2, k = kind & 0xff;
    if (k == 6) {                                          /* ✓ NOVA ready · hold MENU, then fading out */
        int a = (kind >> 8) & 0xff, tw = 34 + g_text_w(&F_SMALL, b) + 12; if (tw > w) tw = w;
        int ox = (w - tw) / 2;                                /* b19: centred in the slot */
        g_rrect(ox, y, tw, 24, 12, RGBA(16,16,19,235));
        g_disc((ox + 14) << 8, (y + 12) << 8, 8 << 8, T.ok);
        g_line8((ox + 10) << 8, (y + 12) << 8, (ox + 13) << 8, (y + 15) << 8, 2 << 8, RGB(10,30,16)); g_line8((ox + 13) << 8, (y + 15) << 8, (ox + 18) << 8, (y + 9) << 8, 2 << 8, RGB(10,30,16));
        g_textb_fit(&F_SMALL, ox + 30, y + 18, b, T.text, 0, w - ox - 30 - 8);
        if (a < 255) chip_alpha(w, h, a);
        g_noclip(); return;
    }
    int tw = g_text_w(&F_SMALL, b) + 36; if (tw > w) tw = w;
    g_rrect(0, y, tw, 24, 12, RGBA(16,16,19,kind == 2 ? 235 : 215));
    g_rrect(8, y + 8, 8, 8, 4, kind == 3 ? T.warn : T.accent);
    int tx = 24;
    g_textb_fit(&F_SMALL, tx, y + 18, b, T.text, 0, w - tx - 8);   /* cut with an ellipsis */
    g_noclip();
}

static char txt[80]; static int kind;
int lx_chip_on(void) { return kind; }
int lx_chip_next(int visible)                /* 1 = the chip changes */
{
    char t[80]; live = visible; int k = feat_chip_text(t), i = 0;
    while (t[i] && t[i] == txt[i]) i++;
    if (k == kind && t[i] == txt[i]) return 0;
    i = 0; do txt[i] = t[i]; while (t[i++]); kind = k; return 1;
}
/* drawn at 176x28 (NOVA's 720x480 space), then scaled to the output, in OSD words; scratch: CHIP_W * CHIP_H words */
void lx_chip_render(u32 *scratch, u32 *out, int w, int h)
{
    g_target(scratch, 0, 0, CHIP_W, CHIP_H, CHIP_W); g_noclip(); feat_draw_chip(CHIP_W, CHIP_H, txt, kind); g_noclip();
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
        u32 u = (u32)x * CHIP_W * 256 / w, v = (u32)y * CHIP_H * 256 / h, a = 0, r = 0, g = 0, b = 0;
        for (int k = 0; k < 4; k++) {
            u32 xx = (u >> 8) + (k & 1), yy = (v >> 8) + (k >> 1), m = ((k & 1 ? u & 255 : 256 - (u & 255)) * (k >> 1 ? v & 255 : 256 - (v & 255))) >> 8;
            if (xx >= CHIP_W || yy >= CHIP_H || !m) continue;
            u32 c = scratch[yy * CHIP_W + xx], t = (c >> 24) * m; a += t; r += (c >> 16 & 255) * t; g += (c >> 8 & 255) * t; b += (c & 255) * t; }
        out[y * w + x] = a >> 8 ? (r / a) << 24 | (g / a) << 16 | (b / a) << 8 | a >> 8 : 0; }
}
