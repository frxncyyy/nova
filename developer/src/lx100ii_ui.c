/* LX100 II: menu pages, rendering and the little platform layer needed. Replaces fw.c, feat.c, pages.c and their GX80
 * addresses, none of which is linked (checked by test/lx100ii/check_image.py).
 * Nothing here calls the firmware: everything goes through the lx_* functions of lx100ii_hw.c. */
#include "lx100ii.h"
#include "can.h"
#include "feat.h"
#include "i18n.h"
#include "menu.h"

/* ---- couche plateforme ---- */
static u32 pool[4 * 24200 / 4];             /* labels 1..4 of the shelf (can.c) */
void *p_lease(u32 size) { return size <= sizeof pool ? pool : 0; }
void  p_unlease(void *p) { (void)p; }
void *p_memcpy(void *d, const void *s, u32 n) { u8 *a = d; const u8 *b = s; for (u32 i = 0; i < n; i++) a[i] = b[i]; return d; }
void *p_memset(void *d, int c, u32 n) { u8 *a = d; for (u32 i = 0; i < n; i++) a[i] = (u8)c; return d; }
/* p_file_*, p_fopen, p_fread, p_fseek, p_fclose: lx100ii_hw.c or simulator */
void *p_scratch(u32 *len) { *len = sizeof lx_band; return lx_band; }   /* free between two frames */
/* clock and battery: sources not proven on this camera, so nothing is shown (ui_topbar) */
void  p_state_text(int what, char *d) { (void)what; d[0] = 0; }
int   p_battery_bars(void) { return -1; }

/* ---- what menu.c, can.c and ui.c expect from feat.c / i18n.c: English; films: lx100ii_films.c ---- */
config cfg;
/* camera language -> GX80 index expected by i18n.c (CAM[]): order differs from Arabic on; Ukrainian unknown to NOVA in Auto */
int nm_language(void)
{
    static const u8 GX80[29] = { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 13, 15, 16, 18, 19, 1, 21, 22, 23, 17, 24, 25, 26, 27, 1 };
    int c = lx_cam_lang(); return c >= 0 && c < 29 ? GX80[c] : 1;
}

/* ---- pages: only what keeps its promise ---- */
static void accent_changed(item *it)
{
    static const u32 acc[] = { RGB(255,196,0), RGB(226,36,44), RGB(40,200,190), RGB(236,236,240) };
    (void)it; T.accent = acc[cfg.theme];
}
static const char *const ACCENTS[] = { "Lumix yellow", "Leica red", "Teal", "Mono" };
static const char *lang_choices[NOVA_LANG_MAX + 1];
static void pages_lang_names(void) { for (int i = 0; i <= NOVA_LANG_MAX && i < i18n_nlangs(); i++) lang_choices[i] = i18n_lang_name(i); }
static void lang_changed(item *it) { (void)it; i18n_tick(); pages_lang_names(); }
/* Night mode: rows and rules of g9menu.c. Apply at start-up is on the NOVA Fn page, as in NOVA. */
static int night_on;
static int night_apply(void)
{
    night_on = lx_night(cfg.g9_night_lcd ? cfg.g9_night_lcdlv : 0, cfg.g9_night_evf ? cfg.g9_night_evflv : 0, cfg.g9_night_luma);
    int ok = night_on; night_on &= cfg.g9_night_lcd | cfg.g9_night_evf; return ok;
}
static void night_changed(item *it)
{
    (void)it; int l = cfg.g9_night_lcd, e = cfg.g9_night_evf;
    menu_toast(!night_apply() ? "Night mode: firmware bytes differ" : l && e ? "Night mode: monitor + LVF" : l ? "Night mode: monitor" : e ? "Night mode: LVF" : "Night mode off", 1600);
}
static const char *inf_night(item *it) { (void)it; return cfg.g9_night_lcd || cfg.g9_night_evf ? night_on ? "On" : "Set" : "Off"; }
static const item it_night[] = {
 {"Monitor in red", IT_TOGGLE, FL_EXP, IC_MONITOR, &cfg.g9_night_lcd, 0,0, 0,0,0,0, night_changed, 0, "Rear monitor: live view and camera info shown in red", 0},
 {"Monitor level", IT_INT, 0, IC_BRIGHTNESS_6, &cfg.g9_night_lcdlv, 0,0, 1,5,1,0, night_changed, 0, "Red brightness 1 (dim) .. 5 (full)", 0},
 {"LVF in red", IT_TOGGLE, FL_EXP, IC_VISIBILITY, &cfg.g9_night_evf, 0,0, 0,0,0,0, night_changed, 0, "Viewfinder in red (switches with the eye sensor by itself)", 0},
 {"LVF level", IT_INT, 0, IC_BRIGHTNESS_6, &cfg.g9_night_evflv, 0,0, 1,5,1,0, night_changed, 0, "Red brightness 1 (dim) .. 5 (full)", 0},
 {"Brightness to red", IT_TOGGLE, FL_EXP, IC_MONOCHROME_PHOTOS, &cfg.g9_night_luma, 0,0, 0,0,0,0, night_changed, 0, "On: the whole picture as red brightness (blue and green stay visible). Off: red channel only", 0},
};
static const page pg_night = {"Night mode", IC_BRIGHTNESS_6, (item *)it_night, sizeof it_night / sizeof *it_night, 0};
/* NOVA Fn and AF scope: rows and rules of g9menu.c.
 * Buttons of this camera: Fn1 to Fn5, then Fn6 to Fn10 on the touch screen. */
static const char *const FN_BTN[] = {"Off", "Fn1", "Fn2", "Fn3", "Fn4", "Fn5", "Touch Fn6", "Touch Fn7", "Touch Fn8", "Touch Fn9", "Touch Fn10"};
static const char *const FN_FUNC[] = {"None", "AF point scope", "Night mode",
    "WB: AWB", "WB: Daylight", "WB: Cloudy", "WB: Shade", "WB: Incandescent", "WB: Flash", "WB: White set 1", "WB: White set 2", "WB: White set 3", "WB: White set 4", "WB: Colour temp.",
    "Style: Standard", "Style: Vivid", "Style: Natural", "Style: Monochrome", "Style: L.Monochrome", "Style: Scenery", "Style: Portrait", "Style: Custom", "Style: Cinelike D", "Style: Cinelike V",
    "Video record", "Rec / playback switch", "Operation lock", "Open NOVA"};
enum { FN_N = sizeof FN_FUNC / sizeof *FN_FUNC };
static int fn_set(void) { return (cfg.g9_fna_btn && cfg.g9_fna_fn) || (cfg.g9_fnb_btn && cfg.g9_fnb_fn); }
static int fn_on(void) { return lx_fn_button(0) || lx_fn_button(1); }
static int fn_apply(void) { int b[2] = { cfg.g9_fna_btn, cfg.g9_fnb_btn }, f[2] = { cfg.g9_fna_fn, cfg.g9_fnb_fn }; return lx_fn(b, f); }
SMALL static void fn_changed(item *it)
{
    (void)it; int r = fn_apply();
    menu_toast(r == -1 ? "NOVA Fn: Fn hook site differs" : r == -2 ? "NOVA Fn: that button is already used by NOVA" : r ? "NOVA Fn: that button holds no camera function"
        : fn_on() ? "NOVA Fn active (until power-off; camera Fn settings unchanged)" : "NOVA Fn: no button assigned", 1800);
}
SMALL static int cine_film(int v) { for (int i = 1; i <= look_count(); i++) { const char *n = look_get(i)->name, *w = v ? "Cinelike V" : "Cinelike D"; while (*n && *n == *w) n++, w++; if (!*n && !*w) return i; } return 0; }
SMALL void lx_fn_do(int night, int cine)
{
    if (night) { if (night_on) night_on = !lx_night(0, 0, 0);
        else { int l = cfg.g9_night_lcd, e = cfg.g9_night_evf, n = !l && !e; night_on = lx_night(l | n ? cfg.g9_night_lcdlv : 0, e | n ? cfg.g9_night_evflv : 0, cfg.g9_night_luma); } }
    if (!cine) return;
    int f = cine < 3 ? cine_film(cine - 1) : cfg.look && (cfg.look == cine_film(0) || cfg.look == cine_film(1)) ? 0 : cfg.look;
    if (f != cfg.look) load_film(f);
}
SMALL static const char *inf_fn(item *it)
{
    (void)it; static char b[40]; b[0] = 0;
    for (int k = 0; k < 2; k++) if (lx_fn_button(k)) { if (b[0]) s_cat(b, ", "); s_cat(b, FN_BTN[lx_fn_button(k)]); }
    return b[0] ? b : fn_set() ? "Not applied" : "Off";
}
SMALL static const char *inf_fnstate(item *it)
{
    (void)it; static char b[48]; b[0] = 0;
    if (!fn_on()) return fn_set() ? "Saved, not applied: change a row" : "No button assigned";
    s_cat(b, "Active"); if (lx_fn_locked()) s_cat(b, ", operation lock ON"); return b;
}
static int wrap(const char *s, int x, int y, int w, u32 c);
SMALL static void fn_panel(const page *p, int sel, int x, int y, int w, int h)
{
    (void)p; (void)sel; (void)h;
    g_text(&F_BOLD, x + 16, y + 12, "Button map", T.text);
    for (int k = 0; k < 2; k++) {
        int yy = y + 50 + k * 64, b = k ? cfg.g9_fnb_btn : cfg.g9_fna_btn, on = lx_fn_button(k) > 0;
        g_rrect(x + 14, yy, 110, 28, 8, on ? T.accent : RGB(20,20,24));
        g_text_c(&F_SMALL, x + 69, yy + 5, b ? FN_BTN[b] : "no button", on ? T.accent_text : T.dim);
        g_text(&F_SMALL, x + 16, yy + 32, FN_FUNC[k ? cfg.g9_fnb_fn : cfg.g9_fna_fn], T.text);
        g_text(&F_SMALL, x + 132, yy + 5, k ? "NOVA Fn B" : "NOVA Fn A", T.dim);
    }
    int yy = y + 190; static const char *const L[] = { "Camera Fn settings stay as", "they are; the button is back", "at power-off or when Off." };
    for (int i = 0; i < 3; i++) yy += 19 * wrap(L[i], x + 16, yy, w - 28, T.dim);
}
static const char *const AFMAG[] = {"Camera (MF assist)", "3x", "6x", "10x"};
static const char *const AFHOLD[] = {"Toggle", "Hold (Fn1 / Fn2)"};
static const char *const AFDISP[] = {"Camera setting", "Full", "PIP"};
static const item it_af[] = {
 {"Magnification", IT_CHOICE, 0, IC_FILTER_CENTER_FOCUS, &cfg.g9_af_mag, AFMAG, 4, 0,0,0,0, fn_changed, 0, "Enlargement while the scope is open; the camera's MF-assist value comes back when it closes", 0},
 {"Button behaviour", IT_CHOICE, 0, IC_TOUCH_APP, &cfg.g9_af_hold, AFHOLD, 2, 0,0,0,0, fn_changed, 0, "Toggle: press opens, next press closes. Hold: open while held (only on Fn1 / Fn2)", 0},
 {"Display", IT_CHOICE, 0, IC_ASPECT_RATIO, &cfg.g9_af_disp, AFDISP, 3, 0,0,0,0, fn_changed, 0, "Full screen or picture-in-picture", 0},
 {"Also in AFS without AF lock", IT_TOGGLE, FL_EXP, IC_SCIENCE, &cfg.g9_af_force, 0,0, 0,0,0,0, fn_changed, 0, "Untested: opens the scope in AFS without half-press. Leave off for the first tests", 0},
};
static const page pg_afscope = {"AF point scope", IC_FILTER_CENTER_FOCUS, (item *)it_af, sizeof it_af / sizeof *it_af, 0, "Works in MF, or AFS with AF+MF on while AF is locked"};
/* Exposure: rows and rules of g9menu.c. Minimum speed, maximum ISO and compensation in M are in the camera's own menus.
 * No 100 to 160: with auto ISO this camera itself raises the minimum to 200 (0x040908CC). */
static const char *const ISOLO[] = {"AUTO (200)", "200", "250", "320", "400", "500", "640", "800", "1000", "1250", "1600", "2000", "2500", "3200"};
static int ae_set(void) { return cfg.g9_isolo || cfg.g9_eo_multi || cfg.g9_eo_centre || cfg.g9_eo_spot; }
static int ae_apply(void) { int ok = lx_expo(cfg.g9_eo_multi, cfg.g9_eo_centre, cfg.g9_eo_spot); return lx_iso_min(cfg.g9_isolo) && ok; }
static void ae_changed(item *it) { (void)it; if (!ae_apply()) menu_toast("firmware bytes differ: not applied", 1800); }
static const item it_eo[] = {
 {"Multi metering", IT_INT, FL_EXP, IC_EXPOSURE, &cfg.g9_eo_multi, 0,0, -6,6,1,"/6 EV", ae_changed, 0, "Added to the metered exposure in multi metering (+ = brighter); exposure compensation still adds on top", 0},
 {"Centre weighted", IT_INT, FL_EXP, IC_EXPOSURE, &cfg.g9_eo_centre, 0,0, -6,6,1,"/6 EV", ae_changed, 0, "Offset for centre-weighted metering", 0},
 {"Spot", IT_INT, FL_EXP, IC_EXPOSURE, &cfg.g9_eo_spot, 0,0, -6,6,1,"/6 EV", ae_changed, 0, "Offset for spot metering", 0},
};
static const page pg_eo = {"Exposure offset adjust", IC_EXPOSURE, (item *)it_eo, 3, 0, "Per metering mode, like newer Lumix cameras"};
static const item it_expo[] = {
 {"Auto ISO", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"ISO Auto min. (photo)", IT_CHOICE, FL_EXP, IC_ISO, &cfg.g9_isolo, ISOLO, 14, 0,0,0,0, ae_changed, 0, 0, 0},
 {"Exposure offset adjust", IT_SUB, FL_EXP, IC_EXPOSURE, 0, 0,0, 0,0,0,0, 0, &pg_eo, "Per metering mode, 1/6 EV steps up to +-1 EV, on top of exposure compensation", 0},
};
static const page pg_expo = {"Exposure", IC_EXPOSURE, (item *)it_expo, 3, 0};
static const item it_focus[] = {
 {"AF point scope", IT_SUB, FL_EXP, IC_FILTER_CENTER_FOCUS, 0, 0,0, 0,0,0,0, 0, &pg_afscope, "Enlarges the AF area on an Fn press (MF, or AFS + AF+MF with AF locked). Assign it in Interface > NOVA Fn", 0},
};
static const page pg_focus = {"Focus", IC_CENTER_FOCUS_STRONG, (item *)it_focus, 1, 0};
static const item it_fn[] = {
 {"NOVA Fn A: button", IT_CHOICE, FL_EXP, IC_TOUCH_APP, &cfg.g9_fna_btn, FN_BTN, 11, 0,0,0,0, fn_changed, 0, "Camera Fn button that runs function A (not the one that opens NOVA)", 0},
 {"NOVA Fn A: function", IT_CHOICE, FL_EXP, IC_APPS, &cfg.g9_fna_fn, FN_FUNC, FN_N, 0,0,0,0, fn_changed, 0, "What that button does. Open NOVA = the NOVA menu (S9 style: its NOVA tab)", 0},
 {"NOVA Fn B: button", IT_CHOICE, FL_EXP, IC_TOUCH_APP, &cfg.g9_fnb_btn, FN_BTN, 11, 0,0,0,0, fn_changed, 0, "A second button with its own function", 0},
 {"NOVA Fn B: function", IT_CHOICE, FL_EXP, IC_APPS, &cfg.g9_fnb_fn, FN_FUNC, FN_N, 0,0,0,0, fn_changed, 0, "What that button does. Open NOVA = the NOVA menu (S9 style: its NOVA tab)", 0},
 {"State", IT_INFO, FL_LIVE, IC_INFO, 0, 0,0, 0,0,0,0, 0, 0, "Assignments are kept in NOVA.CFG; nothing is written to camera settings", inf_fnstate},
 {"Apply at start-up", IT_TOGGLE, FL_EXP, IC_BOLT, &cfg.g9_boot, 0,0, 0,0,0,0, 0, 0, "Off (default): the functions of this page are installed only when you change one of their rows. On: at every start", 0},
 {"Operation lock", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Lock cursor keys", IT_TOGGLE, 0, IC_LOCK, &cfg.g9_lock_cursor, 0,0, 0,0,0,0, fn_changed, 0, "What the Operation lock function blocks; press the same Fn again to unlock", 0},
 {"Lock dials", IT_TOGGLE, 0, IC_LOCK, &cfg.g9_lock_dial, 0,0, 0,0,0,0, fn_changed, 0, "Both dials and the dial press", 0},
 {"Lock DISP.", IT_TOGGLE, 0, IC_LOCK, &cfg.g9_lock_disp, 0,0, 0,0,0,0, fn_changed, 0, 0, 0},
 {"WB / style while recording", IT_TOGGLE, FL_EXP, IC_WB_SUNNY, &cfg.g9_rec_wb, 0,0, 0,0,0,0, fn_changed, 0, "Allow the one-press WB and Photo Style functions during video recording", 0},
};
static const page pg_fn = {"NOVA Fn", IC_TOUCH_APP, (item *)it_fn, sizeof it_fn / sizeof *it_fn, fn_panel, "Which camera Fn button runs which NOVA function"};
static const char *const SPLASH[] = { "Off", "LED", "Screen", "LED + Screen" };
static const char *const COMBO[] = { "Hold MENU", "Hold DISP.", "Hold Fn1" };
static const item it_disp[] = {
 {"Language", IT_CHOICE, 0, IC_APPS, &cfg.lang, lang_choices, NOVA_LANG_MAX + 1, 0,0,0,0, lang_changed, 0, "Auto follows the camera's language. Translations come from NOVALANG.BIN on the card; without it NOVA stays in English", 0},
 {"Accent colour", IT_CHOICE, 0, IC_PALETTE, &cfg.theme, ACCENTS, 4, 0,0,0,0, accent_changed, 0, 0, 0},
 {"Open NOVA with", IT_CHOICE, 0, IC_SETTINGS, &cfg.open_combo, COMBO, 3, 0,0,0,0, 0, 0, "A short press keeps its normal camera function", 0},
 {"Status chip in live view", IT_TOGGLE, 0, IC_VISIBILITY, &cfg.hud, 0,0, 0,0,0,0, 0, 0, "Shows the active look while shooting", 0},
 {"Start-up indicator", IT_CHOICE, 0, IC_AUTO_AWESOME, &cfg.splash, SPLASH, 4, 0,0,0,0, 0, 0, "Shows that NOVA is starting and when it is ready, then disappears by itself: a chip on the screen and / or the camera's lamp", 0},
 {"Touch control", IT_TOGGLE, 0, IC_TOUCH_APP, &menu_touch_on, 0,0, 0,0,0,0, 0, 0, "On by default: tap any row, drag to scroll, swipe from the left edge to go back. Off: NOVA's menus ignore taps (the panel still never reaches the camera while a menu is open)", 0},
 {"Camera UI", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Red frame while recording", IT_TOGGLE, FL_EXP, IC_VIDEOCAM, &cfg.rec_frame2, 0,0, 0,0,0,0, 0, 0, "As on recent Lumix bodies", 0},
 {"Night mode", IT_SUB, FL_EXP, IC_BRIGHTNESS_6, 0, 0,0, 0,0,0,0, 0, &pg_night, "Monitor and viewfinder in red to keep your eyes dark-adapted; separate for monitor and LVF", inf_night},
 {"NOVA Fn", IT_SUB, FL_EXP, IC_TOUCH_APP, 0, 0,0, 0,0,0,0, 0, &pg_fn, "Put a NOVA function (one-press WB / style, AF scope, night mode, open NOVA ...) on a camera Fn button", inf_fn},
};
static const char *const GUIDES[] = { "Off", "2.39:1", "2:1", "1.85:1", "16:9", "4:3", "1:1", "4:5", "9:16" };
static const char *const DIM[] = { "Off", "20%", "40%", "60%", "80%", "Black" };
static const char *const SAFE[] = { "Off", "90% (action)", "80% (title)" };
static const item it_over[] = {
 {"Frame guide", IT_CHOICE, 0, IC_CROP_FREE, &cfg.guides, GUIDES, 9, 0,0,0,0, 0, 0, "Cinema and social-format frame lines over live view", 0},
 {"Outside the frame", IT_CHOICE, 0, IC_VIGNETTE, &cfg.guide_dim, DIM, 6, 0,0,0,0, 0, 0, "Darkens the area the frame guide crops away. Tiles that would cover camera info leave a gap there", 0},
 {"Safe area", IT_CHOICE, 0, IC_CROP_FREE, &cfg.safe, SAFE, 3, 0,0,0,0, 0, 0, "Broadcast safe-area frame inside the picture (thirds and centre mark: use the camera's Guide Line / Center Marker)", 0},
};
static void limit_changed(item *it)
{
    (void)it; int want = cfg.rec_limit_off; cfg.rec_limit_off = lx_limit(want);
    menu_toast(cfg.rec_limit_off != want ? "Limit check not as expected: left alone" : want ? "29:59 limit removed (takes effect at next recording)" : "29:59 limit restored", 1800);
}
static void sscan_changed(item *it)                             /* NOVA (feat_apply_sscan); no Creative Video mode here, just S or M */
{
    (void)it; int bad = cfg.sscan && !lx_mode_sm(); if (bad) cfg.sscan = 0;
    if (!lx_sscan(cfg.sscan ? cfg.sscan_hz : 0)) cfg.sscan = 0;
    menu_toast(bad ? "Synchro Scan: set the Creative Video exposure mode to S or M" : cfg.sscan ? "Synchro Scan on (Creative Video)" : "Synchro Scan off", 1800);
}
static void sscan_hz_changed(item *it) { (void)it; if (cfg.sscan) lx_sscan(cfg.sscan_hz); }
static void alc_changed(item *it)
{
    (void)it; int ok = lx_alc(cfg.alc_off); if (!ok) cfg.alc_off = 0;
    menu_toast(!ok ? "firmware bytes differ: not applied" : cfg.alc_off ? "Auto level control off" : "Auto level control on", 1600);
}
static const char *inf_sshz(item *it) { (void)it; static char b[20]; b[0] = 0; char *p = b + fmt_int(b, cfg.sscan_hz / 100); *p++ = '.'; *p++ = (char)('0' + cfg.sscan_hz / 10 % 10); *p++ = (char)('0' + cfg.sscan_hz % 10); *p = 0; s_cat(p, " Hz"); return b; }
static const item it_video[] = {
 {"Remove 29:59 limit", IT_TOGGLE, 0, IC_TIMER, &cfg.rec_limit_off, 0,0, 0,0,0,0, limit_changed, 0, "Patches the limit check in RAM; reverts at power cycle", 0},
 {"Synchro Scan", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Synchro Scan", IT_TOGGLE, FL_EXP, IC_SHUTTER_SPEED, &cfg.sscan, 0,0, 0,0,0,0, sscan_changed, 0, "Creative Video mode: shutter 1/frequency to remove banding from screens and lights; the camera keeps showing its Tv", 0},
 {"Frequency", IT_INT, FL_EXP, IC_TUNE, &cfg.sscan_hz, 0,0, 2400,100000,10,0, sscan_hz_changed, 0, "0.1 Hz steps. Peek (DISP.) and turn the dial to tune it while watching the picture", inf_sshz},
 {"Audio", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Auto level control off", IT_TOGGLE, FL_EXP, IC_MIC, &cfg.alc_off, 0,0, 0,0,0,0, alc_changed, 0, "Fixed microphone gain: no pumping, but watch for clipping", 0},
};
/* Films: rows of pages.c, those that work here. */
static void film_toast(void) { menu_toast(feat_status(), 1400); }
extern int dt_curve_film;                    /* film details: curve to draw again */
static void look_changed(item *it) { (void)it; dt_curve_film = -1; feat_apply_look(); if (lx_film_failed()) film_toast(); }
static void engine_changed(item *it) { look_changed(it); }
static void variant_changed(item *it) { (void)it; int n = feat_film_nvar(cfg.look); if (cfg.film_var > n) cfg.film_var = n; feat_apply_look(); film_toast(); }
static const char *inf_variant(item *it)
{
    (void)it; static char b[40];
    if (!feat_film_is_lut(cfg.look)) return "No film variants";
    if (!feat_film_nvar(cfg.look)) return "Only one scan";
    b[0] = 0; s_cat(b, cfg.film_var ? feat_film_var_name(cfg.look, cfg.film_var) : "Canonical"); return b;
}
SMALL static int wrap(const char *s, int x, int y, int w, u32 c)
{
    char line[64]; int n = 0, lines = 0; s = tr(s);
    while (*s) {
        const char *e = s; while (*e && *e != ' ') e++;
        int wl = (int)(e - s); char t[64]; int k = 0; for (int i = 0; i < n; i++) t[k++] = line[i]; if (n) t[k++] = ' '; for (int i = 0; i < wl && k < 62; i++) t[k++] = s[i]; t[k] = 0;
        if (n && g_text_w(&F_SMALL, t) > w) { line[n] = 0; g_text(&F_SMALL, x, y + lines * 19, line, c); lines++; n = 0; continue; }
        for (int i = 0; i < k; i++) line[i] = t[i]; n = k; s = *e ? e + 1 : e;
    }
    if (n) { line[n] = 0; g_text(&F_SMALL, x, y + lines * 19, line, c); lines++; }
    return lines;
}
SMALL static void curve_panel(const page *p, int sel, int x, int y, int w, int h)
{
    (void)p; (void)sel; (void)h; int lk = cfg.look;
    int gx = x + 16, gy = y + 46, gw = w - 32, gh = 150;
    const char *nm = lk ? look_get(lk)->name : (tone_active() ? "Custom tone" : "Camera default");
    g_text(&F_BOLD, x + 16, y + 12, nm, T.text);
    g_rrect(gx, gy, gw, gh, 8, RGB(20,20,24));
    for (int i = 1; i < 4; i++) { g_fill(gx + gw * i / 4, gy + 4, 1, gh - 8, T.line); g_fill(gx + 4, gy + gh * i / 4, gw - 8, 1, T.line); }
    /* x axis in stops: 10 stops below sensor clip across the width; y linear output */
    static int ys[240], yl[240]; int W = gw - 8, H = gh - 10;
    static u32 ckey; u32 key = 0x811c9dc5u ^ (u32)lk ^ ((u32)gx << 10) ^ ((u32)gy << 20);       /* the curve is recomputed only when something it depends on changed, not for every band of every frame */
    { const u8 *q = (const u8 *)&cfg; for (unsigned i = 0; i < sizeof cfg; i++) key = (key ^ q[i]) * 0x01000193u; key ^= (u32)tone_active() << 1; key |= 1; }
    if (key != ckey) { ckey = key;
    static const u16 P2[17] = {65535,62757,60097,57550,55109,52773,50535,48393,46341,44376,42495,40693,38968,37316,35734,34219,32768};   /* 2^(-k/16) * 65536 */
    for (int i = 0; i < W; i++) {
        u32 st = (u32)(10 * 256) * (u32)(W - 1 - i) / (u32)(W - 1), si = st >> 8, fr = st & 255, k = fr >> 4, f = fr & 15;
        u32 m = (P2[k] * (16 - f) + P2[k + 1] * f) >> 4;                 /* 2^(-frac) in 0.16 */
        u32 xin = (u32)(((unsigned long long)(16384u >> si) * m) >> 16);
        ys[i] = (gy + gh - 5) * 16 - look_curve_y(-1, (int)xin) * H / 1024; yl[i] = (gy + gh - 5) * 16 - look_curve_y(lk, (int)xin) * H / 1024;
    } }
    for (int pass = 0; pass < 2; pass++) { const int *v = pass ? yl : ys; u32 col = pass ? T.accent : T.dim; int th = pass ? 22 : 12;   /* half thickness in 1/16 px */
        for (int i = 0; i < W; i++) { int a = v[i > 0 ? i - 1 : 0], b2 = v[i], lo = a < b2 ? a : b2, hi = a < b2 ? b2 : a;
            for (int py = (lo - th) / 16 - 1; py <= (hi + th) / 16 + 1; py++) { int c16 = py * 16 + 8, d = c16 < lo ? lo - c16 : (c16 > hi ? c16 - hi : 0), cov = (th + 8 - d) * 255 / 16;
                if (cov <= 0) continue; if (cov > 255) cov = 255; g_plot(gx + 4 + i, py, (col & 0xffffff) | ((u32)cov << 24)); } } }
    g_text(&F_SMALL, gx, gy + gh + 4, "shadows", T.dim); g_text_r(&F_SMALL, gx + gw, gy + gh + 4, "highlights", T.dim);
    int yy = gy + gh + 30;
    if (lk) {
        const look *L = look_get(lk); char b[40]; b[0] = 0;
        yy += 19 * wrap(L->desc, x + 16, yy, w - 32, T.dim) + 8;
        g_text(&F_SMALL, x + 16, yy, L->group < N_LOOK_GROUPS ? look_groups[L->group] : "My looks", T.text);
        b[0] = 0; s_cat(b, "Mix "); fmt_int(b + 4, cfg.look_strength); s_cat(b, "%"); g_text_r(&F_SMALL, x + w - 16, yy, b, T.text);
    } else wrap("The camera's own curve for the selected Photo Style.", x + 16, yy, w - 32, T.dim);
}
static const u32 BANDCOL[8] = { RGB(232,52,52), RGB(240,140,60), RGB(240,212,60), RGB(80,190,80), RGB(60,200,200), RGB(70,110,235), RGB(150,90,230), RGB(225,70,190) };
SMALL static void mixer_panel(const page *p, int sel, int x, int y, int w, int h)
{
    (void)p; (void)h; const int *ms = &cfg.cm_s0, *mh = &cfg.cm_h0;
    g_text(&F_BOLD, x + 16, y + 12, "Colour mixer", T.text);
    for (int i = 0; i < 8; i++) { int yy = y + 46 + i * 26, bw = (w - 60) * (100 + ms[i]) / 200; if (bw < 2) bw = 2;
        g_rrect(x + 16, yy + 3, 16, 16, 8, BANDCOL[i]); g_rrect(x + 42, yy + 7, w - 60, 8, 4, RGB(20,20,24)); g_rrect(x + 42, yy + 7, bw, 8, 4, (sel % 8) == i ? T.accent : BANDCOL[i]);
        g_fill(x + 42 + (w - 60) / 2, yy + 4, 1, 14, T.dim);
        if (mh[i]) { char b[8]; b[0] = 0; if (mh[i] > 0) s_cat(b, "+"); fmt_int(b + (mh[i] > 0), mh[i]); g_text_r(&F_SMALL, x + w - 6, yy - 1, b, T.dim); } }
    wrap("bar = saturation, number = hue", x + 16, y + 262, w - 32, T.dim);   /* too long for one line with our font */
}
static const item it_tone[] = {
 {"Contrast", IT_INT, 0, IC_CONTRAST, &cfg.t_contrast, 0,0, -50,50,5,0, look_changed, 0, "S-curve around middle grey", 0},
 {"Shadows", IT_INT, 0, IC_BRIGHTNESS_6, &cfg.t_shadows, 0,0, -50,50,5,0, look_changed, 0, "Open or deepen the dark tones", 0},
 {"Highlights", IT_INT, 0, IC_WB_SUNNY, &cfg.t_highlights, 0,0, -50,50,5,0, look_changed, 0, "Brighten or hold back the bright tones", 0},
 {"Midtones", IT_INT, 0, IC_EXPOSURE, &cfg.t_mid, 0,0, -50,50,5,0, look_changed, 0, "Overall brightness without moving black or white", 0},
 {"Black level", IT_INT, 0, IC_GRADIENT, &cfg.t_black, 0,0, 0,30,1,"%", look_changed, 0, "Raise the darkest output (matte look, video pedestal)", 0},
 {"White level", IT_INT, 0, IC_GRADIENT, &cfg.t_white, 0,0, 0,30,1,"%", look_changed, 0, "Lower the brightest output", 0},
};
static const page pg_tone = {"Tone tuner", IC_SHOW_CHART, (item *)it_tone, sizeof it_tone / sizeof *it_tone, curve_panel};
#define MIX(i, f, lbl, help) {lbl, IT_INT, FL_EXP, IC_PALETTE, &cfg.f, 0,0, -100,100,5,"%", look_changed, 0, help, 0}
#define HUE(i, f, lbl) {lbl, IT_INT, FL_EXP, IC_TUNE, &cfg.f, 0,0, -24,24,1,0, look_changed, 0, "Rotates this colour band (units to be calibrated)", 0}
static const item it_mixh[] = { HUE(0, cm_h0, "Reds"), HUE(1, cm_h1, "Oranges / skin"), HUE(2, cm_h2, "Yellows"), HUE(3, cm_h3, "Greens"), HUE(4, cm_h4, "Cyans"), HUE(5, cm_h5, "Blues"), HUE(6, cm_h6, "Violets"), HUE(7, cm_h7, "Magentas") };
static const page pg_mixh = {"Hue per colour", IC_TUNE, (item *)it_mixh, sizeof it_mixh / sizeof *it_mixh, mixer_panel};
static const item it_mix[] = { MIX(0, cm_s0, "Reds", "Saturation of this colour band only"), MIX(1, cm_s1, "Oranges / skin", "Skin tones live here"), MIX(2, cm_s2, "Yellows", 0), MIX(3, cm_s3, "Greens", "Foliage"), MIX(4, cm_s4, "Cyans", 0), MIX(5, cm_s5, "Blues", "Skies"), MIX(6, cm_s6, "Violets", 0), MIX(7, cm_s7, "Magentas", 0),
 {"Hue per colour", IT_SUB, FL_EXP, IC_TUNE, 0, 0,0, 0,0,0,0, 0, &pg_mixh, "Shift each band towards its neighbours", 0} };
static const page pg_mix = {"Colour mixer", IC_PALETTE, (item *)it_mix, sizeof it_mix / sizeof *it_mix, mixer_panel};
static const char *const TEXT4[] = { "Off", "Low", "Standard", "High" };
static const char *const GRAINS[] = { "Film default", "Off", "Low", "Standard", "High" };
static const char *const GTYPE[] = { "Lumix", "Rough" };
static void grain_changed(item *it) { (void)it; feat_grain_changed(); }
static const item it_looks[] = {
 {"Looks", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Strength", IT_INT, 0, IC_TUNE, &cfg.look_strength, 0,0, 0,100,10,"%", look_changed, 0, "Film: blends its 3D LUT toward neutral (0) / full film (100). Other looks: camera curve to look", 0},
 {"Film variant", IT_INT, 0, IC_LAYERS, &cfg.film_var, 0,0, 0,4,1,0, variant_changed, 0, "Other scans of the same stock in the film LUT collection", inf_variant},
 {"Film WB", IT_TOGGLE, 0, IC_WB_SUNNY, &film_wb_on, 0,0, 0,0,0,0, engine_changed, 0, "Apply each film's characteristic white balance shift (warmth / tint) before the LUT so Auto WB does not cancel it", 0},
 {"WB warmth", IT_INT, 0, IC_THERMOSTAT, &wb_shift_ab, 0,0, -12,12,1,0, engine_changed, 0, "Amber (+) or blue (-) white balance shift before the film LUT. Peek (DISP.) to tune live", 0},
 {"WB tint", IT_INT, 0, IC_TUNE, &wb_shift_gm, 0,0, -12,12,1,0, engine_changed, 0, "Green (+) or magenta (-) white balance shift before the film LUT", 0},
 {"Tone tuner", IT_SUB, FL_NEW, IC_SHOW_CHART, 0, 0,0, 0,0,0,0, 0, &pg_tone, "Contrast, shadows, highlights and levels on any style", 0},
 {"Colour mixer", IT_SUB, FL_NEW, IC_PALETTE, 0, 0,0, 0,0,0,0, 0, &pg_mix, "Saturation and hue for eight colour bands", 0},
 {"Grain and texture", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Grain (photos)", IT_CHOICE, FL_EXP, IC_TEXTURE, &cfg.grain, GRAINS, 5, 0,0,0,0, grain_changed, 0, 0, 0},   /* without NOVA's help text: it describes the GX80's computation */
 {"Grain type", IT_CHOICE, FL_EXP, IC_TEXTURE, &cfg.grain_type, GTYPE, 2, 0,0,0,0, grain_changed, 0, 0, 0},
 {"Texture (video / live)", IT_CHOICE, FL_EXP, IC_SCIENCE, &cfg.texture, TEXT4, 4, 0,0,0,0, engine_changed, 0, "Not film grain: less noise reduction, more detail, so the sensor's own noise shows (stronger at high ISO). Subtle on the LCD: judge it on the file", 0},
 {"Options", IT_HEADER, 0, -1, 0,0,0,0,0,0,0,0,0,0,0},
 {"Look colour", IT_TOGGLE, FL_EXP, IC_GRADIENT, &cfg.look_colour, 0,0, 0,0,0,0, look_changed, 0, "Also apply the look's colour response, not only its tone", 0},
};
static const page pg_looks = {"Looks", IC_FILTER_VINTAGE, (item *)it_looks, sizeof it_looks / sizeof *it_looks, 0};
/* Tools: rows of pages.c */
static void act_reset(item *it) { (void)it; feat_reset_all(); menu_toast(tr("NOVA settings reset"), 1600); }
static const char *inf_cfg(item *it) { (void)it; return feat_cfg_state(); }
static const item it_tools[] = {
 {"NOVA settings", IT_INFO, FL_LIVE, IC_SAVE, 0, 0,0, 0,0,0,0, 0, 0, "Saved automatically to NOVA.CFG on the card (shortly after a change, once the menu is closed) and read at start-up", inf_cfg},
 {"Reset NOVA settings", IT_ACTION, FL_DANGER, IC_RESTART_ALT, 0, 0,0, 0,0,0,0, act_reset, 0, "Every NOVA setting back to its default and switched off; deletes NOVA.CFG", 0},
};
static const char *inf_ver(item *it) { (void)it; return "LX100 II 12"; }
static const char *inf_fw(item *it) { (void)it; return "1.1 + loader v9"; }
static const char *inf_shots(item *it) { (void)it; static char b[16]; fmt_int(b, (int)lx_shots()); return b; }
static const item it_about[] = {
 {"NOVA", IT_INFO, 0, IC_AUTO_AWESOME, 0, 0,0, 0,0,0,0, 0, 0, "Runs from the SD card, in RAM only. Battery out = gone.", inf_ver},
 {"Firmware", IT_INFO, 0, IC_MEMORY, 0, 0,0, 0,0,0,0, 0, 0, 0, inf_fw},
 {"Shutter count", IT_INFO, 0, IC_PHOTO_CAMERA, 0, 0,0, 0,0,0,0, 0, 0, "Releases counted by the camera since it was made", inf_shots},
};
static const page pg_video = {"Video", IC_VIDEOCAM, (item *)it_video, sizeof it_video / sizeof *it_video, 0};
static const page pg_over = {"Overlays", IC_GRID_ON, (item *)it_over, 3, 0};
static const page pg_disp = {"Interface", IC_MONITOR, (item *)it_disp, sizeof it_disp / sizeof *it_disp, 0}, pg_about = {"About", IC_INFO, (item *)it_about, sizeof it_about / sizeof *it_about, 0};
static const page pg_tools = {"Tools", IC_BUILD, (item *)it_tools, 2, 0};
static const page *const TABS[] = {&pg_looks, &pg_video, &pg_expo, &pg_focus, &pg_over, &pg_disp, &pg_tools, &pg_about};

/* ---- rendu ---- */
void lx_ui_apply(void) { accent_changed(0); i18n_tick(); pages_lang_names(); cfg.rec_limit_off = lx_limit(cfg.rec_limit_off); if (!lx_sscan(cfg.sscan ? cfg.sscan_hz : 0)) cfg.sscan = 0; if (!lx_alc(cfg.alc_off)) cfg.alc_off = 0; lx_luts_names(); feat_apply_look();
    if (cfg.g9_boot || !(cfg.g9_night_lcd | cfg.g9_night_evf)) night_apply();
    if (cfg.g9_boot || !ae_set()) ae_apply();
    if (cfg.g9_boot || !fn_set()) fn_apply(); }   /* at start-up only if asked for; reset: off */
void lx_ui_init(void) { g_init(lx_band); feat_defaults(); accent_changed(0); menu_init(TABS, 8); can_lease(1); pages_lang_names(); }
/* at each opening: loads the wanted language if it is still missing (card absent or busy last time) */
void lx_ui_open(void) { menu_open(); if (i18n_lang() != i18n_wanted()) { i18n_init(); pages_lang_names(); } }
static u8 touched[SCR_H];                    /* lines changed, not copied yet */
static volatile u8 see;                      /* peek: a 0 pixel lets live view through; in the menu it is black */
void lx_ui_render(u32 now)
{
    int l = i18n_lang(); i18n_tick(); if (i18n_lang() != l) pages_lang_names();
    menu_tick(now);
    int c = menu_compact(), turn = c != see; if (c) see = 1;
    for (int y0 = 0; y0 < SCR_H; y0 += BAND_H) {
        g_band(lx_band, y0, BAND_H); menu_draw();
        const u32 *s = lx_band;
        for (int y = y0; y < y0 + BAND_H; y++) { u32 *d = lx_frame[y], diff = 0;
            for (int x = 0; x < SCR_W; x += 4, s += 4, d += 3) {
                u32 b = s[1] & 0xffffff, c = s[2] & 0xffffff, p = (s[0] & 0xffffff) | b << 24, q = b >> 8 | c << 16, r = c >> 16 | s[3] << 8;
                diff |= (p ^ d[0]) | (q ^ d[1]) | (r ^ d[2]); d[0] = p; d[1] = q; d[2] = r; }
            if (diff) touched[y] = 1; } }
    see = (u8)c; if (turn) p_memset(touched, 1, sizeof touched);      /* same value, other meaning: copy everything */
}
static u32 px(const u8 *s) { return s[0] | s[1] << 8 | s[2] << 16; }
static u32 mix(u32 a, u32 b, u32 w)          /* w/256 of b */
{
    return (((a & 0xff00ff) * (256 - w) + (b & 0xff00ff) * w) >> 8 & 0xff00ff) | (((a & 0xff00) * (256 - w) + (b & 0xff00) * w) >> 8 & 0xff00);
}
/* The buffer's 864 pixels cover a 3:2 screen (pixels narrower than high): 720 -> 864, i.e. 5 -> 6, linear. */
static u32 osd(u32 p) { return p || !see ? p << 8 | 0xff : 0; }
static u32 at(const u8 *s, const u8 *t, u32 w) { u32 a = px(s); if (!w) return a; u32 b = px(t); return a == b ? a : mix(a, b, w); }
/* viewfinder: 720x480 -> 1080x720, i.e. 2 -> 3, linear both ways, black bars of 100 pixels */
static void blit_evf(u32 *a, u32 *b, int changed)
{
    static const u8 W[3] = { 0, 171, 85 };
    for (int y = 0; y < EVF_H; y++, a += LX_STRIDE, b += LX_STRIDE) {
        int k = y % 3, r0 = y / 3 * 2 + k / 2, r1 = k && r0 < SCR_H - 1 ? r0 + 1 : r0;
        if (changed && !touched[r0] && !touched[r1]) continue;
        for (int x = 0; x < 100; x++) a[x] = b[x] = a[1180 + x] = b[1180 + x] = osd(0);
        const u8 *s = (const u8 *)lx_frame[r0], *t = (const u8 *)lx_frame[r1]; u32 *d = a + 100, *e = b + 100, l = at(s, t, W[k]);
        for (int x = 0; x < SCR_W; x += 2, s += 6, t += 6, d += 3, e += 3) {
            u32 m = at(s + 3, t + 3, W[k]), n = x < SCR_W - 2 ? at(s + 6, t + 6, W[k]) : m;
            d[0] = e[0] = osd(l); d[1] = e[1] = osd(l == m ? l : mix(l, m, 171)); d[2] = e[2] = osd(m == n ? m : mix(m, n, 85)); l = n; }
    }
    if (changed) p_memset(touched, 0, sizeof touched);
}
void lx_ui_blit(u32 *a, u32 *b, uptr flags)
{
    int changed = flags & BLIT_CHANGED;
    if (flags & BLIT_EVF) { blit_evf(a, b, changed); return; }
    static const u8 W[6] = { 0, 213, 171, 128, 85, 43 };     /* position k*5/6, weight of the right-hand pixel */
    for (int y = 0; y < LX_H; y++, a += LX_STRIDE, b += LX_STRIDE) {
        if (changed) { if (!touched[y]) continue; touched[y] = 0; }
        const u8 *s = (const u8 *)lx_frame[y], *end = s + SCR_W * 3; u32 *d = a, *e = b;
        for (u32 l = px(s); s < end; d += 6, e += 6) {
            d[0] = e[0] = osd(l);
            for (int k = 1; k < 6; k++) { s += 3; u32 r = s < end ? px(s) : l; d[k] = e[k] = osd(l == r ? l : mix(l, r, W[k])); l = r; } }
    }
}

/* ---- frame guides (proportions and rules of feat.c / ovl.c) ----
 * The camera leaves everything transparent at 0: our pixels go there, never over its icons or its grid. Alphas
 * chosen outside those seen in its display, so that ours can be recognised and erased. */
#define G_LINE 0xFFFFFFFDu
static const u8 DIM_A[6] = { 0, 53, 101, 155, 205, 254 };
#define G_RED 0xEB2828FDu
u32 lx_guides_on(void) { return cfg.guides | (cfg.guides ? cfg.guide_dim << 4 : 0) | cfg.safe << 8 | (cfg.rec_frame2 && lx_recording() ? 0x400 : 0) | (lx_chip_on() ? 0x800 : 0); }
static void put(u32 *d, int w, u32 c)
{
#ifdef __arm__                               /* uncached buffer: read in bursts of 8 words */
    for (; w >= 8; w -= 8, d += 8) { u32 t[8];
        __asm volatile("ldmia %1, {r4,r5,r6,r8,r9,r10,r12,lr}\n stmia %2, {r4,r5,r6,r8,r9,r10,r12,lr}" : "=m"(t) : "r"(d), "r"(t) : "r4", "r5", "r6", "r8", "r9", "r10", "r12", "lr", "memory");
        for (int i = 0; i < 8; i++) if (!t[i]) d[i] = c; }
#endif
    for (; w > 0; w--, d++) if (!*d) *d = c;
}
static void area(u32 *a, u32 *b, int x0, int y0, int x1, int y1, u32 c)
{
    for (int y = y0; y < y1; y++) { put(a + y * LX_STRIDE + x0, x1 - x0, c); if (b != a) put(b + y * LX_STRIDE + x0, x1 - x0, c); }
}
static int ours(u32 p);
/* The chip lives in lx_frame, free while the menu is closed: draft, then the version scaled to the output. */
#define CHIP ((u32 *)lx_frame + CHIP_W * CHIP_H)
static int chip_at = -1, chip_w, chip_h;     /* corner, in words within the buffer; -1 = not drawn */
void lx_chip_draw(int evf) { chip_w = evf ? CHIP_W * 3 / 2 : CHIP_W * 6 / 5; chip_h = evf ? CHIP_H * 3 / 2 : CHIP_H; chip_at = -1; lx_chip_render((u32 *)lx_frame, CHIP, chip_w, chip_h); }
void lx_chip_erase(u32 *a, u32 *b, uptr f)   /* only the words that are still exactly ours */
{
    (void)f; if (chip_at < 0) return;
    const u32 *s = CHIP; a += chip_at; b += chip_at; chip_at = -1;
    for (int y = 0; y < chip_h; y++, s += chip_w, a += LX_STRIDE, b += LX_STRIDE) for (int x = 0; x < chip_w; x++) if (s[x]) { if (a[x] == s[x]) a[x] = 0; if (b[x] == s[x]) b[x] = 0; }
}
static void chip_put(u32 *a, u32 *b, int evf)
{
    static const short AT[3][2] = { {272, 48}, {208, 120}, {208, 224} };   /* below the top icons, between the grid lines; then NOVA's places */
    int at = -1;
    for (int i = 0; i < 3 && at < 0; i++) {
        at = evf ? AT[i][1] * 3 / 2 * LX_STRIDE + 100 + AT[i][0] * 3 / 2 : AT[i][1] * LX_STRIDE + AT[i][0] * 6 / 5;
        const u32 *s = CHIP, *d = a + at;
        for (int y = 0; y < chip_h && at >= 0; y++, s += chip_w, d += LX_STRIDE) for (int x = 0; x < chip_w; x++) { u32 p = d[x]; if (p && p != s[x] && !ours(p)) { at = -1; break; } } }
    if (chip_at != at) lx_chip_erase(a, b, 0);
    if ((chip_at = at) < 0) return;          /* no room: the chip gives way */
    const u32 *s = CHIP; a += at; b += at;
    for (int y = 0; y < chip_h; y++, s += chip_w, a += LX_STRIDE, b += LX_STRIDE) for (int x = 0; x < chip_w; x++) if (s[x]) a[x] = b[x] = s[x];
}
void lx_guides_draw(u32 *a, u32 *b, uptr view)
{
    static const struct { short w, h; } G[9] = { {0,0}, {239,100}, {2,1}, {185,100}, {16,9}, {4,3}, {1,1}, {4,5}, {9,16} };
    const lx_view *v = (const lx_view *)view; int x0 = v->x, y0 = v->y, x1 = x0 + v->iw, y1 = y0 + v->ih;
    u32 on = lx_guides_on();
    if (on & 0x800) chip_put(a, b, v->w != LX_W);
    if (on & 0x400) { int tx = v->w == LX_W ? 5 : 6, ty = v->w == LX_W ? 4 : 6;      /* recording: screen outline, 4 px in NOVA's space */
        area(a, b, 0, 0, v->w, ty, G_RED); area(a, b, 0, v->h - ty, v->w, v->h, G_RED); area(a, b, 0, ty, tx, v->h - ty, G_RED); area(a, b, v->w - tx, ty, v->w, v->h - ty, G_RED); }
    int n = v->w == LX_W ? 5 : 1, m = v->w == LX_W ? 6 : 1;   /* true width = pixels * n / m (narrow pixels of the monitor) */
    u32 dim = cfg.guide_dim > 0 && cfg.guide_dim < 6 ? DIM_A[cfg.guide_dim] : 0;
    if (cfg.guides > 0 && cfg.guides < 9) {
        int gw = G[cfg.guides].w, gh = G[cfg.guides].h, h = v->iw * n * gh / (gw * m), w = v->ih * gw * m / (gh * n);
        if (h < v->ih - 2) { int t = y0 + (v->ih - h) / 2, u = t + h;
            area(a, b, x0, t, x1, t + 2, G_LINE); area(a, b, x0, u - 2, x1, u, G_LINE);
            if (dim) { area(a, b, x0, y0, x1, t, dim); area(a, b, x0, u, x1, y1, dim); }
        } else if (w < v->iw - 2) { int l = x0 + (v->iw - w) / 2, q = l + w;
            area(a, b, l, y0, l + 2, y1, G_LINE); area(a, b, q - 2, y0, q, y1, G_LINE);
            if (dim) { area(a, b, x0, y0, l, y1, dim); area(a, b, q, y0, x1, y1, dim); } }
    }
    if (cfg.safe == 1 || cfg.safe == 2) { int p = cfg.safe * 5, dx = v->iw * p / 100, dy = v->ih * p / 100;
        x0 += dx; x1 -= dx; y0 += dy; y1 -= dy;
        area(a, b, x0, y0, x1, y0 + 2, G_LINE); area(a, b, x0, y1 - 2, x1, y1, G_LINE); area(a, b, x0, y0, x0 + 2, y1, G_LINE); area(a, b, x1 - 2, y0, x1, y1, G_LINE); }
}
static int ours(u32 p) { if (p == G_LINE || p == G_RED) return 1; for (int i = 1; i < 6; i++) if (p == DIM_A[i]) return 1; return 0; }
void lx_guides_erase(u32 *a, u32 *b, uptr view)
{
    const lx_view *v = (const lx_view *)view; lx_chip_erase(a, b, 0);
    for (int y = 0; y < v->h; y++, a += LX_STRIDE, b += LX_STRIDE) for (int x = 0; x < v->w; x++) { if (ours(a[x])) a[x] = 0; if (b != a && ours(b[x])) b[x] = 0; }
}
