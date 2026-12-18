/* eveexpo.c — NOVA module for three exposure/timing features (GX80 firmware v1.2), pass eveEXPO,
 * findings: map/expo-timing.md.  RAM-only; every patch is verified against its original bytes before anything is
 * written; everything is undone by the *_off() calls or by a power cycle.  Freestanding: no float, no 64-bit division,
 * no unaligned access.
 *
 *   c24_set(C24_*)    4K at 24.000 / 23.976 fps, optionally full sensor width (mode-9 readout).  Call ONLY while not
 *                     recording; afterwards select the quality (qid) and leave/re-enter movie live view so the camera
 *                     rebuilds the readout from the patched tables.
 *   sscan_set(hz_x100) / sscan_off()   Synchro Scan in Creative Video mode: the sensor integration time is replaced by
 *                     1/(hz_x100/100) s while the camera's own Tv equals the anchor value captured at sscan_set().
 *   ecm_set(on, autoiso_only) + ecm_poll()   exposure compensation in M (stills M and Creative Video M).
 */
#include "plat.h"

/* ------------------------------------------------------------------ common */
#define S_BASE        0x01f600c8u        /* settings mirror */
#define D_MODE        0x01f5d410u        /* S2+0x348 recording mode (0x0d = Creative Video, 0x12 = M) */
#define S_TV          (S_BASE + 0x2bc)   /* s16 Tv APEX*256 */
#define S_ISO         (S_BASE + 0x152)   /* u8, 0 = AUTO */
#define S_EC          (S_BASE + 0x2b6)   /* u8 EC index, 15 = 0 EV */
#define FN_EC_SET     0x00366338u        /* EC setter (UI task) */
#define FN_QID_SET    0x0036c134u        /* quality setter (UI task) */

typedef struct { u32 addr; u8 n; u8 code; u8 orig[4]; u8 val[4]; } patch_t;

static int same(u32 a, const u8 *b, u32 n) { u32 i; for (i = 0; i < n; i++) if (p_peek8(a + i) != b[i]) return 0; return 1; }
static void put(const patch_t *p, const u8 *b)
{
    if (p->code) { p_code_patch(p->addr, b, p->n); return; }
    { u32 i; for (i = 0; i < p->n; i++) p_poke8(p->addr + i, b[i]); }
}
static int check_all(const patch_t *t, u32 n, int want_orig)
{ u32 i; for (i = 0; i < n; i++) if (!same(t[i].addr, want_orig ? t[i].orig : t[i].val, t[i].n)) return 0; return 1; }

/* ------------------------------------------------------------------ 1. cinema 24 */
enum { C24_OFF = 0, C24_2400_CROP = 1, C24_2398_FW = 2, C24_2400_FW = 3 };

/* group A: qid 0x27 (4K 100M 24.00p, key 0x8d, encoder entry 19) gets rate code 0 (24p class) -> camera id 0x0b
 * (mode-8 row) instead of 0x0a (mode 7 @29.97).  RAM .data qid record 0x01d792a4 (+0xc). */
/* [video-fix 2] build 5 on the camera: the queued setter ran but S+0x1db did not stay 0x27 (hidden qid not kept).
 * 24.00p is now reached WITHOUT qid 0x27: the accepted qid 0x28 (key 0x79 -> encoder entry 24, NTSC and PAL) stays
 * selected and entry 24 is relabelled to the values of entry 19 (key 0x8d, 24.00p): the two entries differ ONLY in
 * w7 frame-rate code (5 = 23.976 -> 4 = 24.00) and w16 timescale denominator (1001 -> 1000) (RAM .data, CERTAIN by
 * dump). With the sensor retimed to 24.000 (PT8 crop / NEWREC full width) file and sensor agree exactly. */
/* [video-fix 4] relabelling encoder entry 24 alone left key 0x79's engine mode 44 with its other 23.976 per-mode
 * structures (the same mismatch that hung the 4:3 24p open gate in build 6). Instead the engine key table row of key
 * 0x79 (postboot2 0x1037af0 {0x79, 44, 44}) is re-pointed to mode 39 = the firmware's own 4K 24.00p mode (key 0x8d,
 * entry 19, all 13 per-mode structures native; differs from 44 only in rate fields). */
static const patch_t PE24[] = {
    { 0x01037af4, 4, 0, {44,0,0,0}, {39,0,0,0} },
    { 0x01037af8, 4, 0, {44,0,0,0}, {39,0,0,0} },
};
static const patch_t PA[] = {
    { 0x01d792b0, 4, 0, {1,0,0,0}, {0,0,0,0} },
};
/* group T8: retime the mode-8 "23.98" timing record 0x6ba414 to 24.000: frame clocks (VD-1)*H + L at 66 MHz:
 * 3570*770 + 1100 = 2 750 000 -> 24.000000 Hz (stock 3574*770 + 770 = 2 752 750 -> 23.976).  +VD/4 fields of its
 * sub-table 0x6ba2c0 (+0x46, +0x108): 893 -> 892. */
static const patch_t PT8[] = {
    { 0x006ba41e, 2, 0, {0x02,0x03}, {0x4c,0x04} },      /* L  770  -> 1100 */
    { 0x006ba420, 2, 0, {0xf7,0x0d}, {0xf3,0x0d} },      /* VD 3575 -> 3571 */
    { 0x006ba306, 2, 0, {0x7d,0x03}, {0x7c,0x03} },
    { 0x006ba3c8, 2, 0, {0x7d,0x03}, {0x7c,0x03} },
};
/* group FW: full width.  F=0 camera id 0x0b -> 0x0d (code, line 0x2809c0), NTSC group-1 row 14 (id 0x0d) -> new LVM 35
 * delivering 24, LVM 35 = (sensor mode 9, 24, 2398, {3,1}), timing-table row 21 (terminator; row 22 is a second
 * terminator) = (mode 9, 2398, NEWREC).  The pointer word is filled at run time. */
static patch_t PFW[] = {
    { 0x00280a00, 2, 1, {0x0b,0x20},           {0x0d,0x20} },
    { 0x006b5a28, 4, 0, {0x21,0,0,0},          {0x23,0,0,0} },        /* row 14 LVM 33 -> 35 */
    { 0x006b5a2c, 4, 0, {0x1e,0,0,0},          {0x18,0,0,0} },        /* row 14 f12 30 -> 24 */
    { 0x006b5c50, 4, 0, {0xff,0xff,0,0},       {9,0,0,0} },           /* LVM35 sensor mode */
    { 0x006b5cee, 2, 0, {0xff,0xff},           {24,0} },              /* LVM35 nominal fps */
    { 0x006b5d60, 2, 0, {0xff,0xff},           {0x5e,0x09} },         /* LVM35 fps*100 = 2398 */
    { 0x006b5ea4, 4, 0, {0xff,0xff,0,0},       {3,0,0,0} },
    { 0x006b5ea8, 4, 0, {0xff,0xff,0,0},       {1,0,0,0} },
    /* [video-fix] per-LVM sensor drive id table 0x6b5f54 (getter 0x2812b8 -> 0x106156/0x106122): index 35 is 0xffff in
     * stock firmware, so LVM 35 had NO sensor drive id -> the night-4 23.98p full-width clip (P1830547) was garbage.
     * Give LVM 35 the id of the stock mode-9 29.97 LVM 33 (0x40000024, stock 4K Photo): same readout, only VD longer. */
    { 0x006b5fe0, 4, 0, {0xff,0xff,0,0},       {0x24,0,0,0x40} },
    { 0x006ba8d0, 4, 0, {0x0a,0,0,0},          {9,0,0,0} },           /* timing row 21: mode */
    { 0x006ba8d4, 4, 0, {0,0,0,0},             {0x5e,0x09,0,0} },     /* fps*100 2398 */
    { 0x006ba8d8, 4, 0, {0x94,0x97,0x6b,0x00}, {0,0,0,0} },           /* -> NEWREC (filled in c24_set) */
};
#define N(a) (sizeof(a) / sizeof((a)[0]))

static u32 newrec[0x3c / 4];             /* timing record (mode 9, 24p) */
static u32 newsub[0x154 / 4];            /* its sub-table */
static int c24_state;
/* [video-fix] the quality setter runs LATER in the UI task (p_ui_call only queues it). The old c24_poll looked at the
 * qid 150 ms later, found the old value and undid everything -> "the option deselects itself". Now: wait for the queued
 * job to finish, then give the setter 1.5 s to show up in S+0x1db before deciding. */
int ui_wait(int ticket, u32 timeout_ms, u32 *ret, void (*sleep_ms)(u32));     /* native.c */
static int c24_ticket, c24_armed; static u8 c24_want; static u32 c24_t0;
static int c24_reason;                   /* why the last automatic undo happened (C24R_*), read by feat.c */

static void cp_words(u32 *dst, u32 src, u32 bytes) { u32 i; for (i = 0; i < bytes / 4; i++) dst[i] = p_peek32(src + 4 * i); }
static void set16(u32 *base, u32 off, u16 v)                       /* aligned halfword store into a word array */
{ u32 w = base[off >> 2]; if (off & 2) w = (w & 0x0000ffffu) | ((u32)v << 16); else w = (w & 0xffff0000u) | v; base[off >> 2] = w; }
static u16 get16(u32 a) { return p_peek16(a); }

static void build_newrec(int exact24)
{
    static const u16 rate_off[] = { 0x10, 0x1a, 0x1c, 0x1e, 0x2a, 0x34, 0x46, 0x4a, 0xea, 0xf4, 0x100, 0x108 };
    u32 i;
    cp_words(newsub, 0x006ba4b4, 0x154);                 /* mode-9 29.97 sub-table (window fields of mode 9) */
    for (i = 0; i < N(rate_off); i++)                    /* + the 12 rate fields of the mode-8 23.98 sub-table */
        set16(newsub, rate_off[i], get16(0x006ba2c0 + rate_off[i]));
    if (exact24) { set16(newsub, 0x46, 892); set16(newsub, 0x108, 892); }
    cp_words(newrec, 0x006ba75c, 0x3c);                  /* mode-9 29.97 record */
    set16(newrec, 0x08, 770);                            /* H */
    set16(newrec, 0x0a, exact24 ? 1100 : 770);           /* L */
    set16(newrec, 0x0c, exact24 ? 3571 : 3575);          /* VD */
    newrec[0x1c / 4] = (u32)newsub;                      /* sub-table pointer ([14..15]) */
}

static int not_recording_ok(void) { return !p_recording(); }

/* return codes of c24_set (feat.c turns each into its own message) */
#define C24E_REC     -1   /* recording */
#define C24E_PA      -2   /* engine key row of key 0x79 (postboot2 0x1037af4/8) not stock */
#define C24E_PT8     -3   /* mode-8 timing record 0x6ba41e/0x6ba420/0x6ba306/0x6ba3c8 not stock */
#define C24E_PFW     -4   /* full-width tables (id code 0x280a00, row 14, LVM 35, sensor id, timing row 21) not stock */
#define C24E_TERM    -5   /* timing row 22 (0x6ba8dc) is not a terminator */
#define C24E_UI      -6   /* the UI-task call queue is unavailable (quality could not be selected) */
#define C24E_ASPECT  -7   /* full width needs the still Aspect Ratio 16:9 */
#define C24E_QID     -8   /* [video-fix 2] Rec Quality must already be 4K 24p (qid 0x28): a NOVA-queued quality change
                           * did not stick on the camera (build 5), so the user picks 4K 24p in the camera menu */
static int first_bad(const patch_t *t, u32 n) { u32 i; for (i = 0; i < n; i++) if (!same(t[i].addr, t[i].orig, t[i].n)) return (int)i; return -1; }
int c24_bad_index;                       /* index of the first non-stock patch site in the failing group (diagnostics) */
int c24_set(int mode)
{
    u32 i;
#ifdef NOVA_G80
    /* G80: native 4K 24p; the GX80 timing / LVM / engine-key sites are not verified on the G80 (some map to unrelated
     * code), so only OFF is accepted. */
    if (mode != C24_OFF) return C24E_PA;
#endif
    if (!not_recording_ok()) return C24E_REC;
    if ((mode == C24_2398_FW || mode == C24_2400_FW) && (p_peek16(0x01f5d0c8u + 0x34e) & 0xf00) != 0x300u)
        return C24E_ASPECT;              /* the mode-9 capture window follows the still aspect (open-gate.md 2.1) */
    /* restore whatever is active */
    if (c24_state != C24_OFF) {
        if (p_peek8(S_BASE + 0x1db) == 0x27) p_ui_call(FN_QID_SET | 1, 0x28, 0, 0, 0); /* never leave hidden qid 0x27 */
        if (c24_state == C24_2400_CROP || c24_state == C24_2400_FW) {
            for (i = 0; i < N(PE24); i++) put(&PE24[i], PE24[i].orig);
            for (i = 0; i < N(PA); i++) if (!same(PA[i].addr, PA[i].orig, PA[i].n)) put(&PA[i], PA[i].orig);   /* older builds */
        }
        if (c24_state == C24_2400_CROP) for (i = 0; i < N(PT8); i++) put(&PT8[i], PT8[i].orig);
        if (c24_state == C24_2398_FW || c24_state == C24_2400_FW) for (i = N(PFW); i-- > 0;) put(&PFW[i], PFW[i].orig);
        c24_state = C24_OFF;
    }
    c24_ticket = 0; c24_armed = 0;
    if (mode == C24_OFF) return 0;
    if (p_peek8(S_BASE + 0x1db) != 0x28) return C24E_QID;
    if ((c24_bad_index = first_bad(PE24, N(PE24))) >= 0) return C24E_PA;      /* encoder entry 24 not stock */
    if ((c24_bad_index = first_bad(PT8, N(PT8))) >= 0) return C24E_PT8;
    PFW[N(PFW) - 1].val[0] = 0; PFW[N(PFW) - 1].val[1] = 0; PFW[N(PFW) - 1].val[2] = 0; PFW[N(PFW) - 1].val[3] = 0;
    if ((c24_bad_index = first_bad(PFW, N(PFW))) >= 0) return C24E_PFW;
    if (p_peek32(0x006ba8dc) != 0x0a) return C24E_TERM;  /* row 22 must stay a terminator */
    if (mode == C24_2400_CROP) {
        for (i = 0; i < N(PT8); i++) put(&PT8[i], PT8[i].val);
        for (i = 0; i < N(PE24); i++) put(&PE24[i], PE24[i].val);
    } else {
        u32 r;
        build_newrec(mode == C24_2400_FW);
        r = (u32)newrec;
        PFW[N(PFW) - 1].val[0] = (u8)r; PFW[N(PFW) - 1].val[1] = (u8)(r >> 8);
        PFW[N(PFW) - 1].val[2] = (u8)(r >> 16); PFW[N(PFW) - 1].val[3] = (u8)(r >> 24);
        for (i = 1; i < N(PFW); i++) put(&PFW[i], PFW[i].val);   /* data first, the id switch last */
        put(&PFW[0], PFW[0].val);
        if (mode == C24_2400_FW) for (i = 0; i < N(PE24); i++) put(&PE24[i], PE24[i].val);
    }
    c24_state = mode;
    /* select the quality in the UI task: 0x28 = 4K 24p (key 0x79, entry 24; relabelled 24.00 for the 24.00p modes) */
    c24_want = 0x28;                     /* [video-fix 2] every mode keeps the camera's own 4K 24p quality */
    c24_t0 = p_ticks(); c24_reason = 0;
    c24_armed = p_peek8(S_BASE + 0x1db) == c24_want;
    if (!c24_armed) {
        c24_ticket = p_ui_call(FN_QID_SET | 1, c24_want, 0, 0, 0);
        if (c24_ticket <= 0) { c24_ticket = 0; c24_set(C24_OFF); return C24E_UI; }
    }
    return 0;
}
int c24_state_get(void) { return c24_state; }
/* [video-fix 7] in-camera playback keys on ONE byte of the Panasonic maker atom (moov/udta/PANA): after the quality
 * tag `03 'Q23' 1e 00 00 00 32 [XY]` the high nibble of XY is the rate class (7 59.94, 4 29.97, 2 24.00, 1 23.976).
 * Owner test: P1830553 with only XY 0x22 -> 0x12 plays in camera (container still 24/1). The writer of XY was not
 * located, so NOVA fixes its own 24.00p files after the camera has closed them: 3 s after a recording made with a
 * 24.00p mode ends, the last file (last-shot id 0x03e213e0, same DCF path as g9_rating) is scanned in its first 64 KiB
 * (moov is written at the start) and that one byte is rewritten 0x22 -> 0x12 in place (fs_seek + 1-byte fs_write).
 * Only an exact pattern match with XY == 0x22 is written; nothing else in the file changes. */
int g9_rating_dcf_path(char *dst, u32 cap, int folder, const char *suffix5, int file, const char *ext);
u32 g9r_last_shot_id(void); u32 g9r_suffix_addr(void);
int g9r_io_open_rw(const char *path); int g9r_io_seek(u32 off); int g9r_io_write(const void *src, u32 len); void g9r_io_close(void);
extern char nova_scratch[];
static int fix_wasrec;
char c24_fixed[40];                       /* last file actually fixed (for the toast) */
char c24_fix_path[40];
/* read n bytes at file offset off of the open p_fopen stream */
static int rd_at(u32 off, u8 *dst, u32 n) { return p_fseek(off) == 0 && p_fread(dst, n) == (int)n ? 0 : -1; }
static u32 be32(const u8 *b) { return (u32)b[0] << 24 | (u32)b[1] << 16 | (u32)b[2] << 8 | b[3]; }
/* walk ftyp -> moov -> udta -> PANA (moov is at the file start, but the udta/PANA box follows the sample tables, so its
 * offset grows with the clip length: 0x1eed at 12 s, 0x43e1 at 28 s, ~1 MiB at 30 min) and return the offset of the
 * rate byte after `03 'Q' x x 1e 00 00 00 32`; *val = that byte. <0: not found. */
static u32 pana_at;                           /* file offset of the PANA box (its size word) */
static u8 pana_hdr, pana_tag[4];              /* box byte +8 ('H' consumer / 'J' key-0x94) and the 4-byte tag record */
static int find_rate_byte(u32 *val)
{
    u8 h[8]; u32 pos = 0, end;
    if (rd_at(0, h, 8)) return -1;
    pos = be32(h);                                            /* skip ftyp */
    if (rd_at(pos, h, 8) || h[4] != 'm' || h[5] != 'o' || h[6] != 'o' || h[7] != 'v') return -1;
    end = pos + be32(h); pos += 8;
    for (int depth = 0; pos + 8 <= end; ) {
        if (rd_at(pos, h, 8)) return -1;
        u32 sz = be32(h); if (sz < 8) return -1;
        if (h[4] == 'u' && h[5] == 'd' && h[6] == 't' && h[7] == 'a' && depth == 0) { end = pos + sz; pos += 8; depth = 1; continue; }
        if (h[4] == 'P' && h[5] == 'A' && h[6] == 'N' && h[7] == 'A' && depth == 1) {
            u8 *b = (u8 *)nova_scratch; u32 n = sz - 8 < 512 ? sz - 8 : 512;
            if (rd_at(pos + 8, b, n)) return -1;
            /* [video-fix 16] quality tags are 3 chars 'Q..' (QFH, Q23, QSD) or 'M..' (M24, M60 — FHD 60p uses M60, the
             * key-0x94 4:3 24.00p file had no Q tag: dbg -3) */
            /* [video-fix 17] owner file P1840061 (key 0x94): `02 'FB' 1e 00 00 00 32 21` — a length-prefixed tag of any
             * length (1..4 upper-case/digit chars), then 1e 00 00 00 32, then the rate byte */
            /* the tag field is 3 bytes after the length byte, zero-padded ('FB\0'), then 1e 00 00 00 32 <rate> */
            for (u32 i = 0; i + 10 <= n; i++) {
                u32 L = b[i], k, ok = L >= 1 && L <= 3;
                for (k = 1; ok && k <= 3; k++) { u8 c = b[i + k]; ok = k <= L ? ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) : c == 0; }
                if (ok && b[i + 4] == 0x1e && b[i + 5] == 0 && b[i + 6] == 0 && b[i + 7] == 0 && b[i + 8] == 0x32) {
                    *val = b[i + 9]; pana_at = pos; pana_hdr = b[0];
                    for (k = 0; k < 4; k++) pana_tag[k] = b[i + k];
                    return (int)(pos + 8 + i + 9);
                }
            }
            return -3;
        }
        pos += sz;
    }
    return -4;
}
volatile int c24_fix_dbg[8];                  /* for USB reads: last id, tried file numbers' results, final code */
/* b32: post-record repair of clips recorded in a hidden "pro" (LPCM) FHD quality. The camera's muxer writes the audio
 * track's sample table as stsd ('twos'), a 'free' box declared 11 bytes, then N stray bytes that belong to no box, then
 * stts/stsc/stsz/co64 -- and none of the enclosing sizes (stbl, minf, mdia, trak, moov) count those N bytes, so the
 * camera's strict parser refuses the file ("cannot be played"); PC players skip the gap. Fix, in place, only after the
 * exact defect is confirmed (b33): the tables and udta are moved back by N and the top-level 'free' box after moov grows
 * by N (the PANA box's offset table and every box size then match the bytes; mdat does not move). Verified on the PC with dumps/hiddenfhd_b31_clip.MP4
 * (N = 0x28) -> dumps/hiddenfhd_b31_fixed.MP4: box tree consistent, decodes cleanly.
 * Returns 1 fixed, 2 already consistent, 0 not this defect / not ours, <0 error. */
int c24_fix_extra;                                /* set by feat.c while a hidden quality is selected */
int c24_fix_fhd;                                  /* last repair was a hidden-quality (LPCM) clip: the toast says so */
/* b35 (hardware b34: the fixer never ran after a battery boot): the trigger no longer depends on NOVA's option. During
 * every recording the quality actually in use (recording selection S2+0x8f5) is sampled; if it is a hidden "pro" FHD id
 * the repair runs after that recording, with that id (frame rate for the tag). */
static int fhd_rec_id;
#ifdef NOVA_G80
/* port13 G80: the same 8 hidden qualities have G80 ids (feat.c VQ_ID); recording selection S2+0x971 (setter 0x334ad8).
 * The muxer defect is the same (P1080044: N = 0x28 after the audio stsd's 'free'; PC repair decodes all audio). */
static int fhd_is_hidden(int q) { q &= 0x7f; return (q >= 0x2f && q <= 0x34) || q == 0x39 || q == 0x3a; }
#define FHD_REC_SEL (0x01f5d0c8u + 0x971u)               /* G80 S2 + 0x971 (the base literal becomes 0x1f87f28 in the rewrite) */
#else
static int fhd_is_hidden(int q) { q &= 0x7f; return q == 0x2a || q == 0x2b || q == 0x2c || q == 0x2d || q == 0x2e || q == 0x2f || q == 0x34 || q == 0x35; }
#define FHD_REC_SEL (0x01f5d0c8u + 0x8f5)
#endif
volatile int fhd_fix_dbg[6];                      /* last N, files fixed, last result, last moov offset, last stbl offset, already ok */
static u32 rd_be(u32 off) { u8 b[4]; return rd_at(off, b, 4) ? 0xffffffffu : be32(b); }
static int is_type(const u8 *t) { for (int i = 0; i < 4; i++) if (t[i] < 0x20 || t[i] > 0x7e) return 0; return 1; }
static int box_at(u32 off, u32 *sz, u8 *t) { u8 h[8]; if (rd_at(off, h, 8)) return -1; *sz = be32(h); for (int i = 0; i < 4; i++) t[i] = h[4 + i]; return 0; }
static int fix_fhd(void)
{
    u8 t[4]; u32 ft, moov, msz, M_end;
    if (p_fopen(c24_fix_path) != 0) return -2;
    int rc = 0;
    if (box_at(0, &ft, t) || t[0] != 'f' || t[1] != 't' || t[2] != 'y' || t[3] != 'p') goto out;
    moov = ft; if (box_at(moov, &msz, t) || t[0] != 'm' || t[1] != 'o' || t[2] != 'o' || t[3] != 'v') goto out;
    M_end = moov + msz;
    for (u32 tr = moov + 8; tr + 8 <= M_end; ) {                 /* each trak */
        u32 tsz; if (box_at(tr, &tsz, t) || tsz < 8) break;
        if (t[0] == 't' && t[1] == 'r' && t[2] == 'a' && t[3] == 'k') {
            u32 lv[3] = {0, 0, 0}, lvsz[3] = {0, 0, 0}, p = tr + 8, e = tr + tsz; int depth = 0;
            static const char *const NAME[3] = { "mdia", "minf", "stbl" };
            while (depth < 3 && p + 8 <= e) {                      /* trak -> mdia -> minf -> stbl */
                u32 bs; if (box_at(p, &bs, t) || bs < 8) break;
                if (t[0] == (u8)NAME[depth][0] && t[1] == (u8)NAME[depth][1] && t[2] == (u8)NAME[depth][2] && t[3] == (u8)NAME[depth][3]) { lv[depth] = p; lvsz[depth] = bs; e = p + bs; p += 8; depth++; }
                else p += bs;
            }
            if (depth == 3) {                                      /* walk the stbl children */
                u32 q = lv[2] + 8, se = lv[2] + lvsz[2], last_free = 0;
                while (q + 8 <= se + 64) {
                    u32 bs; if (box_at(q, &bs, t)) break;
                    if (is_type(t) && bs >= 8) { if (t[0] == 'f' && t[1] == 'r' && t[2] == 'e' && t[3] == 'e') last_free = q; else last_free = 0;
                        if (q + bs == se) break; q += bs; continue; }
                    /* not a box: the defect only if it directly follows a 'free' box; find the next real box */
                    if (!last_free || q > se) { rc = 0; goto next; }
                    u32 n = 0;
                    for (u32 g = 4; g <= 64; g += 4) { u32 b2; u8 t2[4]; if (box_at(q + g, &b2, t2)) break;
                        if ((t2[0] == 's' && t2[1] == 't' && t2[2] == 't' && t2[3] == 's') || (t2[0] == 's' && t2[1] == 't' && t2[2] == 's' && t2[3] == 'c')) { n = g; break; } }
                    if (!n) { rc = 0; goto next; }
                    /* the children must now end exactly at the declared stbl end + n, and moov at M_end + n */
                    u32 r = q + n, bsz;
                    while (r < se + n) { if (box_at(r, &bsz, t) || !is_type(t) || bsz < 8) break; r += bsz; }
                    if (r != se + n) { rc = 0; goto next; }
                    { u8 t3[4]; u32 b3; if (box_at(M_end + n, &b3, t3) || !is_type(t3)) { rc = 0; goto next; } }
                    /* b33: the muxer's own box sizes AND the offset table in the PANA box (absolute offsets of the
                     * sample tables, read by the camera's player) both describe the file without these N bytes: so
                     * the tables + udta are moved back by N (nothing else moves: the top-level 'free' box after moov
                     * grows by N, mdat and every chunk offset stay). b32's size-only repair broke the PANA offsets. */
                    u32 L = M_end - q;                                 /* bytes from q+n .. M_end+n */
                    u32 tsz2; u8 tt[4]; if (box_at(M_end + n, &tsz2, tt) || tt[0] != 'f' || tt[1] != 'r' || tt[2] != 'e' || tt[3] != 'e' || tsz2 < 8) { rc = 0; goto next; }
                    u32 wl; u8 *w = (u8 *)p_scratch(&wl);
                    if (L > wl || L == 0) { p_fclose(); fhd_fix_dbg[2] = -7; return -7; }
                    for (u32 o = 0; o < L; ) { u32 c = L - o > 0x8000u ? 0x8000u : L - o; if (rd_at(q + n + o, w + o, c)) { p_fclose(); return -2; } o += c; }
                    p_fclose();
                    if (g9r_io_open_rw(c24_fix_path) != 0) return -5;
                    int ok = g9r_io_seek(q) == 0;
                    for (u32 o = 0; ok && o < L; ) { u32 c = L - o > 0x8000u ? 0x8000u : L - o; ok = g9r_io_write(w + o, c) == (int)c; o += c; }
                    { u32 v = tsz2 + n; u8 b[8] = { (u8)(v >> 24), (u8)(v >> 16), (u8)(v >> 8), (u8)v, 'f', 'r', 'e', 'e' };
                      ok = ok && g9r_io_seek(M_end) == 0 && g9r_io_write(b, 8) == 8; }
                    g9r_io_close();
                    fhd_fix_dbg[0] = (int)n; fhd_fix_dbg[3] = (int)moov; fhd_fix_dbg[4] = (int)lv[2];
                    if (ok) fhd_fix_dbg[1]++;
                    return ok ? 1 : -6;
                }
            }
        }
next:   tr += tsz;
    }
    rc = 2;                                                        /* b38: consistent file; the pro PANA header stays as recorded */
out:
    p_fclose();
    if (rc == 2) fhd_fix_dbg[5]++;
    return rc;
}
static int fix_one(void)                      /* c24_fix_path set: 1 fixed, 2 already, 0 not ours, <0 error */
{
    if (p_fopen(c24_fix_path) != 0) return -2;
    u32 v = 0; int at = find_rate_byte(&v); p_fclose();
    if (at < 0) return at;
    /* [video-fix 18] owner's in-place edits on the camera (key-0x94 4:3 files): playable only with ALL of
     *   PANA box +8: 0x4a 'J' -> 0x48 'H'   (consumer clips carry 'H'),
     *   tag record `02 'FB' 00` -> `03 'QSD'` (the 4:3 tag of the playable 30p open-gate clips),
     *   rate byte class 2 -> 1 (0x21 -> 0x11),
     * and nothing else (box +0x4570 left alone). 16:9 consumer files ('H'): only 0x22 -> 0x12 (proven). The 23.976
     * key-0x94 flavour (rate 0x11, 'J', 'FB') gets the same 'H' + 'QSD' rewrite. */
    int key94 = pana_hdr == 0x4a;
    if (!key94) {
        if ((v >> 4) != 2) return (v >> 4) == 1 ? 2 : 0;
        u8 b = (u8)((v & 0x0f) | 0x10);
        if (g9r_io_open_rw(c24_fix_path) != 0) return -5;
        int r = (g9r_io_seek((u32)at) == 0 && g9r_io_write(&b, 1) == 1) ? 1 : -6; g9r_io_close();
        return r;
    }
    if ((v >> 4) != 2 && (v >> 4) != 1) return 0;
    static const u8 qsd[4] = { 3, 'Q', 'S', 'D' };
    u8 h = 0x48, rb = (u8)((v & 0x0f) | 0x10);
    if (g9r_io_open_rw(c24_fix_path) != 0) return -5;
    int r = g9r_io_seek(pana_at + 8) == 0 && g9r_io_write(&h, 1) == 1
         && g9r_io_seek((u32)at - 9) == 0 && g9r_io_write(qsd, 4) == 4
         && g9r_io_seek((u32)at) == 0 && g9r_io_write(&rb, 1) == 1 ? 1 : -6;
    g9r_io_close();
    return r;
}
static int c24_fix_file(void)
{
    char suf[6]; u32 id = g9r_last_shot_id(), i; int res = 0, opened = 0;   /* b20: -2 when no candidate file could be opened */
    /* the last-shot counter may lag/lead the movie number; a new folder starts at file 1 (184_PANA after 183's 9993) */
    static const signed char try_d[] = { -1, 0, 1, -2, 2 };   /* owner: the counter holds the NEXT number after a movie */
    for (i = 0; i < 5; i++) { u8 c = p_peek8(g9r_suffix_addr() + i); if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_')) return -1; suf[i] = (char)c; }
    suf[5] = 0; c24_fix_dbg[0] = (int)id;
    for (u32 k = 0; k < sizeof try_d + 2; k++) {
        int folder = (int)(id >> 16), file;
        if (k < sizeof try_d) file = (int)(id & 0xffff) + try_d[k]; else { folder++; file = (int)(k - sizeof try_d) + 1; }
        if (file < 1 || file > 9999 || folder > 999) continue;
        if (g9_rating_dcf_path(c24_fix_path, sizeof c24_fix_path, folder, suf, file, "MP4") < 0) continue;
        int fhd = fhd_rec_id || c24_fix_extra; c24_fix_fhd = fhd; int r = fhd ? fix_fhd() : fix_one(); if (k < 5) c24_fix_dbg[1 + k] = r; if (fhd) fhd_fix_dbg[2] = r; if (r != -2) opened = 1;
        if (r == 1) { res = 1; for (u32 j = 0; j < sizeof c24_fixed; j++) c24_fixed[j] = c24_fix_path[j]; }
        else if ((r == -5 || r == -6) && res != 1) res = r;
    }
    return res == 0 && !opened ? -2 : res;
}
/* NOVA's slow loop: returns 0 nothing, 1 fixed, 2 already 0x12, <0 failure (-1 path, -2 open, -3/-4 no marker, -5/-6 write) */
int p_plain_shooting(void);
/* b20 (hardware freeze, dumps/b4_hw/stack_e34.bin): NOVA's task was blocked inside the firmware's file system (fs_read
 * 0x317888 called from c24_fix_file) while the camera was recovering a recording it had stopped itself (card too slow)
 * and switching to playback; the 5 s fallback sweep had run 196 times, every open failing (-2). Rules now:
 *  - only after a recording that ended normally: the recording flag dropped AND the camera is back on its plain shooting
 *    screen (UI app 1, screen 0x1001) and has stayed there FIX_SETTLE_MS -- never in playback, on a warning/error screen,
 *    or during the mode change; leaving the shooting screen ends the attempt;
 *  - a bounded burst (at most FIX_TRIES opens, 0.5 s apart), stopped by FIX_OPEN_FAILS consecutive open failures;
 *  - no periodic sweep any more; after FIX_BAD_BURSTS bursts without success the fixer is off until the next start. */
#define FIX_SETTLE_MS  2000u
#define FIX_TRIES      6
#define FIX_OPEN_FAILS 3
#define FIX_BAD_BURSTS 3
int c24_fix_off;
int c24_fix_poll(void)
{
    static u32 active_until, settle_from, next_try; static int pending, tries, open_fails, fixed_once, bad_bursts;
    u32 now = p_ticks();
    extern int og_is24c(void);
    extern int og_is24c23(void);
    int on = c24_state == C24_2400_CROP || c24_state == C24_2400_FW || og_is24c() || og_is24c23() || c24_fix_extra;   /* + open gate via key 0x94; b32: + hidden FHD repair */
    if (on) active_until = now + 120000u;
    if (c24_fix_off) return 0;
    if (p_recording()) { int q = p_peek8(FHD_REC_SEL); if (!fix_wasrec) fhd_rec_id = 0; if (fhd_is_hidden(q)) fhd_rec_id = q; fix_wasrec = 1; pending = 0; return 0; }
    if (fix_wasrec) { fix_wasrec = 0; if (on || fhd_rec_id || (int)(active_until - now) > 0) { pending = 1; settle_from = 0; tries = 0; open_fails = 0; fixed_once = 0; } }
    { static int boot_check; if (!boot_check && c24_fix_extra) { boot_check = 1; pending = 1; settle_from = 0; tries = 0; open_fails = 0; fixed_once = 0; } }   /* once per start:
                                                                  the last clip, if the camera went off before its repair ran (only the muxer defect is changed) */
    if (!pending) return 0;
    if (!p_plain_shooting()) { settle_from = 0; return 0; }   /* playback / warning screen / mode change: wait (owner, 12 Dec 2026: a clip
                                                                  checked in playback first was never repaired after the old 30 s limit) */
    if (!settle_from) { settle_from = now ? now : 1; next_try = now + FIX_SETTLE_MS; return 0; }
    if ((int)(next_try - now) > 0) return 0;
    int r = c24_fix_file(); c24_fix_dbg[6] = r; c24_fix_dbg[7]++; tries++;
    next_try = now + (r == 1 ? 1000u : 500u);
    open_fails = r == -2 ? open_fails + 1 : 0;
    int end = 0;
    if (r == 1) { fixed_once = 1; return 1; }                  /* toast now, re-check in 1 s */
    if (r == 2 && fixed_once) end = 1;                         /* still fixed after the close: done */
    else if (r == -5 || r == -6) end = 2;                      /* write refused */
    else if (open_fails >= FIX_OPEN_FAILS || tries >= FIX_TRIES) end = 3;
    if (end) { pending = 0; if (end != 1 && !fixed_once && ++bad_bursts >= FIX_BAD_BURSTS) c24_fix_off = 1; if (end == 1) bad_bursts = 0; }
    return end == 2 ? r : 0;
}
/* [video-fix 3] the full-width sensor set alone (no aspect check, no quality change, c24_state untouched) for the
 * 24p open gate (opengate.c). on: 1 apply (exact24: 24.000 NEWREC), 0 restore. <0: refused, nothing written. */
/* [video-fix 19] FULL SENSOR HEIGHT (experimental, open gate variant D): the readout geometry descriptors of sensor
 * modes 1 (full stills readout, fast line 770 clocks) and 9 (4K Photo) are identical except the total height (3534 vs
 * 2768 rows; descriptors 0x6b8d44 / 0x6ba450, CERTAIN dump compare) — same format tag 0x2104, same line length. So
 * the 24p readout (LVM 35 + timing row 21) is given sensor mode 1 instead of 9: the capture-window builder then sees
 * the full 4644x3506 effective area and the 4:3 request gives the full 4592x3448 window -> resizer -> 3328x2496.
 * The timing record stays the movie-class mode-9 record (VD 3575/3571 at 23.976/24.000: 3534 rows read in 41.2 ms of
 * the 41.7 ms frame, 41 lines blanking — tight, GUESS). The record's sub-table window fields are extrapolated from
 * modes 7 (h 2366) and 9 (h 2720) to h = 3472 (all fields linear in h in the two modes): +0x6 18, +0xc 3472,
 * +0x24 256, +0x106/+0x13c 868, +0x10e 2, +0x110 874, +0x112 3154 (GUESS). Unknown: whether the sensor delivers rows
 * beyond its mode-9 window when only the TG/FE are told so (the sensor drive id stays 0x40000024): if not, the
 * extra rows come out black/garbage — RAM only, no damage. */
int c24_full;                                     /* set by opengate.c before c24_fw_raw(1, ..) */
static void full_height_patch(void)
{
    /* [video-fix 22] h 3472 -> 3488: the 4:3 capture window ends at readout row 30 + 3448 = 3478 > 3472 */
    set16(newsub, 0x06, 18); set16(newsub, 0x0c, 3488); set16(newsub, 0x24, 244);
    set16(newsub, 0x106, 872); set16(newsub, 0x13c, 872); set16(newsub, 0x10e, 2);
    set16(newsub, 0x110, 878); set16(newsub, 0x112, 3166);
}
int c24_fw_raw(int on, int exact24)
{
    u32 i, r;
    if (!on) { for (i = N(PFW); i-- > 0;) put(&PFW[i], PFW[i].orig); return 0; }
    if (c24_state != C24_OFF) return -9;
    if (p_recording()) return C24E_REC;
    PFW[N(PFW) - 1].val[0] = 0; PFW[N(PFW) - 1].val[1] = 0; PFW[N(PFW) - 1].val[2] = 0; PFW[N(PFW) - 1].val[3] = 0;
    if ((c24_bad_index = first_bad(PFW, N(PFW))) >= 0) return C24E_PFW;
    if (p_peek32(0x006ba8dc) != 0x0a) return C24E_TERM;
    build_newrec(exact24);
    if (c24_full == 1) full_height_patch();
    r = (u32)newrec;
    PFW[N(PFW) - 1].val[0] = (u8)r; PFW[N(PFW) - 1].val[1] = (u8)(r >> 8); PFW[N(PFW) - 1].val[2] = (u8)(r >> 16); PFW[N(PFW) - 1].val[3] = (u8)(r >> 24);
    for (i = 1; i < N(PFW); i++) put(&PFW[i], PFW[i].val);
    if (c24_full) {                                   /* LVM 35 and timing row 21: sensor mode 9 -> 1 (D) / 4 (E) */
        static const u8 m[4] = { 1, 0, 0, 0 };
        p_code_patch(0x006b5c50, m, 4); p_code_patch(0x006ba8d0, m, 4);
    }
    put(&PFW[0], PFW[0].val);
    return 0;
}
int c24_is_full(void) { return p_peek32(0x006ba8d0) == 1 && p_peek32(0x006b5c50) == 1; }
int c24_reason_get(void) { int r = c24_reason; c24_reason = 0; return r; }
/* call from NOVA's slow loop: if the user picks another quality while a C24 mode is active, undo (prevents e.g.
 * 4K 30p being recorded from a 24 fps readout under C24_*_FW, which re-points the shared id-0x0d row) */
#define C24R_USER     1   /* the user picked another quality: undone */
#define C24R_REJECTED 2   /* the camera did not take the quality (setter ran, S+0x1db still differs after 1.5 s) */
#define C24R_STUCK    3   /* the queued setter never ran within 10 s */
void c24_poll(void)
{
    u8 q;
    if (c24_state == C24_OFF || p_recording()) return;
    q = p_peek8(S_BASE + 0x1db);
    if (!c24_armed) {                                   /* still waiting for our own quality change */
        if (q == c24_want) { c24_armed = 1; c24_ticket = 0; return; }
        if (c24_ticket > 0) {
            int w = ui_wait(c24_ticket, 0, 0, 0);       /* 0 done, -1 pending, -3 slot reused (= done long ago) */
            if (w == -1) { if (p_ticks() - c24_t0 > 10000u) { c24_set(C24_OFF); c24_reason = C24R_STUCK; } return; }
            c24_ticket = 0; c24_t0 = p_ticks();          /* setter finished: start the 1.5 s grace now */
            return;
        }
        if (p_ticks() - c24_t0 > 1500u) { c24_set(C24_OFF); c24_reason = C24R_REJECTED; }
        return;
    }
    if (q != c24_want) { c24_set(C24_OFF); c24_reason = C24R_USER; }
}

/* ------------------------------------------------------------------ 2. synchro scan */
/* Hook: entry of 0x28498e (Tv APEX*256 -> integration lines, args r0 = Tv, r1 = exposure-timing struct
 * {+0 H clocks, +4 VD, +0xc, +0x10 s16 offset/10ns, +0x12 line step k}).  4 bytes `10 b5 0c 46` (push {r4,lr};
 * mov r4,r1) are replaced by b.w sscan_entry (64-byte line 0x284980). */
#define HOOK_AT 0x0028498eu
/* [video-fix] Creative Video sub-mode: the live capability record copy 0x01f56a58 byte 0 = exposure mode of the record
 * (0x0b P, 0x10 A, 0x11 S, 0x12 M; Creative-Video records 0x1010b..0x10112 carry byte 2 = 1). In CV-P/A the AE moves
 * Tv every frame and sscan_poll re-anchored to it, so the override would have forced 1/hz on every AE choice (exposure
 * fight). Synchro Scan now works only in Creative Video S or M. */
#define SS_CAP 0x01f56a58u
static int ss_submode_ok(void) { u8 m = p_peek8(SS_CAP); return (m == 0x11 || m == 0x12) && p_peek8(SS_CAP + 2) == 1; }
#ifdef NOVA_G80
/* port13 G80: the rewritten D_MODE word reads 0x12 in Creative Video M (hardware, 12 Dec 2026), not 0x0d, and no byte
 * of S2 holds 0x0d there: Creative Video is taken from the capability record instead (byte 2 = 1, read 0x10112 in CV M) */
static int ss_is_cv(void) { return p_peek8(SS_CAP + 2) == 1; }
#else
static int ss_is_cv(void) { return p_peek8(D_MODE) == 0x0d; }
#endif
static const u8 HOOK_ORIG[4] = { 0x10, 0xb5, 0x0c, 0x46 };
static volatile u32 ss_hz;               /* hz*100, 0 = off */
static volatile i32 ss_anchor = 0x7fffffff;

static u32 fw_lines(i32 tv, u32 timing)  /* exact re-implementation of 0x28498e through the firmware's own helpers */
{
    u32 x = p_call(0x00282e7eu | 1, (u32)tv, 0, 0, 0);       /* Tv -> us*256 */
    u32 ns = (x >> 8) * 1000u + (((x & 0xffu) * 1000u) >> 8); /* == (x*1000)>>8 of the original (umull) */
    u32 n = p_call(0x00284936u | 1, ns, timing, 0, 0);
    u32 k = p_peek16(timing + 0x12);
    return n < k ? k : n;
}
/* lowest frequency (Hz x100) that fits in one frame of the current readout, or 0 while the exposure fits. G80 hardware
 * 17 Dec 2026: 1080 30p reads the sensor at 60 fps (VD 1001 lines), so 50 Hz (1/50 s) was cut to one frame (~1/60 s)
 * without a word and the banding stayed. sscan_need_hz() lets the UI say so. */
#ifdef NOVA_G80
static volatile u32 ss_need, ss_hit;     /* ss_hit: tick of the last frame Synchro Scan set the exposure */
#endif
u32 sscan_entry(i32 tv, u32 timing)
{
    u32 hz = ss_hz;
    i32 d = (i32)(i16)tv - (i32)(i16)ss_anchor;
    /* G80 (hardware, 17 Dec 2026): the Tv reaching this function is not always the menu value: menu 1/125 (S_TV 1792)
     * arrives as 1768 (= 1/120), while 1/500 arrives exactly. Match within half a 1/3 EV step (85/2) instead of exactly.
     * Upper bound Tv 10 (1/1024) stays: from Tv 0xa00 up the caller (v12 0x284b16 / G80 0x29b846) runs 0x2848fa
     * (G80 0x29b632), which recomputes the line count from the Tv and overwrites the override (G80 hardware 17 Dec
     * 2026: hook hit with Tv 2560 / 2646 and overriding, banding unchanged). Skipping that routine while the override
     * is active would lift the limit (not done). */
    if (d < 0) d = -d;
#ifdef NOVA_G80
    /* G80 (hardware, 17 Dec 2026): turning the Tv dial gave 1..4 frames at the dial's real shutter (dips up to -1.9 EV in
     * a 4K 24p clip), because sscan_poll re-anchors only ~5-10 times a second. In Creative Video S / M every Tv reaching
     * here is the dial's, so the override no longer waits for the anchor. */
    d = 0;
#endif
    if (hz && d <= 42 && ss_is_cv() && (i16)tv < 0xa00 && ss_submode_ok()) {
        u32 q = 1000000000u / hz, r = 1000000000u % hz;
        u32 ns = q * 100u + (r * 100u) / hz;                  /* exposure in ns, 32-bit only */
        u32 n = p_call(0x00284936u | 1, ns, timing, 0, 0);    /* the firmware's ns -> lines (ceil, offset, step) */
        u32 k = p_peek16(timing + 0x12), vd = p_peek16(timing + 4), mg = p_peek16(timing + 0xc);
        if (n < k) n = k;
#ifdef NOVA_G80
        if (vd > mg + k && n > vd - mg) {                     /* never longer than one frame (VD - 2 lines) */
            ss_need = (hz * n + (vd - mg) - 1) / (vd - mg);   /* lines scale with 1/hz: the hz that just fits */
            n = vd - mg;
        } else ss_need = 0;
#else                                                         /* GX80: image full to the byte (b25), no warning */
        if (vd > mg + k && n > vd - mg) n = vd - mg;          /* never longer than one frame (VD - 2 lines) */
#endif
#ifdef NOVA_G80
        ss_hit = p_ticks();
#endif
        return n;
    }
    return fw_lines(tv, timing);
}
#ifdef NOVA_G80
u32 sscan_need_hz(void) { return ss_hz ? ss_need : 0; }
/* 1 = Synchro Scan sets the exposure now, 0 = it is on but not acting (not Creative Video S / M, Tv past 1/1000),
 * -1 = it is on and the mode is Creative Video but not S / M (the case worth telling the user about) */
int sscan_cv(void) { return ss_is_cv(); }   /* Creative Video: where a Synchro tag means something */
int sscan_locked(void)
{
    if (!ss_hz) return 0;
    if ((u32)(p_ticks() - ss_hit) < 500u) return 1;
    return ss_is_cv() && !ss_submode_ok() ? -1 : 0;
}
#endif
static void enc_bw(u32 from, u32 to, u8 *o)                   /* Thumb-2 B.W (T4) */
{
    i32 off = (i32)(to & ~1u) - (i32)(from + 4);
    u32 s = (off >> 24) & 1, i1 = (off >> 23) & 1, i2 = (off >> 22) & 1;
    u32 j1 = (~(i1 ^ s)) & 1, j2 = (~(i2 ^ s)) & 1;
    u32 h1 = 0xf000 | (s << 10) | ((off >> 12) & 0x3ff);
    u32 h2 = 0x9000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7ff);
    o[0] = (u8)h1; o[1] = (u8)(h1 >> 8); o[2] = (u8)h2; o[3] = (u8)(h2 >> 8);
}
int sscan_set(u32 hz_x100)                /* e.g. 5030 = 1/50.30 s; valid 2400..100000 within one frame */
{
    u8 b[4];
    if (hz_x100 < 2400 || hz_x100 > 100000) return -1;
    if (!ss_is_cv()) return -2;                  /* Creative Video only (mode code 0x0d, predicate 0x2b211e) */
    if (!ss_submode_ok()) return -3;                         /* ... and its S or M exposure mode */
    ss_anchor = (i16)p_peek16(S_TV);                         /* the camera keeps showing this standard Tv */
#ifdef NOVA_G80
    ss_need = 0;
#endif
    ss_hz = hz_x100;
    if (same(HOOK_AT, HOOK_ORIG, 4)) { enc_bw(HOOK_AT, (u32)sscan_entry, b); p_code_patch(HOOK_AT, b, 4); }
    return 0;
}
void sscan_off(void)
{
    ss_hz = 0;
    if (!same(HOOK_AT, HOOK_ORIG, 4)) p_code_patch(HOOK_AT, HOOK_ORIG, 4);
}
/* re-anchor when the user turns the Tv dial while Synchro Scan is on (call from the slow loop) */
void sscan_poll(void) { if (ss_hz && ss_submode_ok() && (i16)p_peek16(S_TV) != (i16)ss_anchor) ss_anchor = (i16)p_peek16(S_TV); }

/* ------------------------------------------------------------------ 3. exposure compensation in M */
/* Capability record copy of the current mode at 0x01f56a58 (filled from the per-mode table 0x61f708 at mode change):
 * byte +0 = mode (0x12 = M, stills record 0x61bc18 / Creative-Video record 0x61dff8), byte +6 bit 4 = "EC available",
 * read by predicate 0x360cba; when 0 the effective-EC getter 0x360cea forces index 15 (0 EV). */
#define CAP_REC  0x01f56a58u
static int ecm_on, ecm_autoiso_only;
void ecm_set(int on, int autoiso_only) { ecm_on = on; ecm_autoiso_only = autoiso_only; }
void ecm_poll(void)                       /* ~5-10 Hz from NOVA's loop */
{
    u8 b6, want;
    if (p_peek8(CAP_REC) != 0x12) return;                    /* only the M records */
    b6 = p_peek8(CAP_REC + 6);
    want = (u8)(ecm_on && (!ecm_autoiso_only || p_peek8(S_ISO) == 0));
    if (want && !(b6 & 0x10)) {
        p_poke8(CAP_REC + 6, (u8)(b6 | 0x10));
        p_ui_call(FN_EC_SET | 1, p_peek8(S_EC), 0, 0, 0);     /* re-run the setter -> D+0x6ae / camera state */
    } else if (!want && (b6 & 0x10)) {
        p_poke8(CAP_REC + 6, (u8)(b6 & ~0x10));
        p_ui_call(FN_EC_SET | 1, p_peek8(S_EC), 0, 0, 0);
    }
}

/* ------------------------------------------------------------------ 4. smooth gain (G80, experimental) */
#ifdef NOVA_G80
/* The exposure pipeline (v12 0x285ad0.. / G80 0x29c822) ends with BL 0x2876fc (G80 0x29e480) = "apply to the sensor"
 * with r2 = the gain (s16, the pipeline's own unit, see below), r3 = integration lines, [sp] = fine correction.
 * NOVA replaces that BL with sg_apply, which adds sg_off to the gain before calling the original: an ISO change in
 * steps far finer than the menu's 1/3 EV. Step 1 (17 Dec 2026): probe only. sg_req / sg_off are set from the PC over
 * USB; sg_seen / sg_calls show what the camera passes. Units of r2 to be measured on the camera. */
#define SG_SITE 0x00285b1eu                /* BL 0x2876fc in the pipeline */
#define SG_FN   0x002876fcu
/* Written from the PC over USB: a 64-byte block of its own, because a USB write into a cache line the CPU keeps
 * dirty (counters below) is lost on write-back (seen 17 Dec 2026). [0] req (0 off, 1 hook, 2 auto), [1] manual
 * offset, [2] max step per frame, [3] max total gain, [4] min total gain. Gain 1/256 EV: ISO 200 = -256 (the camera
 * passes that at ISO 200), 800 = 256, 6400 = 1024. */
volatile i32 sg_ctl[16] __attribute__((aligned(64))) = { 0, 0, 2, 1024, -256 };
#define sg_req  sg_ctl[0]
int sg_menu_on;                            /* Exposure > Smooth ISO (NOVA.CFG smooth_iso): 0 off, 1 auto, 2 manual; the PC's sg_req wins */
#define SG_REQ  (sg_req ? sg_req : (sg_menu_on == 1 ? 2 : sg_menu_on == 2 ? 3 : 0))
#define SG_ON(r) ((r) == 2 || (r) == 3)            /* 2 auto (metered), 3 manual (the user's ISO + EC, glided) */
#define sg_off  sg_ctl[1]
#define sg_rate sg_ctl[2]
#define sg_gmax sg_ctl[3]
#define sg_gmin sg_ctl[4]
volatile i32 sg_seen, sg_lines;
volatile u32 sg_calls, sg_state;           /* sg_state: 0 off, 1 hooked, 2 site bytes not the expected BL */
typedef u32 (*sg_fn_t)(u32, u32, i32, u32, u32);
/* Auto mode (sg_req == 2): NOVA's own Auto ISO for Creative Video M. AE work values (G80 RAM, hardware 17 Dec 2026,
 * 1/256 EV each): Bv measured 0x1e0c606 (scene brightness with the camera's own gain taken out, so it follows the
 * light and our added gain, not the aperture or the ISO setting), Tv 0x1e0c618, Av 0x1e0c622. Sv 0x1e0c61e stays
 * 1792 whatever ISO is set in CV-M, so the camera's gain passed to the sensor apply stands in for it: exposure
 * error = Bv + gain - Av - Tv + 520 matches the camera's M meter (0x1e0ff78, 1/3 EV steps, clamped at +-3 EV) at
 * ISO 1600 and 800, and with +435 of our gain on top. Addresses are G80-native: written as G80A(hi, lo) so the
 * relocator leaves them alone. */
#define G80A(hi, lo) (((u32)(hi) << 16) | (u32)(lo))
volatile i32 sg_auto, sg_err, sg_errf8;     /* sg_errf8 = 8 x the averaged error */
volatile i32 sg_vec;                         /* virtual-shutter EC in force (1/256 EV), for the PC and the UI */
volatile i32 sg_tgt, sg_clamp;
static volatile i32 sg_umax = 768;           /* Exposure > ISO Auto max. (video), as gain: AUTO = 3200 = 768 */
void sg_set_max(i32 g) { sg_umax = g; }               /* total EC aimed at (camera EC + dial); 1 = held at ISO 200 / 6400 */
/* Virtual shutter: with Synchro Scan on the sensor always exposes 1/hz, so the Tv dial no longer changes the picture
 * (the camera's Bv assumes the dial's Tv, so Bv + gain - Av - Tv is the same whatever the dial says). The dial then
 * acts as exposure compensation through the gain: brightness as if the shutter were the dial's, motion and flicker
 * of 1/hz. Dial at 1/hz = 0 EV, one stop slower = +1 EV. Only below Tv 0xa00, where Synchro Scan applies. */
static i32 log2_256(u32 x)                   /* 256 * log2(x), x > 0 */
{
    i32 e = 31 - __builtin_clz(x), f = 0, i;
    u32 m = e >= 16 ? x >> (e - 16) : x << (16 - e);           /* Q16 mantissa in [1, 2) */
    for (i = 0; i < 8; i++) { m = (u32)(((unsigned long long)m * m) >> 16); f <<= 1; if (m >= 0x20000u) { m >>= 1; f |= 1; } }
    return e * 256 + f;
}
int sg_ec_rev;                               /* Exposure > Wheel EC direction: 1 = faster shutter brightens (NOVA.CFG smooth_ecdir) */
/* Wheel EC (hardware 17 Dec 2026): a rear-wheel click runs 0x2f7340.., which steps the Tv (0x30b0f6) and hands the
 * result to 0x2e2c14 (b.w 0x2e6cf8, the Tv setter: S_TV + the wheel's store 0x401e2 / 0x400b6, then the display).
 * With Synchro Scan on, NOVA takes that BL (0x2f739e): the step is counted as 1/3 EV of exposure compensation and
 * the setter gets the standard step nearest 1/hz instead, so the display stays at the Synchro shutter and the EC
 * range is NOVA's own (+-sg_ecmax), not bounded by the wheel's 1/30 .. 1/16000. Same task, same moment as the
 * click: no polling lag, no lost clicks (a 5-10 Hz poll of the store lost clicks and felt slow). */
#define SG_TVSITE G80A(0x2f, 0x739e)
#define SG_TVSET  G80A(0x2e, 0x2c14)
static volatile i32 sg_uclk;                 /* wheel EC in 1/3 EV clicks */
static i32 sg_ecmax = 9;                     /* clicks (Exposure > Wheel EC range) */
void sg_set_ecmax(i32 ev) { sg_ecmax = ev * 3; }
static volatile int sg_wheel_hold;           /* 1 Synchro holds the shutter (CV S / M): wheel at 1/hz; 2 + Smooth ISO runs: clicks are EV */
static int sg_wheel_on(void) { return ss_hz && ss_submode_ok(); }
static i32 sg_anchor_tv(void)
{
    i32 n = ((log2_256(ss_hz) - 1701) * 3 + 128) / 256;     /* nearest 1/3 step of 1/hz */
    return (n * 256 + 2) / 3;                                /* as the camera stores it: 1/100 = 1707, 1/50 = 1451 */
}
typedef void (*sg_tvset_t)(u32);
void sg_tv_click(u32 tv)                     /* replaces BL 0x2e2c14 at 0x2f739e (UI task) */
{
    if (sg_wheel_hold && sg_wheel_on()) {                    /* user 17 Dec: the shutter is locked while Synchro holds it */
        i32 cur = (i16)p_peek16(S_TV), d = (i32)(i16)tv - cur, n;
        if (sg_wheel_hold < 2) d = 0;                        /* no Smooth ISO: the click does nothing */
        n = d > 0 ? (d * 3 + 128) / 256 : -((-d * 3 + 128) / 256);
        if (!n && d) n = d > 0 ? 1 : -1;
        if (!d) n = 0;
        if (!sg_ec_rev) n = -n;                              /* slower shutter (lower Tv) = brighter */
        n += sg_uclk; if (n > sg_ecmax) n = sg_ecmax; if (n < -sg_ecmax) n = -sg_ecmax;
        sg_uclk = n;
        tv = (u32)sg_anchor_tv();
    }
    ((sg_tvset_t)(SG_TVSET | 1))(tv);
}
static i32 sg_virtual_ec(void) { return sg_wheel_on() ? sg_uclk * 256 / 3 : 0; }
static int sg_cvm(void) { return p_peek8(CAP_REC) == 0x12 && p_peek8(CAP_REC + 2) == 1; }
static volatile i32 sg_tot, sg_live;          /* total gain aimed at; 1 once sg_tot is seeded from the camera's gain */
/* Manual (req 3): no metering. The target is the camera's own gain (the ISO the user set) + EC + the virtual-shutter
 * EC, and the total glides to it: an EC click or an ISO click becomes a smooth S-curve. Two first-order stages in a
 * row, time-based (the pipeline runs 24..60 times a second depending on the mode): smooth start and end, and a new
 * click during a glide just bends the curve. 95 % of a change is reached after sg_glide_ms (= 4.74 time constants). */
static volatile i32 sg_glide_ms = 1000;
void sg_set_glide(i32 ms) { sg_glide_ms = ms < 100 ? 100 : ms; }
static i32 sg_s1q, sg_totq, sg_mlive;          /* gain x256 */
static u32 sg_t;
static void sg_manual(i32 gain)
{
    i32 ec = ((i32)p_peek8(S_EC) - 15) * 256 / 3, vec = sg_virtual_ec();
    i32 tgt = gain + ec + vec, mx = sg_umax < sg_gmax ? sg_umax : sg_gmax, dt, tau;
    u32 now = p_ticks();
    if (!sg_mlive) { sg_s1q = sg_totq = sg_tot << 8; sg_t = now; sg_mlive = 1; }
    dt = (i32)(now - sg_t); sg_t = now; if (dt < 1) dt = 1; if (dt > 200) dt = 200;
    sg_vec = vec; sg_tgt = ec + vec;
    sg_clamp = tgt < sg_gmin || tgt > mx;
    if (tgt < sg_gmin) tgt = sg_gmin; if (tgt > mx) tgt = mx;
    tau = sg_glide_ms * 100 / 474;
    sg_s1q += ((tgt << 8) - sg_s1q) * dt / (tau + dt);
    sg_totq += (sg_s1q - sg_totq) * dt / (tau + dt);
    sg_tot = (sg_totq + 128) >> 8; sg_err = tgt - sg_tot;
    sg_auto = sg_tot - gain;
}
static void sg_control(i32 gain, i32 real, int manual)   /* gain: the user's ISO as live-view gain; real: the camera's gain now */
{
    if (!sg_live) { sg_tot = gain; sg_live = 1; }
    if (manual) { sg_manual(gain); return; }
    sg_mlive = 0;
    i32 bv = (i16)p_peek16(G80A(0x1e0, 0xc606)), tv = (i16)p_peek16(G80A(0x1e0, 0xc618));
    i32 av = (i16)p_peek16(G80A(0x1e0, 0xc622));
    i32 ec = ((i32)p_peek8(S_EC) - 15) * 256 / 3;             /* EC index 15 = 0 EV, 1/3 EV steps */
    i32 vec = sg_virtual_ec();
    /* With Synchro on, Bv follows the wheel's Tv (Bv - Tv stays put), so the exposure at 1/hz is metered by
     * Bv - Tv whatever the wheel shows: no hz term, and the wheel's position changes nothing. Without Synchro, Tv is the real shutter and this is the camera's own meter. */
    i32 err = bv + real - av - tv + 520 - ec - vec, st, tot;   /* Bv has the camera's real gain taken out */
    sg_vec = vec; sg_tgt = ec + vec;
    sg_err = err; sg_errf8 += err - sg_errf8 / 8;               /* ~8-frame average: the Bv reading is noisy */
    if (sg_errf8 > 64 || sg_errf8 < -64) {                     /* dead zone 1/32 EV: no hunting */
        st = sg_errf8 / 128; if (st > sg_rate) st = sg_rate; if (st < -sg_rate) st = -sg_rate;
        if (!st) st = sg_errf8 > 0 ? 1 : -1;
        sg_tot -= st;
    }
    tot = sg_tot;                                               /* total gain ISO 200 .. ISO Auto max (video) */
    sg_clamp = 0;
    if (tot < sg_gmin) { sg_tot = sg_gmin; sg_clamp = sg_errf8 > 64; }
    { i32 mx = sg_umax < sg_gmax ? sg_umax : sg_gmax;          /* never past 6400 (sg_gmax): higher is untested */
      if (tot > mx) { sg_tot = mx; sg_clamp = sg_errf8 < -64; } }
    sg_auto = sg_tot - gain;   /* the TOTAL is the state: a change of the camera's own gain (its ISO setting) is made up in the same frame */
}
/* for the HUD chip: 1 (Auto) / 2 (Manual) while NOVA's Smooth ISO runs; *iso = the real ISO, *ec = the EC aimed at (1/256 EV),
 * *lim = 1 while the exposure cannot be reached (ISO held at 200 or 6400) */
int sg_hud(int *iso, int *ec, int *lim)
{
    i32 g, f; u32 m, v;
    if (!SG_ON(SG_REQ) || sg_state != 1 || !sg_cvm()) return 0;
    g = sg_seen + sg_off + sg_auto; f = g & 255;                 /* ISO 800 = gain 256: ISO = 400 * 2^(g/256) */
    m = 65536u + (u32)(f * 168) + (u32)((f * f * 88) >> 8);    /* 2^(f/256), Q16, within 0.3 % */
    v = (400u * m) >> 16; g >>= 8;                              /* arithmetic: floor */
    v = g >= 0 ? v << g : v >> -g;
    *iso = (int)(v >= 1000 ? (v + 50) / 100 * 100 : (v + 5) / 10 * 10);
    *ec = sg_tgt; *lim = sg_clamp;
    return SG_REQ == 3 ? 2 : 1;                                    /* 1 Auto, 2 Manual */
}
/* Record mode (hardware 18 Dec 2026, Smooth ISO passing through): at ISO 800 the camera passes gain 256 in live view
 * but 0 while recording (another sensor readout, same picture), and toggles 0 / 256 for about a second as recording
 * starts. Taken as the user's ISO, that step made Manual glide a stop and the picture drift at every record start and
 * stop. So the control works on the user's ISO (setting byte S_ISO, as live-view gain: ISO 200 = index 8 = -256) and
 * the camera's own offset from it (sg_coff: 0 in live view, -256 recording) goes to the sensor unchanged, the same
 * frame, as the camera does it. S_ISO is no longer written by NOVA: the native display shows the user's ISO, the
 * NOVA readout the real one. */
volatile i32 sg_coff;
u32 sg_apply(u32 a, u32 b, i32 gain, u32 lines, u32 e)
{
    i32 r = SG_REQ, base = gain, iso = p_peek8(S_ISO);
    if (iso >= 4 && iso <= 32) base = (iso - 8) * 256 / 3 - 256;   /* 0 = camera Auto ISO: no user ISO, the gain is it */
    sg_calls++; sg_seen = base; sg_coff = gain - base; sg_lines = (i32)lines;
    if (SG_ON(r) && sg_cvm()) sg_control(base, gain, r == 3); else { sg_auto = 0; sg_errf8 = 0; sg_live = 0; sg_mlive = 0; }
    return ((sg_fn_t)(SG_FN | 1))(a, b, (i32)(i16)(gain + sg_off + sg_auto), lines, e);
}
static u32 bl_target(u32 at)               /* Thumb-2 BL (T1) target, 0 if not a BL */
{
    u32 h1 = p_peek16(at), h2 = p_peek16(at + 2), s, j1, j2, i1, i2; i32 off;
    if ((h1 & 0xf800) != 0xf000 || (h2 & 0xd000) != 0xd000) return 0;
    s = (h1 >> 10) & 1; j1 = (h2 >> 13) & 1; j2 = (h2 >> 11) & 1; i1 = (~(j1 ^ s)) & 1; i2 = (~(j2 ^ s)) & 1;
    off = (i32)((s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1));
    if (s) off -= 1 << 25;
    return (u32)((i32)at + 4 + off);
}
static void sg_bl(u32 at, u32 to)          /* write BL at -> to */
{
    u8 b[4]; enc_bw(at, to, b); b[3] |= 0x40;   /* B.W (T4) -> BL (T1): bit 14 of the second halfword */
    p_code_patch(at, b, 4);
}
/* S_ISO is the user's ISO and stays it: NOVA showed the real ISO there until 18 Dec 2026 (sg_iso_show), but with the
 * byte written the recording's exposure went a stop off. The real ISO is in the NOVA readout. */
void sg_poll(void)                         /* slow loop */
{
    u32 t = bl_target(SG_SITE);
    sg_wheel_hold = !sg_wheel_on() ? 0 : sg_live && SG_ON(SG_REQ) && sg_state == 1 && sg_cvm() ? 2 : 1;
    { static i32 snapped;                                     /* wheel to 1/hz once per hold / frequency (Synchro just set, mode change) */
      if (sg_wheel_hold && sg_wheel_on()) {
          i32 anc = sg_anchor_tv();
          if (anc != snapped) { snapped = anc;                  /* the setter through p_ui_call rebooted the camera once (120 Hz preset,
                                                                 * 17 Dec 2026): write the wheel's store as the setter would; the camera
                                                                 * copies it to S_TV and the display itself (0x2f6cc6, seen 17 Dec) */
              if ((i16)p_peek16(S_TV) != anc) {
                  u32 st = p_peek16(G80A(0x4, 0x00b8)) == p_peek16(G80A(0x1f8, 0x82e8)) ? G80A(0x4, 0x00b6) : G80A(0x4, 0x01e2);
                  p_poke16(st, (u16)anc); p_poke16(S_TV, (u16)anc); } }
      } else snapped = 0; }
    { u32 w = bl_target(SG_TVSITE);                           /* the wheel hook follows Smooth ISO */
      int want = SG_REQ || ss_hz;                               /* Smooth ISO or Synchro Scan */
      if (want && w == SG_TVSET) sg_bl(SG_TVSITE, (u32)sg_tv_click);
      else if (!want && w == ((u32)sg_tv_click & ~1u)) sg_bl(SG_TVSITE, SG_TVSET); }
    if (SG_REQ) {
        if (t == ((u32)sg_apply & ~1u)) { sg_state = 1; return; }
        if (t != SG_FN) { sg_state = 2; return; }
        sg_bl(SG_SITE, (u32)sg_apply); sg_state = 1;
    } else if (t == ((u32)sg_apply & ~1u)) { sg_bl(SG_SITE, SG_FN); sg_state = 0; }
}
#endif
