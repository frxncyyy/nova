/* LX100 II: entry of the second stage (NOVA2.BIN, loaded by NOVA_STAGE2.BIN), menu task and hooks.
 *
 * Who does what:
 *   key task        on_keys  : debouncing, edges, queue. No drawing, no calls.
 *   GUI task        on_swap  : copies the finished picture onto the one the UI is about to show. No menu work.
 *   our task        lx_task  : the whole menu and all drawing, on its own stack, at low priority.
 * If lx_task hangs, its heartbeat stops and on_swap becomes transparent again: the camera's UI stays usable.
 *
 * Kill switch: AF/AE LOCK held for 3 s, or a non-zero word written at +1C of the status. Final until the next start.
 *
 * Key ownership (filter at site 0x83FCDA60): while the menu is shown, the navigation keys
 * belong to NOVA. The raw mask 0x06171D54 is REWRITTEN without its reserved bits
 * BEFORE the original call 0x83FCD002: the firmware's edge machine never sees
 * these keys (only "released"), so no false edge and no stuck key; the debounce
 * counters live outside the block and are not touched. The shutter button (bits 0/1) always
 * passes. A key the camera has already seen is not masked before its release (symmetry
 * rule); when the menu closes, a held key stays masked until its release or a
 * ceiling. Kill, stopped heartbeat (>1.5 s) or ceiling (5 s): everything is given back at once;
 * the hook decides this without depending on the task.
 *
 * Status 0x84BCF200 (0xE0 bytes, after PERSIST/TOGGLE 0x84BCF000 and STAGE2 0x84BCF100): struct status below.
 * code: 0 hooks installed; 1/2/3 swap: bl, signature, read-back; 4/5/6 keys: same;
 *       8/9 layers, 10/11 touch, 12/13 films: site or signature, read-back; 7 acre_tsk refused (value at +18); 99 installation started, not finished */
#include "lx100ii.h"
#include "menu.h"
#include "feat.h"
#include "lut3d.h"
#include "i18n.h"
extern int i18n_last_error, cfg_load_result; extern volatile u32 cfg_stats[6];

#define R32(a) (*(volatile u32 *)(a))
#define R16(a) (*(volatile u16 *)(a))
#define R8(a) (*(volatile u8 *)(a))
#define TICKS 0x05E74160u                   /* compteur systeme, 1 ms (deduit) */
#define KEY_MASK 0x06171D54u
#define LCD_REC (0x07FEC898u + 0x2C)
#define OSD_DESC 0x097BF800u
#define FN_PEND 0x05E657B0u                 /* deferred Fn press, read again by the UI loop; key at FN_PEND_KEY */
#define FN_PEND_KEY 0x05E65720u
#define FN_SITE 0x840E5294u
#define SC_SITE 0x84117CE0u
#define SWAP_SITE 0x847942A0u
#define SWAP_WORD 0xF9C5F00Cu               /* bl 0x847A062E */
#define KEY_SITE 0x83FCDA60u
#define KEY_WORD 0xFACFF7FFu                /* bl 0x83FCD002 */
#define VIS_SITE 0x84021094u                /* only call of the routine that applies layer visibility */
#define VIS_WORD 0xFB65F7F1u                /* bl 0x84012762 */
/* 29:59 limit: wrapper 0x841836DE `push {r4,lr} ; bl test ; cmp r0,#1 ...`, called only by the video engine (3 times) */
#define LIM_SITE 0x841836E0u
#define LIM_WORD 0xFCCBF657u                /* bl 0x83FDB07A */
#define LIM_OFF 0xBD102000u                 /* movs r0,#0 ; pop {r4,pc} */
/* Synchro Scan: Tv -> sensor lines for live view and video. Photos have their own calls (0x84161C20..0x84162D3A) */
#define TV_SITE 0x84042E4Cu
#define TV_WORD 0xFEFEF7FFu                 /* bl 0x84042C4C */
#define tv_lines ((u32 (*)(int, const u16 *))(0x84042C4C | 1))     /* (Tv x 256, timing: +8 frames +C margin +12 step) */
#define ns_lines ((u32 (*)(u32, const u16 *))(0x84042BCE | 1))
#define EXP_MODE (*(volatile u8 *)0x062CDC80u)         /* 0x0B P, 0x10 A, 0x11 S, 0x12 M: same codes as the GX80 */
#define SET_TV (*(volatile i16 *)0x05EFEBDEu)          /* selected speed, the one S and M use in video */
/* photo grain: entry of 0x8403E020 (r0 = copy of the effect settings on the stack, r1 = the photo's effect). The live view
 * record (0x840525C8) only changes the live picture: tried on the camera */
#define EC_SITE 0x83FAC140u                 /* exposure compensation (structure, i16 *bv, ec, cfg) */
#define EC_WORD 0x460CB510u                 /* push {r4,lr} ; mov r4,r1 */
#define GR_SITE 0x8403E020u
#define GR_WORD 0x460BB570u                 /* push {r4-r6,lr} ; mov r3,r1 */
#define TOUCH_SITE 0x83F20F5Cu              /* only call of the touch reader, just before the message goes to the UI if r0 != 0 */
#define TOUCH_WORD 0xFF1CF287u              /* bl 0x841A8D98 */
#define TOUCH_REC ((volatile const u16 *)0x06151288u)   /* x 0..639, y 0..479, ., ., etat : 1 appui, 3 tenu, 2 relache */
#define CAM_LANG (*(volatile u8 *)0x07E9E5A8u)         /* pose par 0x848A0B6E, rendu par 0x848A0B8A */
#define OVERLAY R32(0x05E82124u + 0x1CC)    /* LCD, word of the overlay layer: bit 0 = shown */
/* display state kept by the firmware: output, picture and its position including the blanking
 * margins (32 and 1), mask of the requested layers (bit 7 on, bit 0 live view: 0 in the menu and in playback) */
#define OUT_SIZE R32(0x05E82124u + 0x2E0)   /* 0x036001E0 monitor, 0x050002D0 viewfinder */
#define IMG_SIZE R32(0x05E82124u + 0x244)
#define IMG_X R32(0x05E82124u + 0x248)
#define IMG_Y R32(0x05E82124u + 0x24C)
#define LAYERS (*(volatile u8 *)0x05E63E4Cu)
/* films. SEC: upload of the 3D LUT section (r0), for both units of the image engine. WB: the gains, just before
 * they go to the hardware; a 4-instruction function that wb_wrap replaces completely */
#define SEC_SITE 0x840234F4u
#define SEC_WORD 0xB088B510u                /* push {r4,lr} ; sub sp,#0x20 */
#define WB_SITE 0x8413FC6Cu
#define WB_WORD 0xF013B510u                 /* push {r4,lr} ; bl 0x841530B4 (debut) */
#define CURVES 0x8446B716u                  /* original curves, then ROWS, then FAMS: 4644 bytes checked */
#define ROWS 0x8446BD7Cu                    /* rows of 0x18: number, 4 curves, ev */
#define FAMS 0x8446C304u                    /* colour families of LX_FAMILY bytes */
#define RECOMPUTE 0x062CEE00u               /* request to recompute the style, cleared by the firmware at the next frame */
#define LOW(a) ((a) & 0x7FFFFFFFu)
#define cache_clean ((void (*)(u32, u32))0x842D0340)     /* ARM */
#define cache_icache ((void (*)(void))0x842D0568)        /* ARM */
#define egl_wait_client ((int (*)(void))(0x847A2B1E | 1))
#define vis_build ((void (*)(u32, u32, u32))(0x84020FC6 | 1))    /* (output, mask, 1 = mask already cached) */
#define vis_lock ((void (*)(u32, u32 *))(0x84020F8C | 1))
#define vis_unlock ((void (*)(u32, u32 *))(0x840213F2 | 1))
#define acre_tsk ((int (*)(const T_CTSK *))(0x83F6B21C | 1))
#define dly_tsk ((int (*)(u32))(0x8413C670 | 1))
/* files: same functions as the boot loader (open, read, close); seek confirmed by disassembly */
typedef struct { u32 raw[8]; } fs_file;
#define fs_open ((int (*)(fs_file *, const char *, int, int))(0x8408C01C | 1))
#define fs_read ((int (*)(fs_file *, void *, u32))(0x8408C1DA | 1))
#define fs_close ((int (*)(fs_file *))(0x8408C1B0 | 1))
#define fs_seek ((long long (*)(fs_file *, int, long long, int))(0x8408C254 | 1))
/* writing: same calls as the firmware's own "write a file" function, 0x84172060 (open 1,1; write; close) */
#define fs_write ((int (*)(fs_file *, const void *, u32))(0x8408C218 | 1))
#define fs_remove ((int (*)(const char *))(0x8417221E | 1))
#define UI_APP R32(0x05E6096Cu)             /* firmware screen, 1 = shooting (GX80 0x01D6DBD4, GX9 0x05EC0B7C) */
#define FILMING (*(volatile u8 *)0x060965B9u)
/* same two bytes as the firmware's test 0x84125F6E: recording, 4K burst running */
#define RECORDING (FILMING || *(volatile u8 *)0x06096B1Eu)
#define CARD_STATE (*(volatile u8 *)0x05E651BEu)       /* 0 = no card, 2 = in place */
typedef struct { u32 tskatr, exinf; void (*task)(u32); u32 itskpri, stksz; void *stk; } T_CTSK;

enum { K_OPEN = 0x400 /* AF/AE LOCK: kill switch; in the queue, the "open" token */, K_NAV = K_UP | K_DOWN | K_LEFT | K_RIGHT | K_FN2 /* corbeille 0x80 */ | K_MENU };
enum { KILL_HOLD = 3000 / 10 /* scans of 10 ms */, BEAT_MAX = 1500, PRIO = 180, STACK = 0x4000, STACK_FILL = 0xEFEFEFEF, QN = 32 };
/* bits reserved for NOVA while the menu is shown: arrows 0x8..0x40, trash 0x80, Q.MENU 0x200,
 * AF/AE LOCK 0x400, DISP 0x800, MENU/SET 0x1000, Fn1 0x10000 (measured at 0x06171D54).
 * Never: shutter 0x1/0x2, LVF 0x100000, dials, nor any unidentified bit. */
#define K_OWNED   (K_UP | K_DOWN | K_LEFT | K_RIGHT | K_FN2 | 0x200u | K_OPEN | K_DISP2 | K_MENU | 0x10000u)
#define K_DISP2   0x800u
#define K_QMENU   0x200u                    /* stands in for the GX80's PLAY, which this camera keeps for itself here */
#define K_SH_HALF 0x1u                      /* shutter half-press (never masked); bit 0 on the camera, measured */
enum { CEIL_TICKS = 5000 /* ceiling when no release is seen: 5 s > the 3 s hold of the kill switch */ };

static volatile struct status {
    u32 magic, code;                        /* +00 "NMNU"  +04 */
    u32 swap_old, swap_new;                 /* +08 +0C word found / read back at the swap site */
    u32 key_old, key_new;                   /* +10 +14 same, key site */
    int task;                               /* +18 task number, or error if <= 0 */
    u32 kill;                               /* +1C 0 normal; 1 installing; 2 key held; other: over USB */
    u32 state;                              /* +20 0 task never ran, 1 waiting, 2 ready, 3 menu on screen */
    u32 beat, loops;                        /* +24 ticks of the last turn  +28 turns */
    u32 scans, mask;                        /* +2C scrutations  +30 dernier masque stable */
    u32 opens, keys, lost;                  /* +34 openings by the held key  +38 keys passed on  +3C queue full */
    u32 swaps, blits, other, refused;       /* +40 LCD swaps  +44 copies  +48 other surface  +4C buffers refused */
    u32 frames, ms, ms_max, blit_ms;        /* +50 frames  +54 duration  +58 max  +5C last copy to the buffers */
    int screen; u32 stack_free;             /* +60 menu_test_screen()  +64 stack bytes never touched */
    u32 shown, in_swap;                     /* +68 picture valid for on_swap  +6C on_swap running */
    u32 truth, sent;                        /* +70 +74 dernier masque vrai / transmis (passages frais) */
    u32 filters, heldc;                     /* +78 filtered passes  +7C keys held at a closing */
    u32 forced, latch;                      /* +80 liberations forcees (plafond/kill/battement)  +84 loquets actifs */
    u32 closeq;                             /* +88 half-press during the menu: closing requested */
    u32 vis, hidden, overlay;               /* +8C visibility passes  +90 of which layer hidden  +94 OVERLAY after our pass */
    u32 guides, gkey, out;                  /* +98 guide drawings  +9C key of the guides in place, 0 = none  +A0 OUT_SIZE */
    u32 limit;                              /* +A4 0 original limit, 1 lifted, 2 refused (unexpected bytes), 3 read-back */
    u32 touches, tlost, tlast;              /* +A8 touchers pris par NOVA  +AC perdus  +B0 dernier : etat<<28 | x<<12 | y */
    u32 fs_opens; int fs_last, lang_err;    /* +B4 file openings  +B8 last return of fs_open / fs_read  +BC i18n_last_error */
    u32 cfg_writes, cfg_fails, cfg_wait;    /* +C0 NOVA.CFG saved  +C4 failures  +C8 deferred (unsafe moment) */
    int cfg_load;                           /* +CC 1 NOVA.CFG read, 2 NOVA.NEW, 0 none, -1 damaged, -2 not read yet */
    u32 look;                               /* +D0 film<<8 | 1 LUT | 2 balance | 4 tables changees ; 0x80000000 tables inconnues */
    u32 secs[2], wbs;                       /* +D4 +D8 LUTs sent, units 0 and 1  +DC gains modified */
} *const S = (volatile struct status *)0x84BCF200;

#define BIG(s) __attribute__((section(s), aligned(8)))       /* undefined content at start, never cleared */
BIG(".big") u32 lx_band[SCR_W * BAND_H];
BIG(".frame") u32 lx_frame[SCR_H][ROW_WORDS];
BIG(".big") static u32 stack[STACK / 4];
static volatile u32 q[QN], q_head, q_tail;
static volatile u32 tq[QN], tq_head, tq_tail;        /* separate: touch comes from another task than the keys */
static u32 last, stable, armed, held;       /* key task only */
static u32 cen, seen, ct_prev, prev_menu;    /* filter: latches / seen by the camera / previous truth */
static u32 since_tick[17];                  /* tick at which a latch started, per bit position */

u32 p_ticks(void) { return R32(TICKS); }
int lx_cam_lang(void) { return CAM_LANG; }
__attribute__((used)) void __aeabi_memcpy(void *d, const void *src, u32 n) { p_memcpy(d, src, n); }      /* called by the compiler at -Oz */

int lx_ui_app(void) { return (int)UI_APP; }
int lx_recording(void) { return RECORDING; }
static volatile u32 raw_seen;               /* keys seen since the last call: a short shutter press counts */
u32 nova_raw_keys(void) { u32 m = raw_seen; raw_seen = 0; return m | S->mask; }
int nova_running(void) { return S->state >= 2 && !S->kill && S->cfg_load != -2; }

/* Card access, NOVA's task only: NOVA's rules (fw.c), neither during a recording or 2 s after it, nor without
 * a card or 4 s after it was inserted. The only writes: NOVA.CFG and NOVA.NEW (lx100ii_cfg.c). */
enum { FS_QUIET_MS = 2000, CARD_SETTLE_MS = 4000 };
static fs_file g_stream; static int g_stream_open;
u32 lx_card_events;
static u32 fs_rec_seen, fs_card_back; static int fs_rec_was, fs_card_was = 1;
__attribute__((noinline)) int nova_fs_ok(void)
{
    u32 now = p_ticks(); int rec = RECORDING, card = CARD_STATE != 0;
    if (rec || fs_rec_was) fs_rec_seen = now ? now : 1;
    fs_rec_was = rec;
    if (!card) { if (fs_card_was) g_stream_open = 0; fs_card_was = 0; return 0; }
    if (!fs_card_was) { fs_card_was = 1; fs_card_back = now ? now : 1; lx_card_events++; }
    if (fs_card_back && now - fs_card_back < CARD_SETTLE_MS) return 0;
    return !rec && (!fs_rec_seen || now - fs_rec_seen >= FS_QUIET_MS);
}
__attribute__((noinline)) void p_fclose(void) { if (g_stream_open) { fs_close(&g_stream); g_stream_open = 0; } }
int p_fopen(const char *path)
{
    if (!nova_fs_ok()) return -1;
    p_fclose(); S->fs_opens++; S->beat = p_ticks();
    int r = fs_open(&g_stream, path, 2, 0); S->fs_last = r; if (r) return -1;
    g_stream_open = 1; return 0;
}
/* The firmware only serves an address < 0x10000000 directly (0x83F8D1DA, 0x83F99662); it takes 0x84... for another
 * view of memory. So we read into our own buffer, through its low alias only; the high alias, dirtied by the clearing
 * at start-up, is cleaned first so that it is never written back over the data. */
static u8 fs_buf[4096] __attribute__((aligned(64)));
int p_fread(void *d, u32 n)
{
    u32 done = 0; int r = 0;
    if (!g_stream_open || !nova_fs_ok()) return -1;          /* a long read gives way to a recording */
    while (done < n) {
        u32 k = n - done < sizeof fs_buf ? n - done : sizeof fs_buf;
        S->beat = p_ticks(); cache_clean((u32)fs_buf, k);
        r = fs_read(&g_stream, (void *)LOW((u32)fs_buf), k); S->fs_last = r;
        if (r <= 0 || (u32)r > k) break;
        p_memcpy((u8 *)d + done, (const void *)LOW((u32)fs_buf), (u32)r); done += (u32)r;
        if ((u32)r < k) break;
    }
    S->beat = p_ticks();
    return done ? (int)done : r;
}
int p_file_read(const char *path, void *dst, u32 max) { if (p_fopen(path)) return -1; int n = p_fread(dst, max); p_fclose(); return n; }
__attribute__((noinline)) static int put(fs_file *f, u32 n) { return fs_write(f, (const void *)LOW((u32)fs_buf), n); }   /* a part : suivi par check_image.py */
int p_file_write(const char *path, const void *src, u32 len)
{
    fs_file f;
    if (len > sizeof fs_buf || !nova_fs_ok()) return -1;      /* NOVA.CFG fits into one block */
    cache_clean((u32)fs_buf, len); p_memcpy((void *)LOW((u32)fs_buf), src, len);      /* same address rule as p_fread */
    S->beat = p_ticks(); S->fs_opens++;
    int r = fs_open(&f, path, 1, 1); S->fs_last = r; if (r) return -1;
    int n = put(&f, len); S->fs_last = n; fs_close(&f); S->beat = p_ticks(); return n;
}
int p_file_remove(const char *path) { return nova_fs_ok() && fs_remove(path) == 0 ? 0 : -1; }
int p_fseek(u32 off) { return g_stream_open && fs_seek(&g_stream, 0, off, 0) == (long long)off ? 0 : -1; }
int p_fsize(void) { long long n = g_stream_open ? fs_seek(&g_stream, 0, 0, 2) : -1; return n < 0 || n > 0x7fffffff || p_fseek(0) ? -1 : (int)n; }

/* Key filter: decided in the hook, key task, fresh passes only.
 * The mask m was already debounced by key_scan (thresholds 2..5): it is trusted directly. */
static void censor_update(u32 m)
{
    u32 now = p_ticks();
    u32 menu = (S->state == 3 && !S->kill && now - S->beat <= BEAT_MAX);
    u32 owned = m & K_OWNED;
    u32 press = owned & ~ct_prev;
    u32 up = ct_prev & ~m;
    ct_prev = m;
    if (up) { cen &= ~up; seen &= ~up; }                 /* release: both latches drop */
    if (menu) {
        u32 start = press & ~(seen | cen);               /* fresh press during the menu: reserved for NOVA */
        if (start) { cen |= start;
            for (u32 b = start; b; b &= b - 1) since_tick[__builtin_ctz(b)] = now; }
        if (m & K_SH_HALF) S->closeq = 1;                /* half-press: close, the camera takes over */
    } else {
        seen |= owned & ~cen;                            /* outside the menu, the camera sees these keys */
        if (prev_menu && cen) { u32 c = cen; do S->heldc++; while ((c &= c - 1)); }   /* held at the closing */
        if (cen && (S->kill || now - S->beat > BEAT_MAX)) {   /* kill switch or silent task: give everything back */
            u32 c = cen; do S->forced++; while ((c &= c - 1)); cen = 0; seen = 0; }
    }
    prev_menu = menu;
    for (u32 b = cen; b; b &= b - 1) {                    /* ceiling: a key is never blocked for good */
        u32 i = __builtin_ctz(b);
        if (now - since_tick[i] > (u32)CEIL_TICKS) { cen &= ~(1u << i); S->forced++; }
    }
    S->latch = cen;
}

/* Status lamp (Start-up indicator, NOVA's feat.c): the firmware's indicator_set, id 1 = status lamp.
 * Same function as 0x0412c6de on the GX9 (checked by matching); the firmware caches the state at 0x05E6FD01 + id. */
#define ind_set ((int (*)(u32, u32))(0x840A5F48u | 1))
#define LED_NOW R8(0x05E6FD02u)
static int led_prev, led_phase; static u32 led_t0, led_last;
static void lx_led_ready(void)                             /* NOVA boot_led(NB_RUNNING) : 3 x (150 ms allumee, 150 ms eteinte), 800 ms allumee */
{
    if (!(cfg.splash == 1 || cfg.splash == 3)) return;
    led_prev = LED_NOW <= 5 ? LED_NOW : 0; led_phase = 3; led_t0 = led_last = p_ticks(); ind_set(1, 1);
}
static void lx_led_off(void) { if (led_phase) ind_set(1, (u32)led_prev); led_phase = 0; }
static void lx_led_tick(u32 now)
{
    if (!led_phase) return;
    if (now - led_last > 100) led_t0 += now - led_last - 30;       /* task held up (card): the rest waits, nothing is skipped */
    led_last = now;
    u32 t = now - led_t0, want = t >= 900 || t % 300 < 150 ? 1u : (u32)led_prev;
    if (t >= 1700) lx_led_off(); else if (LED_NOW != want) ind_set(1, want);       /* the camera also switches it off on its own (0x03FD726E) */
}

static volatile u8 fn_lock, sc_open, sc_rel; static volatile u32 sc_bit;     /* NOVA Fn, plus bas */
static volatile u32 pulse; static volatile u8 pulse_n;      /* simulated key, scans left */
/* Open NOVA with (NOVA's fw.c): the chosen key held for ~0.55 s; a short press is replayed to the camera for 8 scans */
static const u32 COMBO_KEY[3] = { K_MENU, K_DISP2, 0x10000u };
enum { HOLD_SCANS = 55, REPLAY_SCANS = 8 };
static u32 ck_hold, ck_fired, replay_bits, replay_scans;
/* r1 at the site = block, r2 = kind of message: only 0 is a fresh scan */
__attribute__((used)) void on_keys(u32 a, u32 b, u32 kind)
{
    (void)a; (void)b;
    u32 raw = R32(KEY_MASK), m = raw;
    u32 now = p_ticks(), ck = COMBO_KEY[cfg.open_combo > 2 ? 0 : cfg.open_combo];
    if (fn_lock && cfg.g9_lock_disp && ck == K_DISP2) ck = 0;   /* NOVA: the Operation lock comes first, a locked DISP opens nothing */
    int live = !S->kill && now - S->beat <= BEAT_MAX, menu = S->state == 3 && live;
    int reg = S->state >= 2 && live && !menu;                  /* silent task: the key stays with the camera */
    if (!kind) {
        if (raw & ck) {
            replay_scans = 0;                                  /* a pending replay lapses as soon as the key is held */
            if (reg) {
                ck_hold++;
                if (!ck_fired && ck_hold >= HOLD_SCANS) { ck_fired = 1; ck_hold = 0; S->opens++;
                    if (q_head - q_tail >= QN) S->lost++;
                    else { q[q_head % QN] = K_OPEN; NOVA_DMB(); q_head++; } }
            }
        } else {
            if (ck_hold && !ck_fired && reg) { replay_bits = ck; replay_scans = REPLAY_SCANS; }
            ck_hold = 0; ck_fired = 0;
        }
    }
    if ((reg || ck_fired) && (raw & ck)) m &= ~ck;             /* masked while held (and after the opening for as long as it lasts) */
    u32 c = cen; NOVA_DMB();
    if (!kind) {
        S->scans++; S->truth = raw;
        censor_update(m);
        c = cen; NOVA_DMB();
    }
    u32 out = m & ~c;                                   /* what the queue will see */
    if (c || out != raw) {                               /* fresh AND skipped passes: the queue never sees these bits */
        R32(KEY_MASK) = out;
        S->filters++;
    }
    if (fn_lock && !S->kill && S->state != 3) {             /* Operation lock: arrows, DISP, and the two dials of the block */
        u32 drop = (cfg.g9_lock_cursor ? K_UP | K_DOWN | K_LEFT | K_RIGHT : 0) | (cfg.g9_lock_disp ? K_DISP2 : 0);
        if (out & drop) R32(KEY_MASK) = out &= ~drop;
        if (cfg.g9_lock_dial) R16(KEY_MASK + 0x2E) = R16(KEY_MASK + 0x32) = 0; }
    if (!kind && sc_open && sc_bit && !sc_rel && !(m & sc_bit)) {      /* Hold: the release goes through the camera's deferred Fn press */
        sc_rel = 1; R8(FN_PEND_KEY) = sc_bit == 0x200u ? 0x16 : 0x15; NOVA_DMB(); R32(FN_PEND) = 1; }
    if (pulse_n && !S->kill) { R32(KEY_MASK) = out |= pulse; if (!kind) pulse_n--; }      /* the next scan rewrites the word: release */
    if (replay_scans && !S->kill) {
        if (menu) replay_scans = 0;
        else { R32(KEY_MASK) = out |= replay_bits; if (!kind) replay_scans--; }
    }
    S->sent = out; raw_seen |= raw;
    if (kind) return;
    if (m != last) { last = m; return; }                   /* two equal readings */
    u32 down = m & ~stable; stable = m; S->mask = m;
    if (!m) armed = 1;                                         /* nothing before a first release */
    if (!(m & K_OPEN)) held = 0; else if (armed && ++held == KILL_HOLD) S->kill = 2;
    if (!armed || S->kill || S->state < 2) return;
    for (u32 bit = 8; bit <= K_MENU; bit <<= 1) if (down & bit & (K_NAV | K_DISP2 | K_QMENU)) {
        if (q_head - q_tail >= QN) { S->lost++; continue; }
        q[q_head % QN] = bit == K_QMENU ? K_PLAY : bit; NOVA_DMB(); q_head++; S->keys++; }
}

/* r: new touch read by the firmware; returns what the camera may know of it. A finger put down before the menu opened
 * stays with the camera until its release; a finger put down in NOVA stays hidden from it until then, even if the menu closes */
__attribute__((used)) u32 on_touch(u32 r)
{
    static u32 cam, hold;
    if (!r) return r;
    u32 x = TOUCH_REC[0], y = TOUCH_REC[1], st = TOUCH_REC[4] & 3, down = st & 1;
    int mine = S->state == 3 && !S->kill && p_ticks() - S->beat <= BEAT_MAX;
    if (st == 1) cam = hold = 0;
    if (cam || (!mine && (!hold || S->kill))) { cam = down; return r; }
    hold = down;
    if (!mine) return 0;
    x += x >> 3; if (x > SCR_W - 1) x = SCR_W - 1; if (y > SCR_H - 1) y = SCR_H - 1;
    u32 n = tq_head - tq_tail; S->touches++; S->tlast = st << 28 | x << 12 | y;
    if (n >= (st == 3 ? QN - 8 : QN)) { if (st != 3) S->tlost++; return 0; }     /* drags leave room for the release */
    tq[tq_head % QN] = S->tlast; NOVA_DMB(); tq_head++;
    return 0;
}

static void to_buffers(void (*draw)(u32 *, u32 *, uptr), uptr arg)
{
    u32 *p[2]; int n = 0;
    for (u32 d = OSD_DESC; d <= OSD_DESC + 0x28; d += 0x28) {  /* three equal bases, 1280x720, uncached alias */
        u32 b = R32(d);
        if (b != R32(d + 4) || b != R32(d + 8) || R32(d + 12) != 0x384000 || R32(d + 16) != 0x1400 || b >> 28 != 1) { S->refused++; continue; }
        p[n++] = (u32 *)b; }
    if (n) draw(p[0], p[n - 1], arg);
    __asm volatile("dsb sy" ::: "memory");
}
static int evf(void) { u32 o = OUT_SIZE; S->out = o; return o == (EVF_W << 16 | EVF_H) ? BLIT_EVF : 0; }
static void clear(u32 *a, u32 *b, uptr f) { int w = f ? EVF_W : LX_W, h = f ? EVF_H : LX_H; for (int y = 0; y < h; y++, a += LX_STRIDE, b += LX_STRIDE) for (int x = 0; x < w; x++) a[x] = b[x] = 0; }
/* guides wanted now: 0 outside live view, without a setting or if the geometry read is not plausible */
static int in_view(lx_view *v)
{
    u32 z = IMG_SIZE, ox = IMG_X, oy = IMG_Y; int e = evf();
    *v = (lx_view){ e ? EVF_W : LX_W, e ? EVF_H : LX_H, (int)ox - 32, (int)oy - 1, (int)(z >> 16), (int)(z & 0xFFFF) };
    if (S->kill || (LAYERS & 0x81) != 0x81 || (!e && S->out != (LX_W << 16 | LX_H))) return 0;
    if (ox < 32 || ox > 1000 || oy < 1 || oy > 600 || v->iw < 200 || v->ih < 200 || v->x + v->iw > v->w || v->y + v->ih > v->h) return 0;
    return 1;
}
static u32 guide_key(lx_view *v)
{
    u32 on = lx_guides_on(), z = IMG_SIZE;
    return in_view(v) && on ? 0x80000000u | on << 20 | ((z ^ z >> 11 ^ IMG_X << 7 ^ IMG_Y << 13) & 0xFFFFF) : 0;
}

__attribute__((used)) void on_swap(u32 surface)
{
    u32 rec = R32(LCD_REC);
    if (!rec || R32(rec + 4) != surface) { S->other++; return; }
    S->swaps++;
    S->in_swap = 1; NOVA_DMB();
    if (S->shown && !S->kill && p_ticks() - S->beat < BEAT_MAX) { egl_wait_client(); to_buffers(lx_ui_blit, evf()); S->blits++; }
    else if (S->gkey && !S->shown && p_ticks() - S->beat < BEAT_MAX) { lx_view v;   /* same guides on the camera's new picture */
        if (guide_key(&v) == S->gkey) { egl_wait_client(); to_buffers(lx_guides_draw, (uptr)&v); S->guides++; } }
    NOVA_DMB(); S->in_swap = 0;
}
/* AF mark and level gauge: hardware layer above ours. v = the firmware's request, just before it is applied
 * (lock 0x13, interrupts masked: no calls here). v[4] and v[8] are the two forms of the same layer. */
__attribute__((used)) void on_vis(u32 *v)
{
    S->vis++;
    if (v[0] == 0 && v[1] && S->shown && !S->kill && p_ticks() - S->beat < BEAT_MAX) { v[4] = v[8] = 0; S->hidden++; }
}
/* makes the firmware apply its own request again, which on_vis filters by S->shown */
__attribute__((noinline, used)) static void overlay_refresh(void)
{
    u32 ctx;
    vis_lock(0x13, &ctx); vis_build(0, 0, 1); vis_unlock(0x13, &ctx);
    S->overlay = OVERLAY;
}
/* the sites are `bl`s: r0-r3 and lr given back untouched, r4-r11 by the compiler, then the original function */
__asm(".syntax unified\n.thumb\n"
      ".thumb_func\nswap_wrap: push {r0-r3,r12,lr}\n bl on_swap\n pop.w {r0-r3,r12,lr}\n b.w fw_swap\n"
      ".thumb_func\nkey_wrap:  push {r0-r3,r12,lr}\n bl on_keys\n pop.w {r0-r3,r12,lr}\n b.w fw_key\n"
      ".thumb_func\nvis_wrap:  push {r0-r3,r12,lr}\n bl on_vis\n pop.w {r0-r3,r12,lr}\n b.w fw_vis\n"
      ".thumb_func\ntouch_wrap: push {r4,lr}\n bl fw_touch\n bl on_touch\n pop {r4,pc}\n");
extern void swap_wrap(void), key_wrap(void), vis_wrap(void), touch_wrap(void);

static void swap_wait(void) { NOVA_DMB(); for (int i = 0; S->in_swap && i < 40; i++) dly_tsk(5); }      /* let a running copy finish */
static void hide(void)
{
    S->shown = 0; swap_wait();
    to_buffers(clear, evf()); S->gkey = 0; overlay_refresh(); S->state = 2;
}
static void guides(void)                                       /* menu closed: changes or removes the guides; on_swap maintains them */
{
    lx_view v; int chip = lx_chip_next(in_view(&v)); u32 k = guide_key(&v);
    if (k == S->gkey && !chip) return;
    u32 old = S->gkey; S->gkey = 0; swap_wait();
    if (old) to_buffers(old == k ? lx_chip_erase : lx_guides_erase, (uptr)&v);      /* only the chip changes: without reading the whole screen again */
    if (k && lx_chip_on()) lx_chip_draw(v.w != LX_W);
    if (k) { to_buffers(lx_guides_draw, (uptr)&v); S->guides++; }
    NOVA_DMB(); S->gkey = k;
}
/* ---- films: what the image engine hooks read. A plan is complete before a single word publishes it ---- */
#define SEC_BYTES 0xB78
typedef struct { int lut, wb, r, g, b, tex; u32 sec[2][SEC_BYTES / 4]; } plan;
static plan plans[2] FAR; static plan *volatile cur_plan; static u32 plan_n, lut_serial = 0x4e560000u;
void lx_plan_set(const u16 *packed, int wb, int r, int g, int b, int tex)
{
    plan *p = 0;
    if (packed || wb || tex) {
        p = &plans[++plan_n & 1]; p->lut = packed != 0; p->wb = wb; p->r = r; p->g = g; p->b = b; p->tex = tex; lut_serial++;
        for (u32 u = 0; packed && u < 2; u++) { u8 *img = (u8 *)p->sec[u] - LUT3D_SEC; p->sec[u][0] = u; lut3d_apply_packed(img, packed, lut_serial); lut3d_set_flags(img, 7); }
    }
    NOVA_DMB(); cur_plan = p;
    S->look = (S->look & 0x80000004) | (u32)cfg.look << 8 | (packed ? 1 : 0) | (wb ? 2 : 0) | (tex ? 8 : 0);
}
/* Texture (NOVA's mg_grain_edit): detail and noise reduction. The upload 0x04023BA6..0x04023E82 is one piece: on_wb puts
 * our values in before the three sections, on_section gives the camera's back afterwards. */
static struct { u8 *img; u16 d[4], nr; u8 post; } tex;
static void tex_restore(const u32 *sec)
{
    u8 *m = tex.img; if (!m || (const u8 *)sec != m + 0x14E4) return;
    p_memcpy(m + 0x99A, tex.d, 8); *(u16 *)(m + 0x85C) = tex.nr; m[0x1462] = tex.post; tex.img = 0;
}
static void tex_edit(u8 *m, int lv)
{
    static const u8 SHARP[4] = { 0, 180, 228, 255 };           /* 128 = sharpness 0; noise: index 1 = -5, the lowest of the menu */
    p_memcpy(tex.d, m + 0x99A, 8); tex.nr = *(u16 *)(m + 0x85C); tex.post = m[0x1462]; tex.img = m;
    /* this camera starts from gains and an index that vary with ISO and mode, sometimes 0: never less detail nor more
     * noise reduction than its own, and a 0 stays 0 */
    for (int i = 0; i < 4; i++) if (tex.d[i] && tex.d[i] < SHARP[lv & 3]) *(u16 *)(m + 0x99A + i * 2) = SHARP[lv & 3];
    if (tex.nr) *(u16 *)(m + 0x85C) = 1;
    if (tex.post) m[0x1462] = 1;
}
__attribute__((used)) const u32 *on_section(const u32 *sec)
{
    const plan *p = cur_plan; u32 u = sec[0]; tex_restore(sec);
    if (!p || !p->lut || S->kill || u > 1) return sec;
    S->secs[u]++; return p->sec[u];
}
__attribute__((used)) void on_wb(u8 *image)
{
    const plan *p = cur_plan;
    if (p && p->wb && !S->kill) { wb_scale3(image, p->r, p->g, p->b); S->wbs++; }
    if (p && p->tex && !S->kill) tex_edit(image, p->tex);
}
__asm(".syntax unified\n.thumb\n"
      ".thumb_func\nsec_wrap: push {r0-r3,r12,lr}\n bl on_section\n str r0,[sp]\n pop.w {r0-r3,r12,lr}\n push {r4,lr}\n sub sp,#0x20\n b.w fw_section\n"
      ".thumb_func\nwb_wrap: push {r4,lr}\n mov r4,r0\n bl on_wb\n mov r0,r4\n bl fw_wb\n movw r0,#0xb54\n pop {r4,pc}\n");
extern void sec_wrap(void), wb_wrap(void);
/* Curves and families: the firmware reads them through the low alias. We write through the high alias, clean it, then drop
 * the clean low lines. The curve is recomputed when its pointer changes: four rotating sets, never the same one twice. */
static const struct { u8 first, next; } STYLE_ROWS[LX_STYLES] = { {1, 9}, {2, 10}, {3, 11}, {4, 12}, {5, 13}, {0x23, 0x24}, {0x37, 0x38} };
static int row_of(int s, int k) { return !k ? STYLE_ROWS[s].first : STYLE_ROWS[s].next + (k - 1) * (s < 5 ? 5 : 1); }
static u32 rom_ptr[LX_STYLES][4][4]; static u8 rom_fam[9][LX_FAMILY]; static int look_state;      /* 0 not looked at yet, 1 recognised, -1 unknown */
int lx_look_ready(void)
{
    if (look_state) return look_state > 0;
    u32 h = 0x811c9dc5u; for (u32 i = 0; i < 4644; i++) h = (h ^ *(volatile u8 *)(CURVES + i)) * 0x01000193u;
    if (h != 0x76A05E71u) { look_state = -1; S->look |= 0x80000000u; return 0; }
    for (int s = 0; s < LX_STYLES; s++) for (int k = 0; k < 4; k++) for (int j = 0; j < 4; j++) rom_ptr[s][k][j] = R32(ROWS + row_of(s, k) * 0x18 + 4 + j * 4);
    p_memcpy(rom_fam, (const void *)FAMS, sizeof rom_fam); look_state = 1; return 1;
}
int lx_look_active(void) { return S->look >> 2 & 1; }
const u8 *lx_rom_curve(int s) { return (const u8 *)(rom_ptr[s][0][0] | 0x80000000u); }
const u8 *lx_rom_family(int f) { return rom_fam[f]; }
static void both_clean(u32 a, u32 n) { __asm volatile("dsb sy" ::: "memory"); cache_clean(a, n); cache_clean(LOW(a), n); }
void lx_look_set(const u8 *curves, const u8 *fams)
{
    static u8 sets[4][LX_STYLES][42]; static u32 n; u8 (*c)[42] = sets[++n & 3];
    if (look_state != 1) return;
    if (curves) { p_memcpy(c, curves, sizeof sets[0]); NOVA_DMB(); }
    for (int s = 0; s < LX_STYLES; s++) for (int k = 0; k < 4; k++) for (int j = 0; j < 4; j++) R32(ROWS + row_of(s, k) * 0x18 + 4 + j * 4) = curves ? (u32)c[s] : rom_ptr[s][k][j];
    p_memcpy((void *)FAMS, fams ? fams : rom_fam[0], LX_FAMILIES * LX_FAMILY);
    both_clean(ROWS, 0x3B * 0x18); both_clean(FAMS, LX_FAMILIES * LX_FAMILY);
    S->look = (S->look & ~4u) | (curves || fams ? 4 : 0);
}
void lx_look_refresh(void) { __atomic_fetch_or((volatile u32 *)RECOMPUTE, 1u, __ATOMIC_SEQ_CST); }
static void sync(void); static u32 b_w(u32, void (*)(void)); static int iso_poll(void);
/* settings read once, on the shooting screen like NOVA, or when the menu first opens; nothing is saved before */
static void settings(void) { if (S->cfg_load == -2 && !S->kill && nova_fs_ok()) { feat_load(); if (nova_fs_ok()) lx_ui_apply();
    if (!nova_fs_ok()) { feat_defaults(); lx_ui_apply(); return; }      /* recording started or card removed while reading: read everything again later */
    S->cfg_load = cfg_load_result; lx_boot_ready(); lx_led_ready();
    if (cfg_load_result < 0) feat_note(tr("NOVA.CFG damaged: defaults used"), 4000); } }
/* ---- night mode (NOVA's g9_night.c, same firmware code on this camera) ----
 * Three curves R, G, B after the layers are mixed: they tint live view and camera info. The firmware keeps 33 words per
 * output (monitor, viewfinder) and applies them at the next frame when the state is 0 or 1; it does so itself at each switch.
 * NOVA's task only. Data only: no code byte modified. */
#define NIGHT_STATE 0x05E63B44u             /* 0 monitor, 1 viewfinder to apply; 2 = nothing to do */
#define NIGHT_TAB 0x05E63B4Cu
#define NIGHT_OUT 0x05E64360u               /* active output, 0 monitor, 1 viewfinder */
#define NIGHT_HW 0x7C05646Cu
#define NIGHT_SAT 0x7C056418u               /* bits 15:0 chroma gain; 0 = the red curve receives the luminance */
enum { NIGHT_N = 33 };
#define NTAB(i, o) R32(NIGHT_TAB + (i) * 8u + (o) * 4u)
static int same(u32 at, const u32 *w, int n) { for (int i = 0; i < n; i++) if (R32(at + i * 4) != w[i]) return 0; return 1; }
static u32 night_rom[NIGHT_N * 2]; static int night_ok, night_lv[2], night_luma, night_wait;   /* ok: 0 not seen, 1 recognised, -1 refused */
static u32 night_fwsat; static int night_sat;
SMALL static int night_ready(void)
{
    static const u32 commit[] = { 0x4D16B570, 0x686B2100, 0xD00F2B02, 0xF1054C14, 0x4813020C, 0xEB023480, 0xF85606C1, 0xC0406023, 0xB2891C49, 0xD9F642A0, 0x60682002, 0x490BBD70 };
    static const u32 at[][2] = { {0x84015D3C, 0x05E63B40}, {0x84015D40, NIGHT_HW}, {0x84015124, 0xBDDCF000}, {0x840150F0, 0xFDD8F000}, {0x84015CA4, 0xA11CB510},
        {0x8413BE7C, 0x4838BD38}, {0x8413BE80, 0x68003074}, {0x8413BF60, 0x05E642EC} };
    if (night_ok) return night_ok > 0;
    int ok = same(0x84015CE0u, commit, 12);
    for (u32 i = 0; i < sizeof at / sizeof *at; i++) ok &= R32(at[i][0]) == at[i][1];
    for (u32 i = 0; ok && i < NIGHT_N * 2; i++) { night_rom[i] = NTAB(i >> 1, i & 1); if ((i >> 1) % 11 == 0 && night_rom[i] > 1) ok = 0; }
    night_ok = ok ? 1 : -1; return ok;
}
SMALL static void night_chroma(void)
{
    u32 o = R32(NIGHT_OUT), v = R32(NIGHT_SAT);
    if (night_luma && o <= 1 && night_lv[o]) { if (v & 0xFFFF) { night_fwsat = v & 0xFFFF; R32(NIGHT_SAT) = v & 0xFFFF0000u; } night_sat = 1; }
    else if (night_sat) { if (!(v & 0xFFFF)) R32(NIGHT_SAT) = v | night_fwsat; night_sat = 0; }      /* only our own 0 */
}
SMALL int lx_night(int lcd, int evf, int luma)
{
    if (!lcd && !evf && !night_lv[0] && !night_lv[1]) return 1;
    if (!night_ready()) return 0;
    night_lv[0] = lcd; night_lv[1] = evf; night_luma = luma;
    R32(NIGHT_STATE) = 2; NOVA_DMB();                          /* the firmware does not apply a half-written table */
    for (u32 o = 0; o < 2; o++) for (u32 i = 0; i < NIGHT_N; i++) {
        u32 k = i % 11, inc = i < 11 ? (16u * night_lv[o] + 2) / 5 : 0;                            /* 3 6 10 13 16 ; 16 = rouge entier */
        NTAB(i, o) = !night_lv[o] ? night_rom[i * 2 + o] : k == 0 ? 1 : k < 3 ? 0x44444444u : inc | inc << 16; }
    NOVA_DMB(); u32 a = R32(NIGHT_OUT); if (a <= 1) R32(NIGHT_STATE) = a;
    night_wait = 1; night_chroma(); return 1;
}
SMALL static void night_poll(u32 now)                                /* asks again if the display lost it, or if it crossed a switch */
{
    static u32 last;
    if ((!night_lv[0] && !night_lv[1] && !night_wait) || now - last < 150) return;
    last = now; night_chroma(); u32 a = R32(NIGHT_OUT);
    if (a > 1 || R32(NIGHT_STATE) != 2) return;
    for (u32 i = 0; i < NIGHT_N; i++) if (i % 11 == 0 || i % 11 == 3) if (R32(NIGHT_HW + i * 4) != NTAB(i, a)) { R32(NIGHT_STATE) = a; return; }
    night_wait = 0;
}

/* ---- NOVA Fn (NOVA's g9menu.c, g9_fnx.c, g9_afscope.c) ----
 * The chosen button gets an unused camera code (0x68, 0x69) in the Fn table in RAM; on_fn translates it. Two sites:
 * the Fn code dispatcher, and the Fn key handling of the open scope, which would otherwise ignore our codes. Both run
 * in the UI task; night mode, films and opening NOVA are only requested from our task. */
#define FN_WORD 0x2500B570u                 /* push {r4-r6,lr} ; movs r5,#0 */
#define SC_WORD 0x2C82B3EDu                 /* cbz r5,0x84117D5E ; cmp r4,#0x82 ; r4 = code, pile {r4-r6,lr} */
#define FN_TAB 0x060999F7u                  /* shooting: Fn1..Fn5, Fn6..Fn10 on the touch screen */
#define UI_WB 0x0609996Au
#define UI_STYLE 0x0609998Du
#define FOCUS_NOW 0x0609A5FDu               /* 3 MF, 4 AFS, 5 AFC, 6 AFF */
#define SC_CAUSE 0x05E658A6u
#define SC_MODE 0x05E658A7u
#define SC_X 0x060999E4u
#define SC_Y 0x060999E6u
#define SC_MAG 0x060999E8u
#define fn_avail ((int (*)(u32, u32))(0x84117422 | 1))         /* (native code, 1): allowed in this mode */
#define sc_fopen ((int (*)(u32, u32, u32, u32, u32))(0x840E3A58 | 1))      /* (mode, cause 1 = bouton, x, y, 0) */
#define sc_fclose ((void (*)(void))(0x841248A8 | 1))
#define sc_fstate ((int (*)(void))(0x8412478E | 1))
#define sc_fraw ((int (*)(u32, int, int, u32))(0x841246CA | 1))
#define sc_fmode ((u32 (*)(u32))(0x84124A78 | 1))              /* 2 full screen, 3 window */
#define sc_fmag ((void (*)(u32))(0x8411C3EA | 1))
#define sc_fdzoom ((int (*)(void))(0x8411979A | 1))
enum { FN_CODE = 0x68, FN_SCOPE = 1, FN_NIGHT, FN_WB, FN_STYLE = 14, FN_CINE_D = 22, FN_CINE_V, FN_MOVIE, FN_PLAY, FN_LOCK, FN_OPEN };     /* ranks in the FN_FUNC list */
static u8 fn_btn[2], fn_saved[2]; static volatile u8 fn_fun[2];
static volatile u32 fn_req;                 /* requests to our task: 1 << function; bit 0: remove a Cinelike film */
static u16 sc_saved;
SMALL static void sc_shut(void)
{
    if (sc_open && sc_fstate()) sc_fclose();
    sc_open = 0;
    if (sc_saved) { sc_fmag(sc_saved); sc_saved = 0; }
}
__attribute__((noinline)) static void sc_force(u32 mode) { R8(SC_CAUSE) = 1; sc_fraw(mode, (i16)R16(SC_X), (i16)R16(SC_Y), 0); }      /* a part : suivi par check_image.py */
SMALL static void scope(void)
{
    static const u16 MAG[4] = { 0, 300, 600, 1000 };
    int rel = sc_rel && !(S->truth & sc_bit); sc_rel = 0;
    if (sc_open) { int was = sc_fstate(); sc_shut(); if (was) return; }       /* otherwise the camera had already closed it */
    if (rel || sc_fstate()) return;                            /* release, or the user's own MF magnifier */
    u32 mode = cfg.g9_af_disp ? cfg.g9_af_disp + 1 : sc_fmode(1);
    if (cfg.g9_af_mag) { sc_saved = R16(SC_MAG); sc_fmag(MAG[cfg.g9_af_mag & 3]); }
    if (!sc_fopen(mode, 1, 0, 0, 0) && cfg.g9_af_force && R8(FOCUS_NOW) == 4 && !RECORDING && !sc_fdzoom() && !sc_fstate())
        sc_force(mode);
    if (R8(SC_MODE)) sc_open = 1; else sc_shut();
}
SMALL __attribute__((used)) u32 on_fn(u32 code)                      /* returns the code the camera must run, or ~0 when it is done */
{
    static const u8 WB[11] = { 0, 1, 2, 0x0C, 3, 5, 8, 9, 0x0A, 0x0B, 0x0D };
    u32 k = code - FN_CODE, f = k < 2 ? fn_fun[k] : 0, done = ~0u;
    if (!f || S->kill) return code;
    if (f == FN_SCOPE) { scope(); return done; }
    if (f == FN_LOCK) { fn_lock = !fn_lock; return done; }
    if (f == FN_MOVIE || f == FN_PLAY) {                       /* like NOVA: the key for about 120 ms; bits measured on the camera */
        if (!pulse_n) { pulse = f == FN_MOVIE ? K_MOVIE : K_PLAY; NOVA_DMB(); pulse_n = 12; }
        return done; }
    if (f >= FN_WB && f <= FN_CINE_V) {
        if (RECORDING && !cfg.g9_rec_wb) return done;
        if (f < FN_STYLE) {
            u32 n = 0x73 + (f - FN_WB), m = EXP_MODE;
            return (m != 0x0B && (m < 0x10 || m > 0x12)) || R8(UI_WB) == WB[f - FN_WB] || !fn_avail(n, 1) ? done : n; }     /* already set: the camera would go back to the previous setting */
        if (f < FN_CINE_D) {
            u32 v = f - FN_STYLE, n = 0x82 + v + (v > 4);
            if (!fn_avail(n, 1)) return done;
            __atomic_fetch_or(&fn_req, 1u, __ATOMIC_SEQ_CST);
            return R8(UI_STYLE) == v ? done : n; } }
    __atomic_fetch_or(&fn_req, 1u << f, __ATOMIC_SEQ_CST);
    return done;
}
__attribute__((used)) void on_scope_key(u32 code) { u32 k = code - FN_CODE; if (k < 2 && fn_fun[k] == FN_SCOPE) on_fn(code); }
__asm__(".text\n.syntax unified\n.thumb\n"
      ".thumb_func\nfn_wrap: push {r3,lr}\n bl on_fn\n cmp.w r0,#-1\n pop.w {r3,lr}\n itt eq\n moveq r0,#1\n bxeq lr\n push {r4-r6,lr}\n movs r5,#0\n movw r12,#0x5299\n movt r12,#0x840E\n bx r12\n"
      ".thumb_func\nscope_wrap: mov r0,r4\n bl on_scope_key\n cbz r5,1f\n movw r12,#0x7CE5\n movt r12,#0x8411\n cmp r4,#0x82\n bx r12\n1: movw r12,#0x7D5F\n movt r12,#0x8411\n bx r12\n");
extern void fn_wrap(void), scope_wrap(void);
SMALL static int fn_sites(int on)
{
    static const struct { u32 at, w[2]; } k[] = { {0x840E5298, {0x28354604, 0xDC11D02D}}, {0x84117CDC, {0xB2C4F9C6}}, {0x84117CE4, {0xDC1AD030, 0xD02D2C79}}, {0x84117D64, {0xBD70D0F0, 0x2400B570}},
        {0x840E3A58, {0x43F8E92D, 0x48814606}}, {0x841248A8, {0x2400B5F8, 0xBF002000}}, {0x8412478C, {0x49AABD70, 0x78C92000}}, {0x841246C8, {0xB5F8BD10, 0x460E4DDA}}, {0x84124A78, {0xF04F0001, 0xD0070000}},
        {0x8411C3E8, {0x49F0BA5E, 0xF8A1B510}}, {0x84117420, {0xE92DE40C, 0x240047F0}}, {0x84119798, {0x49A74770, 0x78092000}}, {0x840EEFBC, {0x4AA94770, 0x61D12101}} };
    static u8 placed;
    if (!on && !placed) return 1;
    u32 wf = b_w(FN_SITE, fn_wrap), ws = b_w(SC_SITE, scope_wrap), cf = R32(FN_SITE), cs = R32(SC_SITE);
    if ((cf != FN_WORD && cf != wf) || (cs != SC_WORD && cs != ws)) return 0;
    for (u32 i = 0; i < sizeof k / sizeof *k; i++) if (!same(k[i].at, k[i].w, k[i].w[1] ? 2 : 1)) return 0;
    if (on != placed) { R32(FN_SITE) = on ? wf : FN_WORD; R32(SC_SITE) = on ? ws : SC_WORD; sync(); }
    placed = on; return 1;
}
SMALL static void fn_release(int k)
{
    if (fn_btn[k] && R8(FN_TAB + fn_btn[k] - 1) == FN_CODE + k) R8(FN_TAB + fn_btn[k] - 1) = fn_saved[k];
    fn_btn[k] = fn_fun[k] = 0;
}
SMALL int lx_fn(const int *btn, const int *fun)                /* NOVA's task only; btn 1..10, fun 1..27, 0 = nothing */
{
    int r = 0, lock = 0; u32 bit = 0;
    if ((btn[0] && fun[0]) || (btn[1] && fun[1])) { if (!fn_sites(1)) { fn_release(0); fn_release(1); fn_sites(0); return -1; } }
    for (int k = 0; k < 2; k++) {
        int b = fun[k] ? btn[k] : 0, f = btn[k] ? fun[k] : 0;
        if (b != fn_btn[k]) { fn_release(k);
            if (b && b == fn_btn[k ^ 1]) { r = -2; continue; }                /* the other assignment */
            if (b) { u8 m = R8(FN_TAB + b - 1);
                if (m >= 0xB5 || m - FN_CODE < 2u) { r = -3; continue; }      /* not a camera code */
                fn_saved[k] = m; fn_btn[k] = b; fn_fun[k] = f; NOVA_DMB(); R8(FN_TAB + b - 1) = FN_CODE + k; } }       /* RAM only */
        fn_fun[k] = f; lock |= f == FN_LOCK;
        if (f == FN_SCOPE && cfg.g9_af_hold && b <= 2) bit = b == 1 ? 0x10000u : 0x200u; }
    sc_bit = bit; if (!lock) fn_lock = 0;
    if (!fn_btn[0] && !fn_btn[1]) fn_sites(0);
    return r;
}
/* almost any setting change (0x03FE68B2) copies the store 0x03E5F000 over the active settings, Fn table included:
 * put our code back; the byte found, reassigned in the camera's menu or not, becomes the one to give back */
SMALL static void fn_keep(void)
{
    for (int k = 0; k < 2; k++) if (fn_btn[k]) {
        u32 at = FN_TAB + fn_btn[k] - 1; u8 m = R8(at);
        if (m != FN_CODE + k) { fn_saved[k] = m; NOVA_DMB(); R8(at) = FN_CODE + k; } }
}
int lx_fn_button(int k) { return fn_btn[k]; }
int lx_fn_locked(void) { return fn_lock; }

static void lx_task(u32 arg)
{
    (void)arg;
    S->state = 1; dly_tsk(2000);                               /* the camera's start-up comes first */
    lx_ui_init(); S->cfg_load = -2; S->state = 2;
    for (int dirty = 0, out = 0;;) {
        u32 now = p_ticks(); S->beat = now; S->loops++;
        lx_led_tick(now);
        while (q_tail != q_head) {
            u32 k = q[q_tail % QN]; NOVA_DMB(); q_tail++; dirty = 1;
            if (k != K_OPEN) menu_key(k, 0); else if (menu_is_open()) menu_close(); else { settings(); menu_tick(now); lx_ui_open(); } }
        while (tq_tail != tq_head) {                           /* eye at the viewfinder: the nose controls nothing */
            u32 t = tq[tq_tail % QN]; NOVA_DMB(); tq_tail++;
            if (menu_is_open()) { dirty = 1; menu_touch(t >> 12 & 0xFFF, t & 0xFFF, evf() ? 0 : t >> 28); } }
        if (S->kill) { menu_close(); lx_led_off(); if (S->limit & 1) lx_limit(0); lx_sscan(0); lx_expo(0, 0, 0); lx_alc(0); lx_grain(0, 0); lx_night(0, 0, 0); static const int none[2]; lx_fn(none, none); if (lx_look_active()) { lx_look_set(0, 0); lx_look_refresh(); } }
        night_poll(now); fn_keep(); iso_poll();
        { u32 r = __atomic_exchange_n(&fn_req, 0, __ATOMIC_SEQ_CST);      /* Fn buttons: the UI task only asks */
            if (r && !S->kill) { lx_fn_do(r & 1u << FN_NIGHT, r & 1u << FN_CINE_D ? 1 : r & 1u << FN_CINE_V ? 2 : r & 1 ? 3 : 0);
                if (r & 1u << FN_OPEN && !menu_is_open()) { settings(); menu_tick(now); lx_ui_open(); dirty = 1; } } }
        if (S->closeq) { S->closeq = 0; menu_close(); }       /* half-press during the menu: give the screen back */
        S->screen = menu_test_screen(); S->lang_err = i18n_last_error;
        nova_fs_ok();                                          /* notice recordings and card changes */
        if (UI_APP == 1) settings();
        if (S->shown && !menu_is_open()) hide();               /* the screen is given back before any write */
        feat_autosave_tick(now, menu_is_open());
        S->cfg_writes = cfg_stats[0]; S->cfg_fails = cfg_stats[1]; S->cfg_wait = cfg_stats[3];
        if (!menu_is_open()) { guides(); dirty = 0; if (UI_APP == 1 && S->cfg_load != -2 && !S->kill && !led_phase) lx_luts_tick(); dly_tsk(S->kill ? 200 : 30); continue; }
        int e = evf();                                         /* eye at the viewfinder or back to the monitor: copy everything */
        if (e != out) menu_touch(0, 0, 0);
        if (dirty || menu_animating() || e != out) {
            if (!S->shown && S->gkey) { S->gkey = 0; swap_wait(); }      /* lx_frame also holds the chip */
            lx_ui_render(now); dirty = 0;
            u32 t = p_ticks(), d = t - now; S->ms = d; if (d > S->ms_max) S->ms_max = d;
            u32 first = !S->shown, full = first || e != out; out = e;
            S->beat = t; NOVA_DMB(); S->shown = 1; S->state = 3; S->frames++;
            to_buffers(lx_ui_blit, e | (full ? 0 : BLIT_CHANGED)); S->blit_ms = p_ticks() - t;
            if (first) overlay_refresh();
            u32 n = 0; while (n < STACK / 4 && stack[n] == STACK_FILL) n++;
            S->stack_free = n * 4; }
        dly_tsk(menu_animating() ? 4 : 16);                    /* always yield: the camera's lower-priority tasks */
    }
}

/* ---- installation ---- */
static u32 bl(u32 at, void (*to)(void))                        /* word of an aligned Thumb `bl` */
{
    u32 o = ((u32)to & ~1u) - (at + 4), s = o >> 24 & 1, j1 = (o >> 23 & 1) ^ s ^ 1, j2 = (o >> 22 & 1) ^ s ^ 1;
    return (0xF000 | s << 10 | (o >> 12 & 0x3FF)) | (0xD000 | j1 << 13 | j2 << 11 | (o >> 1 & 0x7FF)) << 16;
}
static u32 b_w(u32 at, void (*to)(void)) { return bl(at, to) & ~0x40000000u; }      /* the same jump, without return */
SMALL static void sync(void)                                         /* every site, through both aliases, then all 4 CPUs */
{
    static const u32 at[] = { SWAP_SITE, KEY_SITE, VIS_SITE, LIM_SITE, TOUCH_SITE, TV_SITE, GR_SITE, EC_SITE, FN_SITE, SC_SITE, SEC_SITE, WB_SITE };
    for (u32 i = 0; i < sizeof at / sizeof *at; i++) { cache_clean(at[i], 4); cache_clean(LOW(at[i]), 4); }
    cache_icache();
    __asm volatile("mcr p15, 0, %0, c7, c1, 0\n mcr p15, 0, %0, c7, c1, 6\n dsb sy\n isb sy" :: "r"(0) : "memory");
}
/* the low alias is another set of cache lines on the same DRAM: an old dirty line from start-up, evicted
 * later, would overwrite our data. Page by page: the routine masks interrupts for as long as it works. */
static void flush_low(const u32 *a, const u32 *end) { for (u32 p = LOW((u32)a); p < LOW((u32)end); p += 0x1000) cache_clean(p, 0x1000); }
int lx_limit(int off)                                          /* NOVA's task only; one aligned word, so never seen half-written */
{
    if (!off && !S->limit) return 0;                           /* never lifted: nothing to restore */
    static const u32 pre = 0xB510BD10, post = 0xD0002801, test[] = { 0xFFF5F7FF, 0xF161B9F0 };
    u32 cur = R32(LIM_SITE), want = off ? LIM_OFF : LIM_WORD;
    if ((cur != LIM_WORD && cur != LIM_OFF) || !same(LIM_SITE - 4, &pre, 1) || !same(LIM_SITE + 4, &post, 1) || !same(0x83FDB07C, test, 2)) { S->limit = 2; return 0; }
    if (cur != want) { R32(LIM_SITE) = want; sync(); }
    cur = R32(LOW(LIM_SITE)); S->limit = cur == want ? off != 0 : 3;
    return cur == LIM_OFF;
}
/* NOVA's Synchro Scan (expo.c): in S or M, as long as the exposure follows the selected speed, the shutter lasts 1/frequency.
 * Only during a recording: otherwise live view is used to meter photos */
static volatile u32 ss_hz;
int lx_mode_sm(void) { return EXP_MODE == 0x11 || EXP_MODE == 0x12; }
u32 on_tv(int tv, const u16 *t)
{
    u32 hz = ss_hz;
    if (!hz || S->kill || !FILMING || tv != SET_TV || tv >= 0xA00 || !lx_mode_sm()) return tv_lines(tv, t);
    u32 q = 1000000000u / hz, r = 1000000000u % hz, n = ns_lines(q * 100 + r * 100 / hz, t), k = t[9], vd = t[2], mg = t[6];
    if (n < k) n = k;
    return vd > mg + k && n > vd - mg ? vd - mg : n;           /* never longer than a frame */
}
int lx_sscan(int hz)                                           /* NOVA's task only; hook installed only on request */
{
    static const u32 f1[] = { 0x460CB570, 0xF0CE4605 }, f2[] = { 0xB570BD70, 0x460C4605, 0xF7FF4608, 0x8A21FFE5 }, pre = 0x46310000, post = 0xF8996020;
    static u8 placed;
    ss_hz = 0;
    if (!hz && !placed) return 1;                              /* never installed: nothing to restore */
    u32 on = bl(TV_SITE, (void (*)(void))on_tv), cur = R32(TV_SITE), want = hz ? on : TV_WORD;
    if ((cur != TV_WORD && cur != on) || !same(TV_SITE - 4, &pre, 1) || !same(TV_SITE + 4, &post, 1) || !same(0x84042C4C, f1, 2) || !same(0x84042BCC, f2, 4)) return 0;
    if (cur != want) { R32(TV_SITE) = want; sync(); }
    placed = hz != 0; ss_hz = hz;
    return 1;
}
/* NOVA's grain on JPEGs, by the camera's two stages: effect 9 = Lumix grain (levels 1..3), effect 7 = grainy
 * monochrome (variants 0..4); effect 2 softens the picture (tried on the camera). We fill in the setting, the camera builds its record; only for a photo without an effect of its own */
static volatile u32 gr_req;                                    /* 0 = off, otherwise effect | level or variant << 8 */
__asm__(".text\n.syntax unified\n.thumb\n.thumb_func\ngrain_wrap: push {r0-r3,r12,lr}\n bl on_grain\n pop.w {r0-r3,r12,lr}\n push {r4-r6,lr}\n mov r3,r1\n movw r12,#0xE025\n movt r12,#0x8403\n bx r12\n");
extern void grain_wrap(void);
__attribute__((used)) void on_grain(u32 *e)
{
    u32 g = gr_req;
    if (!g || S->kill || e[0x0C / 4] || e[0x18 / 4] || e[0x20 / 4] || e[0x34 / 4] || e[0x48 / 4] || e[0x50 / 4] || e[0x58 / 4]) return;
    u32 *f = e + ((g & 0xFF) == 7 ? 0x48 : 0x58) / 4;
    f[0] = 1; f[1] = g >> 8;
    if ((g & 0xFF) == 9) f[2] = 1;
}
int lx_grain(int lv, int rough)                                /* NOVA's task only; site touched only on request */
{
    static const u32 k[] = { 0xB14168C1, 0x60192101, 0x2103E9D0, 0x605A6940, 0x1002E9C3, 0x6981E03C, 0x2102B121, 0xE9D06019 },
        k9[] = { 0x1001E9C3, 0x6D81E00C, 0x2109B149, 0xF1006019, 0x1D1E0158, 0xC636C936, 0x82188940 }, k7[] = { 0x2107B121, 0xE9D06019 }, c1[] = { 0xF7FF4668, 0xF8D5FCF5 }, c2[] = { 0xF7FE4668, 0xF8D5FFBD };
    static u8 placed;
    gr_req = 0;
    if (!lv && !placed) return 1;
    u32 on = b_w(GR_SITE, grain_wrap), cur = R32(GR_SITE), want = lv ? on : GR_WORD;
    if ((cur != GR_WORD && cur != on) || !same(GR_SITE + 4, k, 8) || !same(0x8403E07C, k7, 2) || !same(0x8403E094, k9, 7) || !same(0x8403E630, c1, 2) || !same(0x8403F0A0, c2, 2)) return 0;
    if (cur != want) { R32(GR_SITE) = want; sync(); }
    placed = lv != 0; gr_req = !lv ? 0 : rough ? 7 | (lv - 1) * 2 << 8 : 9 | lv << 8;
    return 1;
}
/* Exposure (NOVA's g9_ae.c). Offset: subtracted from the metering before the camera's compensation, which therefore adds on top.
 * Metering, first byte of the structure: 0 spot, 1 centre, 2 multi; 5 = faces not read yet, passes for one frame
 * (seen on the camera): the offset of the last known mode is kept, otherwise the exposure would jump. */
static volatile i16 ec_bias[3];
__asm__(".text\n.syntax unified\n.thumb\n.thumb_func\nec_wrap: push {r0-r3,r12,lr}\n bl on_ec\n pop.w {r0-r3,r12,lr}\n push {r4,lr}\n mov r4,r1\n movw r12,#0xC145\n movt r12,#0x83FA\n bx r12\n");
extern void ec_wrap(void);
__attribute__((used)) void on_ec(const u8 *s, i16 *bv)
{
    static u8 last = 2;
    u32 m = s[0];
    if (m < 3) last = (u8)m; else if (m == 5) m = last; else return;
    if (!S->kill) *bv = (i16)(*bv - ec_bias[m]);
}
int lx_expo(int multi, int centre, int spot)                   /* NOVA's task only; sixths of EV, + = brighter; site touched only on request */
{
    static const u32 post[] = { 0xF8904601, 0x28010026, 0x2802D00D };
    static u8 placed;
    int any = multi || centre || spot;
    if (!any && !placed) return 1;
    u32 on = b_w(EC_SITE, ec_wrap), cur = R32(EC_SITE), want = any ? on : EC_WORD;
    if ((cur != EC_WORD && cur != on) || !same(EC_SITE + 4, post, 3)) return 0;
    ec_bias[2] = (i16)(multi * 128 / 3); ec_bias[1] = (i16)(centre * 128 / 3); ec_bias[0] = (i16)(spot * 128 / 3);
    if (cur != want) { R32(EC_SITE) = want; sync(); }
    placed = (u8)any;
    return 1;
}
/* Automatic audio level: flag of AVIO_AUDIO_SetAutoGainControl (0x04007420), read when the camera prepares the sound
 * (bit 0x40 of codec register 0x810). Data, like NOVA; takes effect at the next preparation, not in the middle of a recording. */
#define ALC_FLAG R32(0x05E62E14u)
int lx_alc(int off)                                            /* NOVA's task only; never asked for: nothing to restore */
{
    static const u32 set[] = { 0xA192B510 }, put[] = { 0x485D8000, 0xF0016204 }, get[] = { 0x48984770, 0x47706A00 }, at = 0x05E62DF4;
    static u8 placed;
    if (!off && !placed) return 1;
    if (!same(0x84007420u, set, 1) || !same(0x8400742Cu, put, 2) || !same(0x84007340u, get, 2) || !same(0x840075A4u, &at, 1) || ALC_FLAG > 1) return 0;
    ALC_FLAG = !off; placed = (u8)off;
    return 1;
}
u32 lx_shots(void) { return R32(0x03E6F004u); }                /* SHTCNT of the service screen, +1 at each release (0x04185902) */
/* Minimum auto ISO: table followed without flash, { Tv, min Sv, max Sv } x 2, Sv = 256 per EV, 0x100 = ISO 200. The GX80 has one
 * row only; above 0x400 the border between the two moves up as well. The camera itself limits this minimum by its upper limit. */
#define ISO_TAB 0x84311BF0u
static u32 iso_want = 0x100;
static void iso_row(u32 lo, u32 *w) { u32 mid = lo > 0x400 ? lo : 0x400; w[0] = 0x600 | lo << 16; w[1] = mid | 0x200 << 16; w[2] = mid | 0x500 << 16; w[3] = LOW(ISO_TAB); w[4] = 2; }
static int iso_poll(void)                                      /* photos only, like NOVA: original table during a recording */
{
    static u32 cur = 0x100;
    u32 want = FILMING || S->kill ? 0x100 : iso_want, w[5];
    if (want == cur) return 1;
    u32 diff = 0; iso_row(cur, w); for (int i = 0; i < 5; i++) diff |= R32(ISO_TAB + i * 4) ^ w[i];      /* not same(): Unicorn runs the resulting IT block wrongly */
    if (diff) return 0;
    iso_row(want, w); for (int i = 0; i < 3; i++) R32(ISO_TAB + i * 4) = w[i];
    both_clean(ISO_TAB, 12); cur = want;
    return 1;
}
int lx_iso_min(int i) { iso_want = i ? (256u * (u32)(i + 2) + 1) / 3 : 0x100; return iso_poll(); }      /* NOVA's task only; 0 camera, 1 = ISO 200, then thirds of EV */
SMALL static u32 check_sites(void)
{
    static const u32 sig_swap[] = { 0x4A4081FF, 0x3A14B570, 0x4605460C, 0x68504601 };
    static const u32 sig_k1[] = { 0x46424945, 0x0050F101 }, sig_k2[] = { 0x24006AA8 }, sig_k3[] = { KEY_MASK }, sig_k4[] = { 0xE92DBD10, 0x460447F0, 0x460D6B00, 0x81D4F8DF };
    static const u32 sig_v1[] = { 0x46689608, VIS_WORD }, sig_v2[] = { 0xB510E74F, 0x4604B0CE }, sig_v3[] = { 0xE92DBD70, 0xF8DF4FF0 }, sig_v4[] = { 0x460DB570, 0x21C0F44F }, sig_v5[] = { 0xB5F84770, 0x22C0F44F };
    S->swap_old = R32(SWAP_SITE); S->key_old = R32(KEY_SITE);
    if (S->swap_old != SWAP_WORD) return 1;
    if (!same(0x847A062C, sig_swap, 4)) return 2;
    if (S->key_old != KEY_WORD) return 4;
    if (!same(KEY_SITE - 8, sig_k1, 2) || !same(KEY_SITE + 4, sig_k2, 1) || !same(0x83FCDB70, sig_k3, 1) || !same(0x83FCD000, sig_k4, 4)) return 5;
    if (!same(VIS_SITE - 4, sig_v1, 2) || !same(0x84012760, sig_v2, 2) || !same(0x84020FC4, sig_v3, 2) || !same(0x84020F8C, sig_v4, 2) || !same(0x840213F0, sig_v5, 2)) return 8;
    static const u32 sig_t1[] = { 0x48984601, TOUCH_WORD, 0x4996B160, 0x4A962016 }, sig_t2[] = { 0x43F8E92D, 0x46804C2F }, rec = (u32)TOUCH_REC;
    if (!same(TOUCH_SITE - 4, sig_t1, 4) || !same(0x841A8D98, sig_t2, 2) || !same(0x83F211BC, &rec, 1)) return 10;
    static const u32 sig_f1[] = { SEC_WORD, 0x68004604, 0x88E09000 }, sig_f2[] = { WB_WORD, 0xF640FA21, 0xBD103054 }, sig_f3[] = { 0x6801B510, 0x49FEB311, 0x2B18F831 };
    if (!same(SEC_SITE, sig_f1, 3) || !same(WB_SITE, sig_f2, 3) || !same(0x841530B4, sig_f3, 3)) return 12;
    return 0;
}
/* called once by STAGE2, in postboot2 context. Sites checked before any write; task created before the hooks. */
__attribute__((section(".entry"), used)) void lx_entry(void)
{
    extern u32 data_start[], data_end[], data_load[], bss_start[], bss_end[];
    for (u32 i = 0; i < sizeof *S / 4; i++) ((volatile u32 *)S)[i] = 0;
    S->magic = 0x554E4D4E; S->code = 99; S->kill = 1;
    u32 e = check_sites();
    if (e) { S->code = e; return; }
    flush_low(data_start, (u32 *)0x84BCF000); flush_low(lx_frame[0], lx_frame[SCR_H]);
    for (u32 *p = data_start, *s = data_load; p < data_end; ) *p++ = *s++;
    for (u32 *p = bss_start; p < bss_end; ) *p++ = 0;
    last = K_OPEN;
    for (u32 i = 0; i < STACK / 4; i++) stack[i] = STACK_FILL;
    T_CTSK t = { 2 /* TA_ACT */, 0, lx_task, PRIO, STACK, stack };
    S->task = acre_tsk(&t);
    if (S->task <= 0) { S->code = 7; return; }
    u32 ws = bl(SWAP_SITE, swap_wrap), wk = bl(KEY_SITE, key_wrap), wv = bl(VIS_SITE, vis_wrap), wt = bl(TOUCH_SITE, touch_wrap), wf = b_w(SEC_SITE, sec_wrap), wg = b_w(WB_SITE, wb_wrap);
    NOVA_DMB(); R32(SWAP_SITE) = ws; R32(KEY_SITE) = wk; R32(VIS_SITE) = wv; R32(TOUCH_SITE) = wt; R32(SEC_SITE) = wf; R32(WB_SITE) = wg; sync();
    S->swap_new = R32(LOW(SWAP_SITE)); S->key_new = R32(LOW(KEY_SITE));
    e = S->swap_new != ws ? 3 : S->key_new != wk ? 6 : R32(LOW(VIS_SITE)) != wv ? 9 : R32(LOW(TOUCH_SITE)) != wt ? 11 : R32(LOW(SEC_SITE)) != wf || R32(LOW(WB_SITE)) != wg ? 13 : 0;
    if (e) {                                                   /* restore all six; the task sleeps, kill = 1 */
        S->code = e;
        R32(SWAP_SITE) = SWAP_WORD; R32(KEY_SITE) = KEY_WORD; R32(VIS_SITE) = VIS_WORD; R32(TOUCH_SITE) = TOUCH_WORD; R32(SEC_SITE) = SEC_WORD; R32(WB_SITE) = WB_WORD; sync(); return; }
    S->kill = 0; S->code = 0;
}
