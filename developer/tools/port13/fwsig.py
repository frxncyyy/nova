#!/usr/bin/env python3
"""fwsig.py -- model-portable firmware function fingerprints (the cross-model core of the port resolver).

fwreloc.py relocates GX80 v1.2 addresses to v1.3 and *assumes the two images are nearly identical* (a piecewise-constant
shift map). That assumption holds between firmware versions of one camera; it does NOT hold between different camera
models. But the primitive buried inside fwreloc._build() -- enumerate functions, then hash each function body with every
branch target, literal load and absolute pointer MASKED OUT -- is model-independent: it identifies a function by its
*shape* (the instructions it runs), not by where it or its callees happen to sit. Two builds of the same Panasonic
source for two different bodies produce the same normalised hash for a function that was not itself changed.

This module lifts that primitive out into a reusable, testable form and adds a cross-model matcher that does NOT use a
shift map:

    fp = fingerprint(img, base)             -> {start_offset: norm_hash}
    pairs = match(ref_fp, tgt_fp)           -> {ref_off: tgt_off}  (only hashes UNIQUE in BOTH images; refuses the rest)

The discipline from fwreloc is kept verbatim: a function is matched only when its normalised hash occurs exactly once in
the reference AND exactly once in the target. Anything ambiguous is left unmatched (REFUSE) rather than guessed. The
caller resolves the remaining addresses (data, tables, RAM globals) from literals referenced by matched functions, and
lists whatever is left for manual review + the emulator gate -- never ships an unverified address.

Pure-Python decoders are shared with fwreloc (thumb_bl, arm_bl, u16, u32); importing them does not read any firmware.

Self-test (no firmware needed):  python3 fwsig.py --selftest
"""
import sys, struct, hashlib, collections

try:
    from fwreloc import thumb_bl, arm_bl, u16, u32            # when run from tools/port13/
except ImportError:                                            # when imported as tools.port13.fwsig
    from .fwreloc import thumb_bl, arm_bl, u16, u32


# --------------------------------------------------------------------------- function enumeration
def function_starts(img, base, code_end=None):
    """Offsets (relative to `img`) that look like function entries: the target of some BL/BLX begins with a Thumb
    push ({...}) or an ARM `push {..., lr}` (stmfd sp!). Same heuristic fwreloc uses. `base` is the link address of
    img[0]; code_end is an absolute cap (defaults to end of img)."""
    end = (len(img) if code_end is None else code_end - base)
    end = min(end, len(img))
    starts = set()
    # Thumb BL targets
    o = 0
    while o + 4 <= end:
        t = thumb_bl(img, o, base)
        if t is not None:
            off = t - base
            if 0 <= off < end - 2:
                h = u16(img, off)
                if (h & 0xfe00) == 0xb400 or h == 0xe92d:      # push {lo-regs} / stmfd first halfword
                    starts.add(off)
        o += 2
    # ARM BL targets
    o = 0
    while o + 4 <= end:
        w = u32(img, o)
        if (w >> 24) == 0xeb:                                   # ARM BL (cond=AL)
            t = arm_bl(img, o, base)
            if t is not None:
                off = t - base
                if 0 <= off < end - 4 and (u32(img, off) & 0xffff4000) == 0xe92d4000:   # push {..., lr}
                    starts.add(off)
        o += 4
    return sorted(starts)


# --------------------------------------------------------------------------- normalised hash (the fingerprint)
def norm_hash(img, s, e):
    """SHA-1 of img[s:e] with everything model/position-dependent zeroed out:
         * Thumb BL / B.W / BLX    (4 bytes)         -- call/branch displacements differ per build
         * Thumb-2 movw / movt     (4 bytes)         -- immediate-loaded addresses differ per build
         * aligned 32-bit words that are an absolute code/RAM pointer, an ARM BL, or an ARM movw/movt
    What survives is the instruction *shape*: opcodes, registers, data-processing, stack layout. Identical for a
    function compiled into two different firmware images as long as the function's own logic did not change."""
    body = bytearray(img[s:e])
    n = len(body)
    # Thumb 32-bit: BL/B.W/BLX and movw/movt
    o = 0
    while o < n - 3:
        h1lo, h1hi = body[o], body[o + 1]
        h2hi = body[o + 3]
        if (h1hi & 0xf8) == 0xf0 and (h2hi & 0xc0) in (0xc0, 0x80):          # BL / B.W / BLX
            body[o:o + 4] = bytes(4); o += 4; continue
        if (h1hi & 0xfb) == 0xf2 and (h1lo & 0x70) in (0x40, 0xc0):          # movw / movt
            body[o:o + 4] = bytes(4); o += 4; continue
        o += 2
    # aligned 32-bit words: absolute pointers, ARM BL, ARM movw/movt
    for o in range((-s) % 4, n - 3, 4):
        v = struct.unpack_from('<I', body, o)[0]
        if 0x20000 <= v < 0x8000000 or (v >> 24) == 0xeb or \
           ((v & 0x0ff00000) in (0x03000000, 0x03400000) and (v >> 28) == 0xe):
            body[o:o + 4] = bytes(4)
    return hashlib.sha1(bytes(body)).digest()


def fingerprint(img, base, code_end=None, max_fn=4096):
    """{start_offset: norm_hash} for every function entry found in img."""
    starts = function_starts(img, base, code_end)
    out = {}
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else s + 64
        e = min(e, s + max_fn, len(img))
        out[s] = norm_hash(img, s, e)
    return out


# --------------------------------------------------------------------------- cross-model matcher
def match(ref_fp, tgt_fp):
    """Pair functions by normalised hash, ONLY where the hash is unique in both images. Returns {ref_off: tgt_off}.
    Ambiguous or unmatched functions are omitted on purpose (REFUSE discipline: never guess)."""
    rc = collections.Counter(ref_fp.values())
    tc = collections.Counter(tgt_fp.values())
    inv_t = {h: o for o, h in tgt_fp.items()}
    pairs = {}
    for ro, h in ref_fp.items():
        if rc[h] == 1 and tc.get(h, 0) == 1:
            pairs[ro] = inv_t[h]
    return pairs


def match_report(ref_fp, tgt_fp):
    pairs = match(ref_fp, tgt_fp)
    rc = collections.Counter(ref_fp.values())
    matched = len(pairs)
    ambiguous = sum(1 for h in ref_fp.values() if rc[h] > 1)
    return dict(ref_fns=len(ref_fp), tgt_fns=len(tgt_fp), matched=matched,
                ambiguous_in_ref=ambiguous, unmatched=len(ref_fp) - matched)


# --------------------------------------------------------------------------- self-test (no firmware required)
def _selftest():
    ok = True

    # 1. decoder ground truth from src/fwid.h: encoded word @ addr -> documented BL target.
    #    fwid stores w = half@addr | (half@addr+2)<<16, i.e. little-endian bytes b0 b1 b2 b3.
    cases = [(0x000a0080, 0xfc36f0b4, 0x1548f0),
             (0x000ac160, 0xf939f209, 0x2b53d6),
             (0x000d0208, 0xfafff0e8, 0x1b880a),
             (0x000e2204, 0xfa12f17b, 0x25d62c)]
    for addr, word, want in cases:
        b = struct.pack('<I', word)
        got = thumb_bl(b, 0, addr)
        tag = 'ok ' if got == want else 'BAD'
        if got != want: ok = False
        print(f"  [{tag}] thumb_bl @ {addr:#x} word {word:#010x} -> {got:#x} (want {want:#x})")

    # 2. masking makes the fingerprint branch-independent: same function body except for a BL displacement must hash
    #    identically. Build a minimal Thumb function: push {r4,lr}; bl <A>; pop {r4,pc>.
    def make_fn(bl_target, at):
        push = b'\x10\xb5'                                   # push {r4, lr}
        # encode a Thumb BL from offset 2 (after push) to bl_target, link base = at
        def enc_bl(src, dst):
            off = dst - (src + 4); imm = off >> 1
            S = (imm >> 23) & 1
            i1 = (imm >> 22) & 1; i2 = (imm >> 21) & 1
            j1 = (~i1 & 1) ^ S; j2 = (~i2 & 1) ^ S
            imm10 = (imm >> 11) & 0x3ff; imm11 = imm & 0x7ff
            h1 = 0xf000 | (S << 10) | imm10
            h2 = 0xd000 | (j1 << 13) | (j2 << 11) | imm11
            return struct.pack('<HH', h1, h2)
        bl = enc_bl(at + 2, bl_target)
        pop = b'\x10\xbd'                                    # pop {r4, pc}
        return push + bl + pop
    a = make_fn(0x154800, 0x20000)
    b = make_fn(0x300000, 0x20000)                           # different call target, same shape
    ha = norm_hash(a, 0, len(a)); hb = norm_hash(b, 0, len(b))
    # sanity: the two bodies really do differ before masking
    raw_differ = a != b
    tag = 'ok ' if (ha == hb and raw_differ) else 'BAD'
    if not (ha == hb and raw_differ): ok = False
    print(f"  [{tag}] norm_hash branch-independent: bytes differ={raw_differ}, hashes equal={ha == hb}")

    # 3. BL round-trips back through the real decoder (encoder/decoder agree).
    for tgt in (0x154800, 0x300000, 0x21000):
        fn = make_fn(tgt, 0x20000)
        dec = thumb_bl(fn, 2, 0x20000)
        tag = 'ok ' if dec == tgt else 'BAD'
        if dec != tgt: ok = False
        print(f"  [{tag}] BL encode/decode round-trip -> {dec:#x} (want {tgt:#x})")

    # 4. match() pairs a function that moved AND whose call target moved, and refuses a duplicated shape.
    ref = {0x1000: b'AAAA', 0x2000: b'BBBB', 0x3000: b'CCCC'}
    tgt = {0x8000: b'BBBB', 0x9000: b'AAAA', 0xa000: b'CCCC'}
    pairs = match(ref, tgt)
    want_pairs = {0x1000: 0x9000, 0x2000: 0x8000, 0x3000: 0xa000}
    tag = 'ok ' if pairs == want_pairs else 'BAD'
    if pairs != want_pairs: ok = False
    print(f"  [{tag}] match() pairs by shape regardless of position: {pairs}")

    ref2 = {0x1000: b'AAAA', 0x2000: b'AAAA'}                # duplicate shape in ref -> must refuse both
    pairs2 = match(ref2, {0x5000: b'AAAA'})
    tag = 'ok ' if pairs2 == {} else 'BAD'
    if pairs2 != {}: ok = False
    print(f"  [{tag}] match() refuses ambiguous (duplicate) shapes: {pairs2}")

    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--selftest':
        sys.exit(_selftest())
    print(__doc__)
