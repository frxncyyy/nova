"""audioprobe.py -- read-only feasibility check: is the camera's live microphone audio in DRAM where USB can read it?

Reads camera DRAM with the firmware's CBW E2 command (the same read the webcam uses; writes nothing) in four passes:
quiet, noise, quiet, noise. Every 4 KiB block is scored as 16-bit PCM: a block that is quiet-level in both quiet
passes and clearly louder in both noise passes is an audio candidate. The best candidates are then read once more
while you talk and saved as WAV files to listen to.

Camera: NOVA loaded, video recording mode, live view, USB cable in, NOVA webcam OFF. Turn on
"Sound Rec Level Disp." so the microphone path runs.

    python webcam/engine/audioprobe.py [--lo 0x1000000] [--hi 0x4000000] [--out DIR]

Default range = DRAM already read safely on a G80 (firmware data and heaps). Do NOT start at 0: an E2 read of
0x0..0x40000 wedged the camera's USB on a G80 (15 Dec, battery pull needed). Widen --hi step by step.
"""
import argparse
import os
import sys
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gx80webcam import usbshim  # noqa: E402

usbshim.install()
import gx80cam  # noqa: E402

BLOCK = 4096
CHUNK = 262144


def read_pass(tr, lo, hi, label):
    """RMS (as 16-bit LE PCM) of every BLOCK in [lo, hi)."""
    n_blocks = (hi - lo) // BLOCK
    rms = np.zeros(n_blocks, dtype=np.float32)
    t0 = time.time()
    a = lo
    while a < hi:
        k = min(CHUNK, hi - a)
        try:
            data = tr.read(a, k)
        except gx80cam.UsbError as e:
            print('\nUSB read failed at %#x (%s). The camera may need a battery pull; rerun with --hi %#x or a '
                  'different --lo.' % (a, e, a))
            raise SystemExit(2)
        buf = np.frombuffer(data, dtype='<i2').astype(np.float32)
        b = buf.reshape(-1, BLOCK // 2)
        i = (a - lo) // BLOCK
        rms[i:i + b.shape[0]] = np.sqrt((b * b).mean(axis=1))
        a += k
        if (a - lo) % (16 * CHUNK) == 0 or a >= hi:
            pct = 100.0 * (a - lo) / (hi - lo)
            sys.stdout.write('\r  %s: %5.1f%%  (%.0f s)' % (label, pct, time.time() - t0))
            sys.stdout.flush()
    print()
    return rms


def regions(mask, lo):
    """merge adjacent candidate blocks into (start, end) address ranges"""
    out, start = [], None
    for i, m in enumerate(mask):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((lo + start * BLOCK, lo + i * BLOCK))
            start = None
    if start is not None:
        out.append((lo + start * BLOCK, lo + len(mask) * BLOCK))
    return out


def save_wavs(data, base):
    """write the raw bytes and the common PCM interpretations; the right one sounds like your voice"""
    with open(base + '.bin', 'wb') as f:
        f.write(data)
    for name, ch, rate in (('mono48k', 1, 48000), ('stereo48k', 2, 48000), ('mono32k', 1, 32000)):
        with wave.open('%s_%s.wav' % (base, name), 'wb') as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data[:len(data) - len(data) % (2 * ch)])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--lo', type=lambda s: int(s, 0), default=0x1000000)
    ap.add_argument('--hi', type=lambda s: int(s, 0), default=0x4000000)
    ap.add_argument('--out', default=os.path.join(os.getcwd(), 'audioprobe-out'))
    ap.add_argument('--top', type=int, default=8)
    a = ap.parse_args()
    lo, hi = a.lo & ~(CHUNK - 1), a.hi & ~(CHUNK - 1)
    os.makedirs(a.out, exist_ok=True)

    u = gx80cam.LibUsb()
    u.open()
    try:
        tr = gx80cam.E2Transport(u, chunk=CHUNK)
        tr.read(0x40000, 512)                                   # warm-up (prefix detection)
        print('Reading %#x..%#x (%d MiB) per pass.' % (lo, hi, (hi - lo) >> 20))
        passes = {}
        for label, prompt in (('quiet1', 'Be QUIET'), ('noise1', 'Make continuous NOISE close to the camera mic '
                                                      '(talk loudly, play music, whistle) until the pass ends'),
                              ('quiet2', 'Be QUIET again'), ('noise2', 'NOISE again')):
            input('\n%s, then press Enter. ' % prompt)
            passes[label] = read_pass(tr, lo, hi, label)

        q = np.maximum(passes['quiet1'], passes['quiet2'])
        n = np.minimum(passes['noise1'], passes['noise2'])
        cand = (q > 0.5) & (q < 3000) & (n > 3 * q + 50) & (n < 20000)
        regs = regions(cand, lo)
        scored = []
        for s, e in regs:
            i0, i1 = (s - lo) // BLOCK, (e - lo) // BLOCK
            ratio = float(np.median(n[i0:i1] / np.maximum(q[i0:i1], 1)))
            scored.append((ratio * (i1 - i0) ** 0.5, s, e, ratio, float(np.median(q[i0:i1])), float(np.median(n[i0:i1]))))
        scored.sort(reverse=True)
        np.savez_compressed(os.path.join(a.out, 'passes.npz'), lo=lo, block=BLOCK, **passes)

        r = np.where(q > 0.5, n / np.maximum(q, 1.0), 0.0)
        print('\nloosest view: blocks louder in BOTH noise passes by >1.2x: %d, >1.5x: %d. Top 5 ratios:'
              % (((n > 1.2 * q + 5) & (q > 0.5)).sum(), ((n > 1.5 * q + 5) & (q > 0.5)).sum()))
        for i in np.argsort(-r)[:5]:
            print('  %#010x quiet %6.0f %6.0f noise %6.0f %6.0f' % (lo + int(i) * BLOCK, passes['quiet1'][i],
                  passes['quiet2'][i], passes['noise1'][i], passes['noise2'][i]))
        print('\n%d candidate region(s).' % len(scored))
        if not scored:
            print('RESULT: no block got louder with noise. Live audio is not in %#x..%#x as 16-bit PCM '
                  '(or the mic path was off: check Sound Rec Level Disp.).' % (lo, hi))
            return 1
        print('  rank  start        size     quiet RMS  noise RMS  ratio')
        for r, (_, s, e, ratio, qm, nm) in enumerate(scored[:a.top], 1):
            print('  %4d  %#010x  %6d KiB  %9.0f  %9.0f  %5.1f' % (r, s, (e - s) >> 10, qm, nm, ratio))

        input('\nNow TALK normally for a few seconds; press Enter while talking. ')
        for r, (_, s, e, _, _, _) in enumerate(scored[:a.top], 1):
            s2, e2 = max(lo, s - 0x10000), min(hi, e + 0x10000)
            save_wavs(tr.read(s2, e2 - s2), os.path.join(a.out, 'cand%02d_%08x' % (r, s2)))
        print('\nSaved to %s. Play cand01_*_mono48k.wav / stereo48k.wav: hearing your voice (even choppy) = '
              'audio is readable over USB -> feasible.' % a.out)
        return 0
    finally:
        u.close()


if __name__ == '__main__':
    sys.exit(main())
