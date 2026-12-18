#!/usr/bin/env python3
"""Read-only gather of the G80 Connect-stage values the installer needs (battery, identity, version candidates).

Non-destructive: only 0x5c block reads over 04da:2370 (same transport as g80_ram_dump.py). Nothing is written.
It reads a few 1 KiB blocks at the GX80 candidate addresses and the known-good settings region, and prints the
bytes so the G80 addresses/semantics can be confirmed offline. Reuses g80_ram_dump.Camera.

usage (camera in service mode):  python installer/project/g80_gather_targets.py
"""
import sys, os
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
from g80_ram_dump import Camera, service

# (name, phys_addr, note) — GX80 addresses as candidates to confirm on G80
READS = [
    ("battery.bar_code (GX80 0x1d78670)", 0x1d78670, "GX80: byte 1..6, 1=full. Confirm a sane 1..6 here."),
    ("settings.init_state 0x40426",       0x40426,   "GX80 unrestricted=0; g80_ram.bin already shows 0"),
    ("settings.area_code 0x40428",        0x40428,   "area/model code"),
    ("settings.region_gate 0x4025b",      0x4025b,   ""),
    ("version @0xa0002 (GX80 vword)",     0xa0002,   "g80_ram.bin shows 0x0151 here — suspect wrong addr for G80"),
]

def main():
    cam=Camera()
    for name, addr, note in READS:
        blk_start = service(addr) & ~0x3ff
        off = service(addr) - blk_start
        try:
            blk = cam.read_block(blk_start, timeout=3000)
        except Exception as e:
            print(f"{name}: READ FAIL {type(e).__name__}: {str(e)[:40]}"); continue
        b1 = blk[off]
        h  = int.from_bytes(blk[off:off+2],"little")
        ctx = blk[max(0,off-8):off+8].hex()
        print(f"{name}")
        print(f"    @{addr:#x}  byte={b1:#x}({b1})  u16={h:#x}  ctx[-8..+8]={ctx}")
        if note: print(f"    note: {note}")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
