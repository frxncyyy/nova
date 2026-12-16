/* LX100 II port of the NOVA menu.
 * lx100ii_ui.c: pages, inert platform layer, rendering, 864x480 composition; shared with the simulator.
 * lx100ii_hw.c: task, hooks, installation; camera only. */
#pragma once
#include "plat.h"
typedef __UINTPTR_TYPE__ uptr;               /* flags or pointer, depending on the drawing function */
#define SMALL __attribute__((minsize))      /* code space is scarce */
#define LX_W 864
#define LX_H 480
#define LX_STRIDE (0x1400 / 4)              /* words per line of the OSD buffer */
#define BAND_H 40                           /* 480 / 40 = 12 bands; 48 left no room for the Russian language pack */
#define ROW_WORDS (SCR_W * 3 / 4)           /* stored picture: 24 bits per pixel */
extern u32 lx_band[SCR_W * BAND_H], lx_frame[SCR_H][ROW_WORDS];
int  lx_limit(int off);                      /* 1 lifts the 29:59 limit, 0 restores it; returns the real state (0 if refused) */
int  lx_sscan(int hz100);                    /* Synchro Scan: frequency x 100, 0 = off; returns 0 if refused (unexpected bytes) */
int  lx_grain(int lv, int rough);            /* photo grain: 0 off, 1..3; returns 0 if refused (unexpected bytes) */
int  lx_fn(const int *btn, const int *fun);  /* NOVA Fn, assignments A and B; 0 done, -1 unexpected bytes, -2 button already taken, -3 not a camera code */
int  lx_fn_button(int k); int lx_fn_locked(void);      /* button really taken by A or B, 0 = none; Operation lock */
void lx_fn_do(int night, int cine);          /* requests from the buttons: night mode toggle; Cinelike film 1 D, 2 V, 3 remove it */
void load_film(int f);                       /* menu.c */
int  lx_expo(int multi, int centre, int spot); int lx_iso_min(int i);      /* exposure offset in 1/6 EV; minimum auto ISO; 0 = unexpected bytes */
int  lx_alc(int off); u32 lx_shots(void);     /* automatic audio level off, 0 = unexpected bytes; shutter count */
int  lx_mode_sm(void);                       /* 1 = exposure mode S or M */
int  lx_night(int lcd, int evf, int luma);   /* levels 1..5, 0 = normal; luma: whole picture in red. 0 = refused, nothing written */
/* films: tables of the camera's image engine (lx100ii_hw.c). Styles Standard, Vivid, Natural, Scenery, Portrait, Monochrome, L.Monochrome */
#define LX_STYLES 7
#define LX_FAMILIES 5
#define LX_FAMILY 0x13E
int  lx_look_ready(void);                   /* 1 = original tables recognised and saved; otherwise write nothing */
int  lx_look_active(void);                  /* 1 = some tables are modified right now */
const u8 *lx_rom_curve(int style); const u8 *lx_rom_family(int f);
void lx_look_set(const u8 *curves, const u8 *fams);  /* LX_STYLES x 42 bytes and LX_FAMILIES x LX_FAMILY; 0 = original tables */
void lx_look_refresh(void);                 /* the firmware recomputes the style at the next frame */
void lx_plan_set(const u16 *packed, int wb, int r, int g, int b, int tex);  /* LUT (0 = none), gains in % and texture 0..3, taken at the next frame */
int  lx_film_failed(void); void lx_luts_names(void); void lx_luts_tick(void); void lx_luts_reset(void);
char *lx_luts_save(char *p); void lx_luts_base_line(const char *n, int len, int v); void lx_luts_named(const char *name);
extern u32 lx_card_events;                  /* cards put back since start-up */
int  lx_cam_lang(void);                     /* camera language, 0..28; anything else = unknown */
int  lx_ui_app(void);                       /* firmware screen: 1 = shooting */
int  lx_recording(void);
int  nova_fs_ok(void);                      /* the card is in place and free */
u32  nova_raw_keys(void); int nova_running(void);
void lx_ui_apply(void);                     /* applies cfg: colour, language, 29:59 limit */
void lx_ui_init(void);
void lx_ui_open(void);                      /* menu_open, then the language */
void lx_ui_render(u32 now);                 /* one animation step, then the whole picture into lx_frame */
#define EVF_W 1280                          /* the viewfinder shows the whole buffer, square pixels */
#define EVF_H 720
enum { BLIT_CHANGED = 1, BLIT_EVF = 2 };
/* picture -> both OSD buffers (a == b allowed), opaque 0xRRGGBBAA pixels, or 0 (live view visible) in the peek: 864x480 on the monitor, 1080x720
 * centred in the viewfinder. BLIT_CHANGED: only the lines changed since the last call of this kind (NOVA's task only) */
void lx_ui_blit(u32 *a, u32 *b, uptr flags);
/* frame guides over live view: output w x h, picture shown at (x, y), iw x ih */
typedef struct { int w, h, x, y, iw, ih; } lx_view;
#define CHIP_W 176                          /* pastille, reperes 720x480 (ovl.c) */
#define CHIP_H 28
int  lx_chip_on(void); int lx_chip_next(int visible); void lx_chip_render(u32 *scratch, u32 *out, int w, int h); void lx_boot_ready(void);
void lx_chip_draw(int evf); void lx_chip_erase(u32 *a, u32 *b, uptr f);
u32  lx_guides_on(void);                    /* active settings, 0 = none */
void lx_guides_draw(u32 *a, u32 *b, uptr view);   /* (uptr)&lx_view; writes only into words that are 0 (nothing from the camera) */
void lx_guides_erase(u32 *a, u32 *b, uptr view);  /* clears only our own pixels, recognised by their exact value */
