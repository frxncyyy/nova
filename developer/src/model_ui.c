/* model_ui.c -- per-model menu policy (owner rule, 12 Dec 2026): on a model where a feature does not work, its row is
 * hidden (FL_MHIDE, confirmed incompatible only); where it is ported but not yet verified on that model's hardware, the row carries an "UNTESTED" tag
 * (FL_UNTESTED); where it can be ported but is not yet, the row is greyed with "SOON" (FL_RESEARCH). The menu tables stay shared by every model: the flags are set once at menu start, by label. */
#include "menu.h"

#ifdef NOVA_G80
static const char *const HIDE[] = {                                        /* confirmed incompatible only (owner rule) */
    "Cinelike D / V in Photo Style",                                          /* the G80 has Cinelike D / V built in; NOVA's pointer rewrite range covers G80 firmware data */
};
static const char *const SOON[] = {                                        /* portable, not ported yet: greyed, "Not available yet" */
    "4K 24p", "Open gate", "Ultraviolet",                                     /* sensor readout tables not found on G80 yet */
    "4K bitrate (experimental)",                                              /* encoder tables: off on G80 until verified (risky even on GX80) */
    "Camera menu theme",                                                      /* theme2 tables / layout sites not ported yet */
    "Save / restore camera settings",                                         /* settings block layout (saved to flash) not mapped */
    "Check file", "Delete file",                                              /* act on the saved settings file: need Save / restore first */
};
static const char *const UNTESTED[] = {                                    /* 14 Dec 2026 HW-verified and removed: Tone tuner, Colour mixer, WB warmth, WB tint, Red frame while recording, NOVA Fn, Lock rows (Operation lock), Night mode, AF point scope, Film WB, Apply instantly, L.Monochrome D, WB / style while recording, Exposure comp. in M; 15 Dec: USB webcam (1080p30), Webcam: camera HUD (rear-screen OSD) */
    "Min. shutter speed", "ISO Auto max. (video)", "Exposure offset adjust",
    "Hue per colour", "Look colour",
    "Texture (video / live)", "Auto level control off",                   /* 17 Dec: Synchro Scan verified (1/30..1/800, presets) */
    
    "Frame guide", "Safe area", "Screenshot",
};
#define N_HIDE (sizeof HIDE / sizeof HIDE[0])
#define N_SOON (sizeof SOON / sizeof SOON[0])
#define N_UNTESTED (sizeof UNTESTED / sizeof UNTESTED[0])
#else
static const char *const HIDE[1] = { 0 }, *const UNTESTED[1] = { 0 }, *const SOON[1] = { 0 };
#define N_HIDE 0u
#define N_SOON 0u
#define N_UNTESTED 0u
#endif

static int eq(const char *a, const char *b) { if (!a || !b) return 0; while (*a && *a == *b) { a++; b++; } return *a == *b; }
static int in(const char *l, const char *const *t, unsigned n) { for (unsigned i = 0; i < n; i++) if (eq(l, t[i])) return 1; return 0; }

static void walk(const page *p, int depth)
{
    if (!p || depth > 6) return;
    for (int i = 0; i < p->n; i++) {
        item *it = &p->items[i];
        if (it->type != IT_HEADER) {
            if (in(it->label, HIDE, N_HIDE)) it->flags |= FL_MHIDE;
            else if (in(it->label, SOON, N_SOON)) it->flags |= FL_RESEARCH;
            else if (in(it->label, UNTESTED, N_UNTESTED)) it->flags |= FL_UNTESTED;
        }
        if (it->type == IT_SUB && it->sub && !(it->flags & FL_MHIDE)) walk(it->sub, depth + 1);
    }
}
void model_ui_apply(const page *const *tabs, int n) { if (!N_HIDE && !N_UNTESTED && !N_SOON) return; for (int i = 0; i < n; i++) walk(tabs[i], 0); }
