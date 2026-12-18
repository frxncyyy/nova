#!/usr/bin/env python3
"""Temporarily replace the G80 (DMC-G80/G85) update-verification public key in service RAM.

Per-model analogue of gx80_pubkey_patch.py. The native UPD verifier references a P-256 public
key in the program image; the key for G80 was located at program address 0x0069e2ce (service view
0x8069e2ce) via its unique 32-byte pre-key anchor, with the key descriptor at 0x0069e310 (key+0x42,
structurally identical to GX80's 0x65ba14). Writing the project public key there makes the UNCHANGED
production update path accept a UPD directory signed with the matching private key (keys/gx80_custom_p256.json,
reused across models). Nothing is written to flash; a power cycle restores the original key.

Transport: pyusb + libusb_package (the GX80 installer's gx80_usb_probe.py loads libusb by its Linux
name and fails on Windows; this uses the same backend camgrab.py does). Camera must be in service mode
(04da:2370). Confirmed on G80: op 0x9b halfword read, 0x5c block read, 0x9c halfword write.

  --image PATH   G80 decrypted program.plaintext.bin (base 0x20000); the official-key block is the guard
  --inspect      read-only: verify the key block matches the image (official) or the project key (custom)
  --apply        guards, then 32 halfword writes (0x9c), then full-block readback verification
  --restore      write the official key back and verify
"""
from __future__ import annotations
import argparse, hashlib, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gx80_sign import keyfile, pub_le                                        # noqa: E402

BASE, SERVICE = 0x20000, 0x80000000
PUB = 0x0069E1CE                           # G80 update-verify public key, LIVE-RAM address (firmware file is +0x100)
BLOCK = (SERVICE + PUB) & ~0x3FF           # 0x8069e000
OFF = (SERVICE + PUB) - BLOCK              # 0x1ce
KEYLEN = 64
VID, PID = 0x04DA, 0x2370
EP_OUT, EP_IN = 0x01, 0x82
TO = 4000
ACK = bytes.fromhex("0800ff01000000000000000000000000")


def _sum(buf) -> int:
    return sum(buf[1:len(buf) - 2]) & 0xFF


def _block_frame(start: int) -> bytes:                                       # 0x5c block read (1024 B)
    tx = bytearray(1030)
    tx[0] = 1; tx[2] = 0xFF; tx[3] = 0x5C
    tx[4:8] = start.to_bytes(4, "little")
    tx[8:12] = (start + 1024).to_bytes(4, "little")
    tx[1028] = _sum(tx)
    return bytes(tx)


def _hw_frame(addr: int, value: int) -> bytes:                              # 0x9c halfword write
    p = bytearray(16)
    p[0] = 8; p[2] = 0xFF; p[3] = 0x9C
    p[4:8] = addr.to_bytes(4, "little")
    p[8:10] = (value & 0xFFFF).to_bytes(2, "little")
    p[14] = sum(p[1:14]) & 0xFF
    return bytes(p)


class Camera:
    def __init__(self):
        import libusb_package, usb.core, usb.util
        dev = usb.core.find(idVendor=VID, idProduct=PID, backend=libusb_package.get_libusb1_backend())
        if dev is None:
            raise SystemExit("camera 04DA:2370 not found — service mode? data cable? WinUSB (Zadig)?")
        try:
            dev.set_configuration()
        except Exception:
            pass
        self.dev = dev

    def _prep(self, i):
        self.dev.ctrl_transfer(0x40, 0, 0, i, None, TO)

    def read_block(self, start: int) -> bytes:
        if start % 1024:
            raise ValueError("block start not 1024-aligned")
        self._prep(0)
        self.dev.write(EP_OUT, _block_frame(start), timeout=TO)
        time.sleep(0.1)
        self._prep(1)
        if bytes(self.dev.read(EP_IN, 1, timeout=TO)) != b"\x01":
            raise RuntimeError("bad block type byte")
        self._prep(1)
        rx = bytes(self.dev.read(EP_IN, 1030, timeout=TO))
        if len(rx) != 1030 or rx[3] != 0x05 or rx[-2] != _sum(rx):
            raise RuntimeError(f"bad block reply {rx[:4].hex()}")
        return rx[4:4 + 1024]

    def write_halfword(self, addr: int, value: int):
        self._prep(0)
        self.dev.write(EP_OUT, _hw_frame(addr, value), timeout=TO)
        time.sleep(0.1)
        self._prep(1)
        if bytes(self.dev.read(EP_IN, 1, timeout=TO)) != b"\x08":
            raise RuntimeError("bad write type byte")
        self._prep(1)
        r = bytes(self.dev.read(EP_IN, 16, timeout=TO))
        if r != ACK:
            raise RuntimeError(f"write not acknowledged: {r.hex()}")

    def write_key(self, key64: bytes):
        assert len(key64) == KEYLEN
        for i in range(0, KEYLEN, 2):
            v = key64[i] | (key64[i + 1] << 8)
            self.write_halfword(SERVICE + PUB + i, v)


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--inspect", action="store_true")
    g.add_argument("--apply", action="store_true")
    g.add_argument("--restore", action="store_true")
    ap.add_argument("--image", required=True, help="G80 decrypted program.plaintext.bin (base 0x20000)")
    ap.add_argument("--key", default=str(HERE / "keys" / "gx80_custom_p256.json"))
    args = ap.parse_args()

    # Reference is the camera's own live-RAM snapshot (g80_ram.bin), base 0x20000. Only the 64-byte key
    # region is compared: neighbour bytes in this block can be volatile at run time.
    image = Path(args.image).read_bytes()
    official = image[PUB - BASE: PUB - BASE + KEYLEN]
    custom = pub_le(keyfile(args.key))
    if len(official) != KEYLEN:
        raise SystemExit("image too short / wrong base for the key")
    print(f"block {BLOCK:#x}  key off {OFF:#x}  (PUB {SERVICE + PUB:#x})")
    print(f"official pub sha256 {hashlib.sha256(official).hexdigest()}")
    print(f"custom   pub sha256 {hashlib.sha256(custom).hexdigest()}")

    cam = Camera()
    live_key = cam.read_block(BLOCK)[OFF:OFF + KEYLEN]
    state = ("official" if live_key == official else
             "custom" if live_key == custom else "UNKNOWN")
    print(f"state: {state}")
    if state == "UNKNOWN":
        print(f"live key @ {SERVICE + PUB:#x}: {live_key.hex()}")
        print("key region does not match the official or custom key — wrong address or unexpected build; STOP")
        return 3
    if args.inspect:
        return 0
    if args.apply:
        if state == "custom":
            print("already custom; nothing to do"); return 0
        cam.write_key(custom)
        after = cam.read_block(BLOCK)[OFF:OFF + KEYLEN]
        ok = after == custom
        print("APPLIED, verified" if ok else f"APPLY FAILED: {after.hex()}")
        return 0 if ok else 1
    if args.restore:
        if state == "official":
            print("already official; nothing to do"); return 0
        cam.write_key(official)
        after = cam.read_block(BLOCK)[OFF:OFF + KEYLEN]
        ok = after == official
        print("RESTORED, verified" if ok else f"RESTORE FAILED: {after.hex()}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
