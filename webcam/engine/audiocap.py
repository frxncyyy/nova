"""audiocap.py -- read-only test: record the camera microphone over USB to a WAV file (G80 firmware 1.6).

With an HDMI sink attached (the webcam's virtual attach counts), the firmware's audio monitor DMAs the microphone into
a fixed ring: base 0x150f4500 (bus 0x050f4500), 0x18000 bytes, write pointer at RAM 0x01d96da0 (CPU address in the
ring), page callback 0x000a0559 at 0x01d90108 (G80 0xa0678 -> AVIO_AUDIO_mon_out_rec_start). Expected format: 48 kHz,
16-bit, stereo (~192 KB/s, ~0.5 s ring). This script starts the webcam stream (for the attach), follows the write
pointer with E2 reads for N seconds, writes a WAV, then stops the stream. It writes nothing to the camera except the
usual webcam start/stop commands.

    python webcam/engine/audiocap.py [SECONDS] [OUT.wav]
"""
import os
import struct
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gx80webcam import usbshim  # noqa: E402

usbshim.install()
import gx80cam  # noqa: E402

WP = 0x01d96da0           # write pointer (CPU address inside the ring)
BASE_W = 0x01d96d88       # ring base as the firmware set it (0x150f4500)
SIZE_W = 0x01d96d90       # ring size (0x18000)
RATE, CH = 48000, 2


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.getcwd(), 'camera-mic.wav')
    print('Starting the webcam stream (HDMI attach starts the camera audio monitor)...')
    gx80cam.main(['--source', 'usb', '--start', 'mjpeg', '--res', '1920x1080', '--sink', 'file:' + os.devnull,
                  '--seconds', '2'])
    u = gx80cam.LibUsb()
    u.open()
    pcm = bytearray()
    try:
        tr = gx80cam.E2Transport(u, chunk=65536)
        tr.read(0x40000, 512)
        r = lambda a: struct.unpack('<I', tr.read(a, 4))[0]
        base, size = r(BASE_W), r(SIZE_W)
        if base != 0x150f4500 or size != 0x18000:
            print('audio monitor not running as expected (base %#x size %#x): no attach audio on this camera/state'
                  % (base, size))
            return 1
        bus = base & 0x0fffffff
        last = r(WP) - base
        print('Recording %.0f s from the camera mic: talk now.' % secs)
        t_end = time.time() + secs
        while time.time() < t_end:
            time.sleep(0.03)
            wp = r(WP) - base
            if not 0 <= wp < size:
                continue
            if wp == last:
                continue
            if wp > last:
                pcm += tr.read(bus + last, wp - last)
            else:                                   # wrapped
                pcm += tr.read(bus + last, size - last) + tr.read(bus, wp)
            last = wp
    finally:
        u.close()
        gx80cam.main(['--source', 'usb', '--stop-stream'])
    n = len(pcm) - len(pcm) % (2 * CH)
    with wave.open(out, 'wb') as w:
        w.setnchannels(CH)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(pcm[:n]))
    print('Wrote %s: %d bytes = %.2f s at 48 kHz stereo (expected ~%.0f s). Play it: your voice = audio works.'
          % (out, n, n / (RATE * CH * 2), secs))
    return 0


if __name__ == '__main__':
    sys.exit(main())
