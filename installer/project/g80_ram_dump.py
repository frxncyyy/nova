#!/usr/bin/env python3
"""Read-only RAM reader for the Lumix service USB interface (04da:2370).

Non-destructive: uses only the 0x5c block-read opcode (1024 B, 1024-aligned). Nothing is written to the
camera and nothing is written to flash, so this CANNOT brick the camera. The only hardware risk is that
reading an *unmapped* address can make the firmware stop responding; that is recovered by a power cycle
(battery out, back in). Every read here is wrapped so one bad block is logged and skipped, never aborting.

Transport is the one confirmed working on the G80 in g80_pubkey_patch.py (pyusb + libusb_package, works on
Windows). Addresses are SERVICE addresses: physical RAM 0xXXXXXX is read as 0x80000000 | 0xXXXXXX.

Modes:
  --sanity --image PROG   Read the known update-verify pubkey block and check its 64-byte key region equals
                          the official key in PROG (G80 program.plaintext.bin, base 0x20000). Proves the
                          transport reads real live content before any bulk read. No bulk reads.
  --probe START COUNT     Read COUNT blocks from physical START (hex ok), report each as ok/timeout/bad with
                          a short content fingerprint. Use a small COUNT first to learn if a region is mapped.
  --dump START END OUT    Read physical [START,END) to file OUT (1024-aligned). Unmapped/failed blocks are
                          zero-filled and listed in OUT.gaps.txt. Resumable: an existing OUT is extended.

Run isolated; the firmware images it reads are untrusted vendor data:
  python -I installer/project/g80_ram_dump.py --sanity --image firmware/preserved/g80_decrypted/program.plaintext.bin
  python -I installer/project/g80_ram_dump.py --probe 0x920000 8
  python -I installer/project/g80_ram_dump.py --dump 0x920000 0x1520000 firmware/preserved/g80_postboot_ram.bin
"""
from __future__ import annotations
import argparse, hashlib, sys, time
from pathlib import Path

BASE, SERVICE = 0x20000, 0x80000000
PUB = 0x0069E1CE                           # G80 update-verify pubkey, live-RAM address (program file is +0x100... see note)
KEYLEN = 64
VID, PID = 0x04DA, 0x2370
EP_OUT, EP_IN = 0x01, 0x82
TO = 4000


def _sum(buf) -> int:
    return sum(buf[1:len(buf) - 2]) & 0xFF


def _block_frame(start: int) -> bytes:                                       # 0x5c block read (1024 B)
    tx = bytearray(1030)
    tx[0] = 1; tx[2] = 0xFF; tx[3] = 0x5C
    tx[4:8] = start.to_bytes(4, "little")
    tx[8:12] = (start + 1024).to_bytes(4, "little")
    tx[1028] = _sum(tx)
    return bytes(tx)


class Camera:
    def __init__(self):
        import libusb_package, usb.core
        dev = usb.core.find(idVendor=VID, idProduct=PID, backend=libusb_package.get_libusb1_backend())
        if dev is None:
            raise SystemExit("camera 04DA:2370 not found — service mode (or region-unlocked)? data cable? WinUSB (Zadig)?")
        try:
            dev.set_configuration()
        except Exception:
            pass
        self.dev = dev

    def _prep(self, i):
        self.dev.ctrl_transfer(0x40, 0, 0, i, None, TO)

    def read_block(self, start: int, timeout: int = TO) -> bytes:
        """Read one 1024 B block at a SERVICE address. Raises on timeout/bad reply; caller decides."""
        if start % 1024:
            raise ValueError("block start not 1024-aligned")
        self._prep(0)
        self.dev.write(EP_OUT, _block_frame(start), timeout=timeout)
        time.sleep(0.1)
        self._prep(1)
        if bytes(self.dev.read(EP_IN, 1, timeout=timeout)) != b"\x01":
            raise RuntimeError("bad block type byte")
        self._prep(1)
        rx = bytes(self.dev.read(EP_IN, 1030, timeout=timeout))
        if len(rx) != 1030 or rx[3] != 0x05 or rx[-2] != _sum(rx):
            raise RuntimeError(f"bad block reply {rx[:4].hex()}")
        return rx[4:4 + 1024]


def service(phys: int) -> int:
    return SERVICE | (phys & 0x7FFFFFFF)


def cmd_sanity(cam: Camera, image: str) -> int:
    img = Path(image).read_bytes()
    # The pubkey's offset differs between the two reference images: it sits at PUB-BASE in the live-RAM snapshot
    # (g80_ram.bin, live layout) and at PUB-BASE+0x100 in the decrypted program file (program.plaintext.bin).
    # Accept either so --image works with whichever reference is passed.
    refs = {"snapshot (PUB-BASE)": img[PUB - BASE: PUB - BASE + KEYLEN],
            "program file (PUB-BASE+0x100)": img[PUB - BASE + 0x100: PUB - BASE + 0x100 + KEYLEN]}
    block_start = service(PUB) & ~0x3FF
    off = service(PUB) - block_start
    live = cam.read_block(block_start)[off:off + KEYLEN]
    match = next((name for name, ref in refs.items() if ref == live and len(ref) == KEYLEN), None)
    print(f"sanity: pubkey block {block_start:#x} off {off:#x}")
    print(f"  live sha256 {hashlib.sha256(live).hexdigest()}")
    for name, ref in refs.items():
        print(f"  ref {name}: {hashlib.sha256(ref).hexdigest()}")
    print("  RESULT:", f"MATCH ({match}) — transport reads real live content, safe to probe/dump" if match
          else "NO MATCH — wrong address/build or camera not in the expected state; STOP and report")
    return 0 if match else 1


def cmd_probe(cam: Camera, start: int, count: int) -> int:
    start &= ~0x3FF
    print(f"probe: {count} blocks from phys {start:#x} (service {service(start):#x})")
    mapped = 0
    for i in range(count):
        phys = start + i * 1024
        try:
            blk = cam.read_block(service(phys), timeout=2500)
        except Exception as e:
            print(f"  {phys:#010x}  FAIL  {type(e).__name__}: {str(e)[:50]}")
            continue
        nz = sum(1 for b in blk if b)
        fp = hashlib.sha256(blk).hexdigest()[:12]
        kind = "zero" if nz == 0 else ("sparse" if nz < 64 else "content")
        print(f"  {phys:#010x}  ok   {kind:7} nz={nz:4} sha12={fp}")
        if nz:
            mapped += 1
    print(f"probe done: {mapped}/{count} blocks returned non-zero content")
    print("  -> if these look like real content (not all 'zero'/'FAIL'), the region is mapped and worth dumping")
    return 0


def cmd_dump(cam: Camera, start: int, end: int, out: str) -> int:
    start &= ~0x3FF
    end = (end + 0x3FF) & ~0x3FF
    outp = Path(out)
    have = outp.read_bytes() if outp.exists() else b""
    resume = start + (len(have) // 1024) * 1024
    buf = bytearray(have)
    gaps = []
    t0 = time.time()
    total = (end - start) // 1024
    print(f"dump phys [{start:#x},{end:#x}) = {total} blocks -> {out}"
          + (f"  (resuming at {resume:#x})" if resume > start else ""))
    for phys in range(resume, end, 1024):
        try:
            blk = cam.read_block(service(phys), timeout=3000)
        except Exception as e:
            blk = b"\0" * 1024
            gaps.append((phys, type(e).__name__))
        buf += blk
        done = (phys - start) // 1024 + 1
        if done % 256 == 0 or phys + 1024 >= end:
            outp.write_bytes(bytes(buf))                                   # checkpoint
            print(f"  {done}/{total}  {phys:#x}  gaps={len(gaps)}  {time.time()-t0:.0f}s")
    outp.write_bytes(bytes(buf))
    if gaps:
        Path(out + ".gaps.txt").write_text("\n".join(f"{a:#010x} {w}" for a, w in gaps))
    print(f"done: {len(buf)} B written, {len(gaps)} failed blocks (zero-filled; see {out}.gaps.txt)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("sanity"); s.add_argument("--image", required=True)
    p = sub.add_parser("probe"); p.add_argument("start"); p.add_argument("count", type=int)
    d = sub.add_parser("dump"); d.add_argument("start"); d.add_argument("end"); d.add_argument("out")
    # also accept leading --sanity/--probe/--dump for convenience
    argv = [a.lstrip("-") if a in ("--sanity", "--probe", "--dump") else a for a in sys.argv[1:]]
    args = ap.parse_args(argv)
    cam = Camera()
    if args.mode == "sanity":
        return cmd_sanity(cam, args.image)
    if args.mode == "probe":
        return cmd_probe(cam, int(args.start, 0), args.count)
    if args.mode == "dump":
        return cmd_dump(cam, int(args.start, 0), int(args.end, 0), args.out)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
