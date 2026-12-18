/* Minimal ARM EABI runtime helpers that -Oz emits out-of-line (the -O3 build
 * inlined them). Freestanding build has no libgcc/compiler-rt, so NOVA provides
 * them. mem* alias NOVA's own memcpy/memset (fw.c); the 64-bit shifts are
 * implemented with 32-bit ops only (no recursion into the very helper). */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;

extern void *memcpy(void *d, const void *s, unsigned n);
extern void *memset(void *d, int c, unsigned n);

void __aeabi_memcpy(void *d, const void *s, u32 n)  { memcpy(d, s, n); }
void __aeabi_memcpy4(void *d, const void *s, u32 n) { memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, u32 n) { memcpy(d, s, n); }

void __aeabi_memmove(void *d, const void *s, u32 n) {
    u8 *a = d; const u8 *b = s;
    if (a < b) { while (n--) *a++ = *b++; }
    else { a += n; b += n; while (n--) *--a = *--b; }
}

/* __aeabi_memset(dest, n, c) — note the argument order differs from memset */
void __aeabi_memset(void *d, u32 n, int c)  { memset(d, c, n); }
void __aeabi_memset4(void *d, u32 n, int c) { memset(d, c, n); }
void __aeabi_memset8(void *d, u32 n, int c) { memset(d, c, n); }
void __aeabi_memclr(void *d, u32 n)  { memset(d, 0, n); }
void __aeabi_memclr4(void *d, u32 n) { memset(d, 0, n); }
void __aeabi_memclr8(void *d, u32 n) { memset(d, 0, n); }

union U64 { u64 q; struct { u32 lo, hi; } w; };  /* little-endian */

u64 __aeabi_llsr(u64 v, int n) {               /* logical shift right */
    union U64 u, r; u.q = v;
    if (n == 0) return v;
    if (n < 32) { r.w.lo = (u.w.lo >> n) | (u.w.hi << (32 - n)); r.w.hi = u.w.hi >> n; }
    else        { r.w.lo = u.w.hi >> (n - 32); r.w.hi = 0; }
    return r.q;
}
u64 __aeabi_llsl(u64 v, int n) {               /* logical shift left */
    union U64 u, r; u.q = v;
    if (n == 0) return v;
    if (n < 32) { r.w.hi = (u.w.hi << n) | (u.w.lo >> (32 - n)); r.w.lo = u.w.lo << n; }
    else        { r.w.hi = u.w.lo << (n - 32); r.w.lo = 0; }
    return r.q;
}
u64 __aeabi_lasr(u64 v, int n) {               /* arithmetic shift right */
    union U64 u, r; u.q = v;
    int shi = (int)u.w.hi;
    if (n == 0) return v;
    if (n < 32) { r.w.lo = (u.w.lo >> n) | (u.w.hi << (32 - n)); r.w.hi = (u32)(shi >> n); }
    else        { r.w.lo = (u32)(shi >> (n - 32)); r.w.hi = (u32)(shi >> 31); }
    return r.q;
}
