#!/usr/bin/env python3
"""G80 proof-of-life injector.

Goal: prove that code we place in G80 RAM actually RUNS, using only the service-mode
USB RAM protocol (0x9b read / 0x9c halfword write) -- no flash, battery-pull reversible.

Method: hook the hot FW_REDRAW function entry (live-RAM 0x1f6750) with a B.W to a small
thumb stub placed in the candidate NOVA scratch region. The stub writes a MARKER word to a
scratch address, re-executes the two displaced entry instructions, and branches back. If a
redraw occurs (press DISP / toggle menu) and the MARKER appears, our code ran on the G80.

Addresses are g80_ram.bin (base 0x20000) addresses; the USB protocol takes 0x80000000|addr
(same convention as g80_pubkey_patch.py, proven live).

Transport: pyusb + libusb_package (same backend as camgrab.py / g80_pubkey_patch.py).

Modes:
  --selftest            offline: assemble stub, round-trip every encoder, validate branch
                        encoder against real firmware bytes read from a g80_ram.bin. No camera.
  --scratch-test ADDR   live, non-destructive: write 0xBEEF to ADDR, read back, restore 0.
                        Proves the region is WRITABLE (executability still unproven until inject).
  --inject              live: save original hook bytes, write stub, verify, then install hook.
  --check               live: read MARKER, report whether our code ran.
  --restore             live: write the saved original hook bytes back (undo without battery pull).
"""
from __future__ import annotations
import argparse, struct, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---- geometry (g80_ram.bin addresses) ----
HOOK   = 0x1F6750      # FW_REDRAW live-RAM entry (verified: 002010b5 adf0e9fc 70b1...)
STUB   = 0x830000      # candidate NOVA scratch (NOVA base region >= 0x822000; reads 0xff in dump)
MARKER = 0x838000      # scratch marker word, distinct block from stub
MVAL   = 0x0000C0DE    # marker value written by the stub
DISPLACED = 4          # bytes of the hook we overwrite + must re-execute (movs r0,#0 ; push{r4,lr})
BACKUP = HERE / "g80_pol_hook.bak"

BASE, SERVICE = 0x20000, 0x80000000
VID, PID = 0x04DA, 0x2370
EP_OUT, EP_IN = 0x01, 0x82
TO = 4000
ACK = bytes.fromhex("0800ff01000000000000000000000000")


# ---------------- thumb-2 encoders ----------------
def enc_branch(addr: int, target: int, bl: int) -> bytes:
    """B.W (bl=0) / BL (bl=1), T4/T1. 4 bytes LE. Validated vs real firmware."""
    off = target - (addr + 4)
    if off % 2:
        raise ValueError("odd branch offset")
    imm = off >> 1
    if not (-(1 << 23) <= imm < (1 << 23)):
        raise ValueError("branch out of +-16MB range")
    S = (imm >> 23) & 1
    I1 = (imm >> 22) & 1
    I2 = (imm >> 21) & 1
    imm10 = (imm >> 11) & 0x3FF
    imm11 = imm & 0x7FF
    J1 = (1 - I1) ^ S
    J2 = (1 - I2) ^ S
    hw1 = 0xF000 | (S << 10) | imm10
    hw2 = (0xD000 if bl else 0x9000) | (J1 << 13) | (J2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def dec_branch(addr: int, b: bytes):
    hw1, hw2 = struct.unpack("<HH", b)
    S = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    J1 = (hw2 >> 13) & 1
    J2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7FF
    bl = (hw2 >> 14) & 1
    I1 = 1 - (J1 ^ S)
    I2 = 1 - (J2 ^ S)
    imm = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1)
    if S:
        imm -= (1 << 25)
    return addr + 4 + imm, bl


def enc_movw(rd: int, imm16: int) -> bytes:
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def enc_movt(rd: int, imm16: int) -> bytes:
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    hw1 = 0xF2C0 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def dec_mov(b: bytes):
    """decode movw/movt -> (kind, rd, imm16)"""
    hw1, hw2 = struct.unpack("<HH", b)
    i = (hw1 >> 10) & 1
    imm4 = hw1 & 0xF
    imm3 = (hw2 >> 12) & 0x7
    rd = (hw2 >> 8) & 0xF
    imm8 = hw2 & 0xFF
    imm16 = (imm4 << 12) | (i << 11) | (imm3 << 8) | imm8
    kind = "movt" if (hw1 & 0xFBF0) == 0xF2C0 else "movw"
    return kind, rd, imm16


def build_stub(stub_addr: int, marker_addr: int, mval: int, hook_addr: int,
               displaced: bytes) -> bytes:
    """Assemble the proof-of-life stub. displaced = original hook bytes we re-run."""
    code = bytearray()
    code += bytes([0x03, 0xB4])                                   # push {r0,r1}
    code += enc_movw(0, marker_addr & 0xFFFF)                     # movw r0,#lo
    code += enc_movt(0, (marker_addr >> 16) & 0xFFFF)             # movt r0,#hi
    code += enc_movw(1, mval & 0xFFFF)                            # movw r1,#marker (<=16b)
    if mval >> 16:
        code += enc_movt(1, (mval >> 16) & 0xFFFF)               # movt r1,#hi (if needed)
    code += bytes([0x01, 0x60])                                   # str r1,[r0]
    code += bytes([0x03, 0xBC])                                   # pop {r0,r1}
    code += displaced                                            # re-exec displaced entry instrs
    back = hook_addr + len(displaced)
    code += enc_branch(stub_addr + len(code), back, 0)           # b.w hook+displaced
    return bytes(code)


# ---------------- camera transport ----------------
class Camera:
    def __init__(self):
        import libusb_package, usb.core  # noqa
        dev = usb.core.find(idVendor=VID, idProduct=PID,
                            backend=libusb_package.get_libusb1_backend())
        if dev is None:
            raise SystemExit("camera 04DA:2370 not found -- service mode? data cable? WinUSB (Zadig)?")
        try:
            dev.set_configuration()
        except Exception:
            pass
        self.dev = dev

    def _prep(self, i):
        self.dev.ctrl_transfer(0x40, 0, 0, i, None, TO)

    def read_hw(self, addr: int) -> int:
        a = SERVICE + addr
        p = bytearray(16); p[0] = 8; p[2] = 0xFF; p[3] = 0x9B
        p[4:8] = a.to_bytes(4, "little"); p[14] = sum(p[1:14]) & 0xFF
        self._prep(0); self.dev.write(EP_OUT, bytes(p), timeout=TO); time.sleep(0.1)
        self._prep(1)
        if bytes(self.dev.read(EP_IN, 1, timeout=TO)) != b"\x08":
            raise RuntimeError("bad read type byte")
        self._prep(1)
        r = bytes(self.dev.read(EP_IN, 16, timeout=TO))
        if r[:4] != b"\x08\x00\xff\x36":
            raise RuntimeError(f"bad read reply {r[:4].hex()}")
        return int.from_bytes(r[4:6], "little")

    def write_hw(self, addr: int, value: int):
        a = SERVICE + addr
        p = bytearray(16); p[0] = 8; p[2] = 0xFF; p[3] = 0x9C
        p[4:8] = a.to_bytes(4, "little"); p[8:10] = (value & 0xFFFF).to_bytes(2, "little")
        p[14] = sum(p[1:14]) & 0xFF
        self._prep(0); self.dev.write(EP_OUT, bytes(p), timeout=TO); time.sleep(0.1)
        self._prep(1)
        if bytes(self.dev.read(EP_IN, 1, timeout=TO)) != b"\x08":
            raise RuntimeError("bad write type byte")
        self._prep(1)
        r = bytes(self.dev.read(EP_IN, 16, timeout=TO))
        if r != ACK:
            raise RuntimeError(f"write not acknowledged: {r.hex()}")

    def read_bytes(self, addr: int, n: int) -> bytes:
        out = bytearray()
        for i in range(0, n, 2):
            out += self.read_hw(addr + i).to_bytes(2, "little")
        return bytes(out[:n])

    def write_bytes(self, addr: int, data: bytes):
        if len(data) % 2:
            raise ValueError("write_bytes needs even length")
        for i in range(0, len(data), 2):
            self.write_hw(addr + i, data[i] | (data[i + 1] << 8))


# ---------------- selftest ----------------
def selftest(rampath: str) -> int:
    ram = Path(rampath).read_bytes()
    def at(a, n): return ram[a - BASE:a - BASE + n]
    ok = True

    # 1) branch encoder vs two real firmware BL instructions
    for a in (0x1F6754, 0x1F675C):
        real = at(a, 4)
        tgt, bl = dec_branch(a, real)
        if enc_branch(a, tgt, bl) != real:
            print(f"FAIL branch rt @ {a:#x}"); ok = False
        else:
            print(f"ok   branch rt @ {a:#x} -> {tgt:#x} bl={bl}")

    # 2) movw/movt round-trip for the exact immediates the stub uses
    for rd, imm in ((0, MARKER & 0xFFFF), (0, (MARKER >> 16) & 0xFFFF), (1, MVAL & 0xFFFF)):
        k, r, v = dec_mov(enc_movw(rd, imm))
        if not (k == "movw" and r == rd and v == imm):
            print(f"FAIL movw rt rd{rd} #{imm:#x} -> {k} r{r} {v:#x}"); ok = False
    k, r, v = dec_mov(enc_movt(0, (MARKER >> 16) & 0xFFFF))
    if not (k == "movt" and r == 0 and v == ((MARKER >> 16) & 0xFFFF)):
        print(f"FAIL movt rt -> {k} r{r} {v:#x}"); ok = False
    if ok:
        print("ok   movw/movt round-trip for stub immediates")

    # 3) validate movw decoder against a real firmware movw if we can find one
    found = None
    for off in range(0, len(ram) - 4, 2):
        hw1 = ram[off] | (ram[off + 1] << 8)
        if (hw1 & 0xFBF0) == 0xF240:                 # movw T3 opcode mask
            b = ram[off:off + 4]
            k, r, v = dec_mov(b)
            if enc_movw(r, v) == b:                   # our encoder reproduces real bytes
                found = (off + BASE, b, r, v); break
    if found:
        a, b, r, v = found
        print(f"ok   real firmware movw @ {a:#x} {b.hex()} = movw r{r},#{v:#x} (encoder matches)")
    else:
        print("WARN no validating real movw found");

    # 4) hook site must be exactly what we expect
    hb = at(HOOK, 4)
    if hb == bytes.fromhex("002010b5"):
        print(f"ok   hook site {HOOK:#x} = movs r0,#0 ; push{{r4,lr}}  ({hb.hex()})")
    else:
        print(f"FAIL hook site {HOOK:#x} = {hb.hex()} (expected 002010b5)"); ok = False

    # 5) assemble stub, disassemble back, check the terminal branch lands on hook+displaced
    displaced = hb
    stub = build_stub(STUB, MARKER, MVAL, HOOK, displaced)
    print(f"stub ({len(stub)} B): {stub.hex()}")
    tgt, bl = dec_branch(STUB + len(stub) - 4, stub[-4:])
    if tgt == HOOK + DISPLACED and bl == 0:
        print(f"ok   stub tail B.W -> {tgt:#x} (hook+{DISPLACED})")
    else:
        print(f"FAIL stub tail B.W -> {tgt:#x} bl={bl}"); ok = False

    # 6) the hook patch itself: B.W from HOOK to STUB, 4 bytes, in range, re-decodes
    patch = enc_branch(HOOK, STUB, 0)
    t2, bl2 = dec_branch(HOOK, patch)
    if t2 == STUB and bl2 == 0 and len(patch) == DISPLACED:
        print(f"ok   hook patch {patch.hex()} = B.W {HOOK:#x} -> {STUB:#x}")
    else:
        print(f"FAIL hook patch -> {t2:#x}"); ok = False

    print("\nSELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ---------------- live modes ----------------
def scratch_test(addr: int) -> int:
    cam = Camera()
    before = cam.read_hw(addr)
    print(f"read  {addr:#x} = {before:#06x}")
    cam.write_hw(addr, 0xBEEF)
    rb = cam.read_hw(addr)
    print(f"wrote 0xBEEF -> readback {rb:#06x}  {'WRITABLE' if rb == 0xBEEF else 'NOT WRITABLE'}")
    cam.write_hw(addr, 0x0000)
    print(f"restored {addr:#x} = {cam.read_hw(addr):#06x}")
    return 0 if rb == 0xBEEF else 1


def inject() -> int:
    cam = Camera()
    orig = cam.read_bytes(HOOK, DISPLACED)
    print(f"hook {HOOK:#x} original = {orig.hex()}")
    if orig != bytes.fromhex("002010b5"):
        print("hook bytes are NOT the expected entry -- wrong address or already hooked; STOP")
        return 2
    BACKUP.write_bytes(orig)
    print(f"saved original to {BACKUP}")

    stub = build_stub(STUB, MARKER, MVAL, HOOK, orig)
    print(f"stub ({len(stub)} B) -> {STUB:#x}: {stub.hex()}")

    # pre-seed marker, write stub, verify (abort before touching the hook if any mismatch)
    cam.write_hw(MARKER, 0x0000)
    cam.write_bytes(STUB, stub)
    rb = cam.read_bytes(STUB, len(stub))
    if rb != stub:
        print(f"STUB WRITE MISMATCH -- region not writable; hook UNTOUCHED, camera safe.\n got {rb.hex()}")
        return 1
    print("stub verified in RAM")
    if cam.read_hw(MARKER) != 0:
        print("WARN marker did not pre-seed to 0")

    # install hook LAST
    patch = enc_branch(HOOK, STUB, 0)
    cam.write_bytes(HOOK, patch)
    rb = cam.read_bytes(HOOK, DISPLACED)
    print(f"hook installed = {rb.hex()} {'OK' if rb == patch else 'MISMATCH'}")
    print("\nNEXT: on the camera press DISP or open/close the menu to force a redraw, then run --check")
    print("UNDO: run --restore (or just pull the battery -- RAM clears, nothing flashed)")
    return 0 if rb == patch else 1


def check() -> int:
    cam = Camera()
    v = cam.read_hw(MARKER)
    print(f"marker {MARKER:#x} = {v:#06x}  expected {MVAL & 0xFFFF:#06x}")
    if v == (MVAL & 0xFFFF):
        print("PROOF OF LIFE: our code ran on the G80.")
        return 0
    print("marker not set -- no redraw yet, or stub did not execute (region not executable).")
    return 1


def restore() -> int:
    cam = Camera()
    if not BACKUP.exists():
        print(f"no backup at {BACKUP}; pull the battery to clear RAM instead")
        return 2
    orig = BACKUP.read_bytes()
    cam.write_bytes(HOOK, orig)
    rb = cam.read_bytes(HOOK, len(orig))
    print(f"hook restored = {rb.hex()} {'OK' if rb == orig else 'MISMATCH'}")
    return 0 if rb == orig else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--selftest", metavar="RAMBIN")
    g.add_argument("--scratch-test", metavar="ADDR")
    g.add_argument("--inject", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.selftest)
    if a.scratch_test:
        return scratch_test(int(a.scratch_test, 0))
    if a.inject:
        return inject()
    if a.check:
        return check()
    if a.restore:
        return restore()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
