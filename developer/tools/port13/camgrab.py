#!/usr/bin/env python3
"""camgrab.py -- one-shot: dump a Lumix camera's program RAM over the USB service interface, recover its AES-5 key, and
decrypt its firmware. READ-ONLY on the camera (only ops 0x9B read / 0x5C block-read exist here; the write op 0x9C is
deliberately not implemented, so this tool cannot change anything on the camera and cannot brick it).

What it does, end to end:
    1. open the vendor service interface 04DA:2370 (camera must already be in service mode -- a per-model button combo
       only the operator can do) and confirm it;
    2. block-read a RAM range (default the program image 0x20000..0x920000, where the key constant lives) into a raw
       file, resumable;
    3. fwkeyfind the key in that dump by decrypt-testing against the model's own firmware .bin;
    4. fwdecrypt the firmware into a plaintext workspace with the found key.

Usage:
    python3 camgrab.py --firmware G80__V16.bin --out g80_ws/            # dump + find key + decrypt
    python3 camgrab.py --firmware G80__V16.bin --out g80_ws/ --dump-only ram.bin   # just dump
    python3 camgrab.py --firmware G80__V16.bin --from 0x20000 --to 0x920000 --pause-ms 60

Requirements: camera in service mode (04DA:2370), a data USB cable direct to the PC, Windows needs WinUSB bound to the
device (Zadig), and `python3 -m pip install pyusb libusb-package`. Firmware .bin is the public Panasonic download.

Protocol credit: rileydeacon/s5-unlocker (MIT), flickering-star/lumix-firmware-research, HBHManagement (G81). The frame
and ops are documented there and in developer/docs/PORTING.md. 0x9C (write) is intentionally absent.
"""
from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fwkeyfind, fwdecrypt                                                  # noqa: E402

VID, PID = 0x04DA, 0x2370
OP_READ, OP_BLOCK = 0x9B, 0x5C
BLOCK = 1024
BLOCK_FRAME = 1030
TIMEOUT_MS = 4000


def _sum(buf) -> int:
    t = 0
    for i in range(1, len(buf) - 2):
        t = (t + buf[i]) & 0xFF
    return t


def _block_frame(start: int) -> bytes:
    tx = bytearray(BLOCK_FRAME)
    tx[0] = 1; tx[2] = 0xFF; tx[3] = OP_BLOCK
    tx[4:8] = start.to_bytes(4, "little")
    tx[8:12] = (start + BLOCK).to_bytes(4, "little")
    tx[BLOCK_FRAME - 2] = _sum(bytes(tx))
    return bytes(tx)


class Camera:
    """Read-only transport. No write path exists by design."""
    def __init__(self, dev, out_ep, in_ep):
        self.dev, self.out_ep, self.in_ep = dev, out_ep, in_ep

    @classmethod
    def open(cls):
        try:
            import libusb_package, usb.core, usb.util
        except ImportError as e:
            raise SystemExit(f"missing USB libs ({e}). Install: python3 -m pip install pyusb libusb-package")
        dev = usb.core.find(idVendor=VID, idProduct=PID, backend=libusb_package.get_libusb1_backend())
        if dev is None:
            raise SystemExit("camera 04DA:2370 not found — is it in service mode? data cable? "
                             "Windows: bind WinUSB with Zadig. Check with the camera's own probe.")
        try:
            dev.set_configuration()
        except Exception:
            pass
        cfg = dev.get_active_configuration()
        intf = cfg[(0, 0)]
        out_ep = in_ep = None
        for ep in intf:
            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT and out_ep is None:
                out_ep = ep.bEndpointAddress
            elif usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN and in_ep is None:
                in_ep = ep.bEndpointAddress
        return cls(dev, out_ep or 0x01, in_ep or 0x82)

    def _prepare(self, index):
        self.dev.ctrl_transfer(0x40, 0, 0, index, None, TIMEOUT_MS)         # bmRequestType 0x40, bRequest 0

    def read_block(self, start: int, pause_ms: int) -> bytes:
        if start % BLOCK:
            raise ValueError("start not 1024-aligned")
        self._prepare(0)
        self.dev.write(self.out_ep, _block_frame(start), timeout=TIMEOUT_MS)
        if pause_ms:
            time.sleep(pause_ms / 1000.0)
        self._prepare(1)
        typ = self.dev.read(self.in_ep, 1, timeout=TIMEOUT_MS)
        if len(typ) != 1 or typ[0] != 1:
            raise RuntimeError(f"bad type byte {bytes(typ).hex()}")
        self._prepare(1)
        rx = bytes(self.dev.read(self.in_ep, BLOCK_FRAME, timeout=TIMEOUT_MS))
        if len(rx) != BLOCK_FRAME or rx[0] != 1 or rx[2] != 0xFF or rx[3] != 0x05:
            raise RuntimeError(f"bad response header {rx[:4].hex()}")
        if rx[-2] != _sum(rx) or rx[-1] != 0:
            raise RuntimeError("bad checksum/terminator")
        return rx[4:4 + BLOCK]


def dump_ram(cam, start, end, outpath, pause_ms):
    """Block-dump [start,end) to outpath, resumable (skips blocks already on disk)."""
    done = (os.path.getsize(outpath) // BLOCK) if os.path.exists(outpath) else 0
    total = (end - start) // BLOCK
    t0 = time.time()
    with open(outpath, "ab") as f:
        for i in range(done, total):
            addr = start + i * BLOCK
            for attempt in range(5):
                try:
                    blk = cam.read_block(addr, pause_ms)
                    break
                except Exception as e:
                    if attempt == 4:
                        raise
                    print(f"  retry {attempt + 1}/4 at {addr:#010x} ({type(e).__name__})", flush=True)
                    time.sleep(0.5 * (attempt + 1))
            f.write(blk); f.flush()
            if (i + 1) % 64 == 0 or i + 1 == total:
                el = time.time() - t0
                print(f"  {i + 1}/{total} blocks  {addr + BLOCK:#010x}  {el:.0f}s", flush=True)
    return outpath


def main():
    ap = argparse.ArgumentParser(description="Dump camera RAM (read-only), recover AES key, decrypt firmware.")
    ap.add_argument("--firmware", help="public Panasonic .bin for this model (needed to verify the key + decrypt)")
    ap.add_argument("--out", help="output workspace dir for the decrypted firmware")
    ap.add_argument("--dump-only", metavar="RAM.bin", help="just dump RAM to this file and stop")
    ap.add_argument("--from", dest="start", type=lambda s: int(s, 0), default=0x20000, help="RAM start (default 0x20000)")
    ap.add_argument("--to", dest="end", type=lambda s: int(s, 0), default=0x920000, help="RAM end (default 0x920000)")
    ap.add_argument("--pause-ms", type=int, default=60, help="delay per block, ms (>=30; too fast can freeze the camera)")
    ap.add_argument("--ram", help="use an existing RAM dump file instead of reading the camera")
    a = ap.parse_args()

    rampath = a.ram or a.dump_only or "camram.bin"
    if not a.ram:
        print(f"Opening camera 04DA:2370 (read-only). Dumping {a.start:#x}..{a.end:#x} -> {rampath}")
        cam = Camera.open()
        dump_ram(cam, a.start, a.end, rampath, a.pause_ms)
        print(f"dump complete: {rampath} ({os.path.getsize(rampath)} bytes)")
    if a.dump_only:
        return 0

    if not a.firmware:
        print("dump done. Pass --firmware MODEL.bin (+ --out dir) to recover the key and decrypt.")
        return 0
    print("recovering AES key from the dump ...")
    key = fwkeyfind.find_key(a.firmware, rampath, step=1)
    if not key:
        print("no key found in this RAM range. Try a wider --from/--to, or a different region.")
        return 1
    if a.out:
        print(f"decrypting {a.firmware} with recovered key -> {a.out}")
        fwdecrypt.decrypt_workspace(a.firmware, a.out, key)
    print(f"\nKEY = {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
