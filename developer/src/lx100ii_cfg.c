/* NOVA.CFG on the LX100 II: code, format and rules of feat.c, reduced to the settings this port has.
 * Keys of the other features are ignored when reading, like any unknown key. NOVA's task only. */
#include "lx100ii.h"
#include "feat.h"
#include "i18n.h"
#include "menu.h"

#define CFG_ITEMS(X) X(look,0,400) X(look_strength,0,100) X(look_colour,0,1) X(film_var,0,4) X(grain,0,4) X(grain_type,0,1) X(lut,0,MAXLUT) X(texture,0,3) \
    X(t_contrast,-50,50) X(t_shadows,-50,50) X(t_highlights,-50,50) X(t_black,0,30) X(t_white,0,30) X(t_mid,-50,50) \
    X(cm_s0,-100,100) X(cm_s1,-100,100) X(cm_s2,-100,100) X(cm_s3,-100,100) X(cm_s4,-100,100) X(cm_s5,-100,100) X(cm_s6,-100,100) X(cm_s7,-100,100) \
    X(cm_h0,-24,24) X(cm_h1,-24,24) X(cm_h2,-24,24) X(cm_h3,-24,24) X(cm_h4,-24,24) X(cm_h5,-24,24) X(cm_h6,-24,24) X(cm_h7,-24,24) \
    X(rec_limit_off,0,1) X(sscan,0,1) X(sscan_hz,2400,100000) X(guides,0,8) X(guide_dim,0,5) X(safe,0,2) X(hud,0,1) X(splash,0,3) X(rec_frame2,0,1) X(theme,0,3) X(open_combo,0,2) X(lang,0,NOVA_LANG_MAX) \
    X(alc_off,0,1) X(g9_isolo,0,13) X(g9_eo_multi,-6,6) X(g9_eo_centre,-6,6) X(g9_eo_spot,-6,6) X(g9_night_lcd,0,1) X(g9_night_lcdlv,1,5) X(g9_night_evf,0,1) X(g9_night_evflv,1,5) X(g9_night_luma,0,1) X(g9_boot,0,1) \
    X(g9_af_mag,0,3) X(g9_af_hold,0,1) X(g9_af_disp,0,2) X(g9_af_force,0,1) \
    X(g9_fna_btn,0,10) X(g9_fna_fn,0,27) X(g9_fnb_btn,0,10) X(g9_fnb_fn,0,27) X(g9_lock_cursor,0,1) X(g9_lock_dial,0,1) X(g9_lock_disp,0,1) X(g9_rec_wb,0,1)
#define EXTRA_ITEMS(X) X(touch_ctl, menu_touch_on, 0, 1, 1) X(film_wb, film_wb_on, 0, 1, 1) X(wb_ab, wb_shift_ab, -12, 12, 0) X(wb_gm, wb_shift_gm, -12, 12, 0)
static config cfg_def;                                    /* the defaults, for out-of-range values */
void feat_defaults(void)
{
    p_memset(&cfg, 0, sizeof cfg); cfg.grain = 1 /* NOVA: 0, each film's own grain; off here until it is asked for */; cfg.guide_dim = 2; cfg.hud = 1; cfg.splash = 3; cfg.g9_night_lcdlv = cfg.g9_night_evflv = 3; cfg.g9_night_luma = cfg.g9_lock_cursor = cfg.g9_lock_dial = 1; cfg.look_strength = 100; cfg.sscan_hz = 5000; cfg.look_colour = 1; lx_luts_reset();
    p_memcpy(&cfg_def, &cfg, sizeof cfg);
#define X(k, var, lo, hi, def) var = def;
    EXTRA_ITEMS(X)
#undef X
}
char nova_scratch[NOVA_SCRATCH] __attribute__((aligned(4)));
static const char CFG_PATH[] = "a:\\NOVA.CFG", NEW_PATH[] = "a:\\NOVA.NEW";
static const char CFG_HEAD[] = "# NOVA settings v2: written by NOVA automatically. One key per line; unknown keys are ignored; delete the file for defaults.\n";
static u32 fnv(const char *b, int n) { u32 h = 0x811c9dc5u; for (int i = 0; i < n; i++) h = (h ^ (u8)b[i]) * 0x01000193u; return h; }
static char *put_kv(char *p, const char *k, int v) { p = s_cat(p, k); *p++ = '='; p += fmt_int(p, v); *p++ = '\n'; *p = 0; return p; }
static int cfg_serialize(char *buf)
{
    char *p = buf; *p = 0; p = s_cat(p, CFG_HEAD);
#define X(n, lo, hi) p = put_kv(p, #n, cfg.n);
    CFG_ITEMS(X)
#undef X
#define X(k, var, lo, hi, def) p = put_kv(p, #k, var);
    EXTRA_ITEMS(X)
#undef X
    p = lx_luts_save(p);
    p = s_cat(p, "end\n");
    return (int)(p - buf);
}
static int file_hash(const char *path, u32 *h, int *len)                /* streamed: no second buffer */
{
    char b[128]; if (p_fopen(path)) return -1; u32 x = 0x811c9dc5u; int n = 0, k;
    while ((k = p_fread(b, sizeof b)) > 0) { for (int i = 0; i < k; i++) x = (x ^ (u8)b[i]) * 0x01000193u; n += k; if (k < (int)sizeof b) break; }
    p_fclose(); *h = x; *len = n; return 0;
}
static int write_verified(const char *path, const char *buf, int n)
{
    if (p_file_write(path, buf, (u32)n) != n) return -1;
    u32 h; int len; return file_hash(path, &h, &len) == 0 && len == n && h == fnv(buf, n) ? 0 : -2;
}
volatile u32 cfg_stats[6];                                              /* writes, write failures, skipped (equal), deferred (unsafe), loads ok, loads rejected */
static u32 as_seen, as_written, as_change_t, as_check_t, as_key_t; static int as_init, as_force;
static u32 as_fail_t;                                                   /* failed write (card full, protected): next try a minute later, not every 500 ms */
static int cfg_write_now(void)
{
    char *buf = nova_scratch; int n = cfg_serialize(buf); u32 h = fnv(buf, n);
    int r = write_verified(NEW_PATH, buf, n);                            /* 1. the new text next to the old file */
    if (r == 0) r = write_verified(CFG_PATH, buf, n);                    /* 2. the file itself */
    if (r == 0) { p_file_remove(NEW_PATH); as_written = h; as_fail_t = 0; cfg_stats[0]++; return 0; }   /* 3. */
    cfg_stats[1]++; as_fail_t = p_ticks() | 1; return r;
}
static int cfg_write_safe_now(int open)
{
    if (open) return 0;                          /* b26: no card writes while a NOVA menu is open; saved at once when it closes */
    if (lx_recording() || lx_ui_app() != 1 || !nova_fs_ok()) return 0;
    if (as_fail_t && p_ticks() - as_fail_t < 60000) return 0;
    if (as_key_t && p_ticks() - as_key_t < 4000) return 0;
    return 1;
}
void feat_autosave_tick(u32 now, int open)
{
    if (nova_raw_keys() & 0x03) as_key_t = now ? now : 1;               /* half / full press: the camera may write a file now */
    { static int was_open; if (was_open && !open) { as_force = 1; as_change_t = 0; } was_open = open; }   /* b23: menu closed -> save now if anything changed */
    if (!nova_running() || now - as_check_t < 500) return;
    as_check_t = now;
    int n = cfg_serialize(nova_scratch); u32 h = fnv(nova_scratch, n);
    if (!as_init) { as_init = 1; as_seen = as_written = h; return; }      /* the state right after start-up counts as saved */
    if (h != as_seen) { as_seen = h; as_change_t = now; }
    if (h == as_written) { as_force = 0; return; }
    if (!as_force && now - as_change_t < 2000) return;                   /* debounce: 2 s after the last change */
    if (!cfg_write_safe_now(open)) { cfg_stats[3]++; return; }
    as_force = 0; cfg_write_now();
}
const char *feat_cfg_state(void)
{
    if (!as_init) return tr("Not loaded yet");
    if (as_seen != as_written) return tr("Saving after the menu closes");
    return cfg_stats[0] ? tr("Saved") : tr("Up to date");
}
static int keyeq(const char *a, const char *b, int n) { for (int i = 0; i < n; i++) if (a[i] != b[i]) return 0; return b[n] == 0; }
static int cfg_valid(const char *buf, int n)                            /* v2: header and the closing "end" line; older files: accepted as they are */
{
    int v2 = n > 18 && buf[0] == '#' && buf[2] == 'N' && buf[3] == 'O' && buf[4] == 'V' && buf[5] == 'A' && buf[16] == 'v' && buf[17] == '2';
    if (!v2) return n > 0 && buf[0] != '#';
    return n >= 4 && buf[n - 4] == 'e' && buf[n - 3] == 'n' && buf[n - 2] == 'd' && buf[n - 1] == '\n' && (n == 4 || buf[n - 5] == '\n');
}
static void cfg_parse(char *buf)
{
    char lutname[24]; lutname[0] = 0;
    for (char *l = buf; *l;) {
        char *e = l; while (*e && *e != '=' && *e != '\n') e++;
        if (*e == '=' && *l != '#') { int v = 0, neg = 0, digits = 0; char *q = e + 1; if (*q == '-') { neg = 1; q++; } while (*q >= '0' && *q <= '9') { v = v * 10 + (*q++ - '0'); digits++; } if (neg) v = -v;
            int kl = (int)(e - l), bad = !digits || (*q && *q != '\n' && *q != '\r');
#define X(nm, lo, hi) if (keyeq(l, #nm, kl)) cfg.nm = (bad || v < (lo) || v > (hi)) ? cfg_def.nm : v;
            CFG_ITEMS(X)
#undef X
#define X(k, var, lo, hi, def) if (keyeq(l, #k, kl)) var = (bad || v < (lo) || v > (hi)) ? (def) : v;
            EXTRA_ITEMS(X)
#undef X
            if (keyeq(l, "lutname", kl)) { int k = 0; for (const char *r = e + 1; *r && *r != '\n' && *r != '\r' && k < 19; r++) lutname[k++] = *r; lutname[k] = 0; }
            if (kl > 8 && keyeq(l, "lutbase.", 8)) lx_luts_base_line(l + 8, kl - 8, v);
        }
        while (*l && *l != '\n') l++; if (*l) l++;
    }
    lx_luts_named(lutname);
}
int cfg_load_result;                                                     /* 1 NOVA.CFG, 2 NOVA.NEW, 0 no file, -1 damaged (defaults) */
void feat_load(void)
{
    char *buf = nova_scratch; cfg_load_result = 0;
    for (int k = 0; k < 2; k++) {
        int n = p_file_read(k ? NEW_PATH : CFG_PATH, buf, NOVA_SCRATCH - 1);
        if (n <= 0) continue;
        if (n >= NOVA_SCRATCH - 1 || !cfg_valid(buf, n)) { cfg_load_result = -1; cfg_stats[5]++; continue; }
        buf[n] = 0; cfg_parse(buf); cfg_load_result = k + 1; cfg_stats[4]++; return;
    }
}
/* "Reset NOVA settings": everything back to the defaults and switched off, the file removed (the next change writes a new one) */
void feat_reset_all(void)
{
    p_file_remove(CFG_PATH); p_file_remove(NEW_PATH);
    feat_defaults(); lx_ui_apply();
    as_seen = as_written = fnv(nova_scratch, cfg_serialize(nova_scratch)); as_force = 0;
    if (!nova_fs_ok()) as_written = ~as_seen;                            /* file not deleted: the defaults will replace it */
}
