#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_payload_stage2_unicorn.py -- harness of the second stage loader.

Uses the simulated camera of test_payload_persist_unicorn.py (real bytes of
program, so the real 0xFF zone; two aliases on the same memory). fs_open,
fs_read, fs_close and the cache routines are simulated and destroy r0-r3 and
r12. Any write outside the zone, stack, status and file object is a fault.

Caches are NOT modelled: only the order of the calls is checked.

Usage: python test_payload_stage2_unicorn.py
"""
from __future__ import annotations

import struct
import sys

import unicorn
import unicorn.arm_const as ac

import gen_payload_hello as gh
import gen_payload_persist as gp
import gen_payload_stage2 as g2
import gen_stub_runner2_pb1 as stub
import test_payload_persist_unicorn as tp
from test_payload_persist_unicorn import R0, R4, STACK, check

BLOB = (tp.HERE / g2.OUT_BIN).read_bytes()
NOVA = (tp.HERE / g2.OUT_NOVA).read_bytes()
TEST = (tp.HERE / g2.OUT_TEST).read_bytes()
ZONE, ZSIZE = g2.ZONE, g2.ZONE_END - g2.ZONE
FF = b"\xff" * ZSIZE
OPEN, READ, CLOSE = g2.FS_OPEN, g2.FS_READ, g2.FS_CLOSE
FIELDS = ("code", "len", "sum", "readback", "first", "passes", "fsret", "close",
          "old", "ticks")
BX = bytes.fromhex("7047")


def small(n: int, seed: int = 1) -> bytes:
    """Valid file with a body of n bytes; the entry hands back at once."""
    return g2.wrap2(BX + b"\x00\xbf" + b"".join(
        struct.pack("<I", (i * 0x01000193 + seed) & 0xFFFFFFFF) for i in range(n // 4 - 1)))


def header(**kw: int) -> bytes:
    f = dict(zip(("magic", "version", "length", "total"), struct.unpack_from("<4I", TEST)))
    return struct.pack("<4I", *(f | kw).values()) + TEST[16:0x9000]


class Cam(tp.Cam):
    def __init__(self, data: bytes | None = TEST, low: bool = False) -> None:
        super().__init__(low, BLOB)
        self.files = {b"a:\\NOVA2.BIN": data, b"a:\\NOVA.BIN": NOVA}
        self.script: dict[int, int] = {}              # read number -> forced return
        self.short = 0                                # ceiling per read, 0 = none
        self.calls: list[str] = []
        self.entered: list[bool] = []
        self.sp_bad = False
        self.data = b""
        self.pos = self.reads = 0
        self.corrupt: int | None = None
        for addr, fn in ((OPEN, self.on_open), (READ, self.on_read), (CLOSE, self.on_close),
                         (g2.ENTRY, self.on_entry)):
            if addr != g2.ENTRY:
                self.poke(addr, BX)
            for a in (addr, addr & gp.LOW):
                self.mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)
        self.mu.mem_map(g2.MEDIA_BUF, g2.CHUNK)
        self.mu.mem_map(g2.SYS_TICKS & ~0xFFF, 0x1000)
        self.tick(1000)

    def tick(self, t: int) -> None:
        self.mu.mem_write(g2.SYS_TICKS, struct.pack("<I", t))
        self.now = t

    def fs(self, name: str, ret: int) -> None:
        self.calls.append(name)
        self.sp_bad |= self.mu.reg_read(ac.UC_ARM_REG_SP) % 8 != 0
        self.tick(self.now + 5)
        self.clobber(ret)

    def on_open(self, *_a) -> None:
        obj, path, mode, r3 = self.regs(R0, 4)
        name = bytes(self.mu.mem_read(path, 16)).split(b"\0")[0]
        self.data = self.files[name]
        check("fs_open: the stub's object, mode 2, 0", (obj, mode, r3) == (0x8463DE40, 2, 0))
        self.pos = 0
        self.fs("open", 0x8000000F if self.data is None else 0)

    def on_read(self, *_a) -> None:
        _obj, buf, n = self.regs(R0, 3)
        self.reads += 1
        n = min(n, len(self.data) - self.pos, self.short or n)
        self.mu.mem_write(buf, self.data[self.pos:self.pos + n])
        self.pos += n
        self.fs("read", self.script.get(self.reads, n))

    def on_close(self, *_a) -> None:
        self.fs("close", 0)

    def on_write(self, _mu, _access, addr, size, _value, _ud) -> None:
        if not ZONE <= addr <= g2.ZONE_END - size:    # the zone is allowed
            self.writes.append((addr, size))

    def on_clean(self, *_a) -> None:
        start, n = self.regs(R0, 2)
        self.log.append(("clean", start, n))
        if self.corrupt is not None and start == ZONE & gp.LOW:
            self.poke(self.corrupt, b"\0")            # DRAM different from what was written
            self.corrupt = None
        self.clobber()

    def on_entry(self, *_a) -> None:
        self.entered.append(self.mu.reg_read(ac.UC_ARM_REG_SP) % 8 == 0)
        self.log.append(("entry",))

    def st(self) -> dict[str, int]:
        return dict(zip(FIELDS, struct.unpack("<10I", self.peek(g2.STATUS + 4, 40))))

    def zone(self) -> bytes:
        return self.peek(ZONE, ZSIZE)

    def run(self, name: str, pc: int = gh.PAYLOAD_BASE) -> dict[str, int]:
        self.calls.clear()
        self.entered.clear()
        self.reads = 0
        before = self.peek(tp.WIN, tp.WIN_SIZE)
        self.start(pc, tp.ARGS, 0x84BE1235, gh.EXIT & self.alias)
        mu = self.mu
        check(f"{name}: exit 0x8411E0FC, r0-r7/SP/lr given back, SP aligned at the calls",
              mu.reg_read(ac.UC_ARM_REG_PC) == gh.EXIT & self.alias
              and self.regs(R0, 4) == tp.ARGS and self.regs(R4, 4) == tp.LIVE
              and mu.reg_read(ac.UC_ARM_REG_SP) == STACK
              and mu.reg_read(ac.UC_ARM_REG_LR) == 0x84BE1235
              and not self.sp_bad and all(self.entered))
        done = gh.PAYLOAD_BASE + len(BLOB) - 4 - len(g2.PATH2) - (-len(g2.PATH2) % 4)
        allowed = [(ZONE, ZSIZE), (g2.STATUS, 0x50), (STACK - 0x100, 0x100), (done, 4)]
        if pc != gh.PAYLOAD_BASE:                     # complete chain: plus the stub
            allowed += [(0x8463DF00, 0x5C), (gh.PAYLOAD_BASE, len(BLOB))]
        stray = [w for w in self.writes
                 if not any(lo <= w[0] and w[0] + w[1] <= lo + n for lo, n in allowed)]
        after = bytearray(self.peek(tp.WIN, tp.WIN_SIZE))
        for lo, n in allowed:
            if lo >= tp.WIN:
                after[lo - tp.WIN:lo - tp.WIN + n] = before[lo - tp.WIN:lo - tp.WIN + n]
        check(f"{name}: no write out of bounds", not stray and bytes(after) == before,
              stray[:3] or "")
        return self.st()


def loaded(c: Cam, data: bytes) -> bool:
    return c.zone() == data + FF[len(data):]


def nominal(low: bool) -> None:
    c = Cam(low=low)
    s = c.run("nominal")
    blocks = -(-len(TEST) // g2.CHUNK)
    check("open, 69 reads, close", c.calls == ["open"] + ["read"] * blocks + ["close"]
          and blocks == 69)
    total = struct.unpack_from("<I", TEST, 12)[0]
    check("status", s == dict(code=0, len=len(TEST) - 16, sum=total, readback=total, first=0,
                              passes=1, fsret=len(TEST) % g2.CHUNK, close=0, old=0,
                              ticks=5 * (blocks + 2)), s)
    check("zone = file, the rest at 0xFF", loaded(c, TEST))
    check("pattern readable at each address",
          all(struct.unpack_from("<I", c.zone(), p - ZONE)[0] == g2.pattern(p)
              for p in range(ZONE + 0x40, ZONE + len(TEST) - 4, 4)))
    check("caches of both aliases, I-cache, then entry",
          c.log == [("clean", base + off, 0x1000) for base in (ZONE, ZONE & gp.LOW)
                    for off in range(0, len(TEST), 0x1000)] + [("icache",), ("entry",)])
    end = ZONE + len(TEST)
    check("marker and address of the end function",
          struct.unpack("<2I", c.peek(g2.MARK, 8)) == (g2.MARK_VALUE, end))

    print("  -- second pass, same start")
    s = c.run("repeated")
    check("counted, nothing else", s["passes"] == 2 and s["code"] == 0
          and not c.calls and not c.log and loaded(c, TEST))


def refused(name: str, data: bytes | None, code: int, **script: object) -> Cam:
    c = Cam(data)
    c.script = script.get("script", {})
    c.corrupt = script.get("corrupt")
    s = c.run(name)
    want = ["open"] + ["read"] * c.reads + (["close"] if data is not None else [])
    check(f"{name}: code {code}, closed, no entry, zone back to 0xFF",
          s["code"] == code and c.calls == want and not c.entered and c.zone() == FF, s["code"])
    return c


def failures() -> None:
    print("\n[failures]")
    c = refused("file missing", None, g2.E_OPEN)
    check("fs_open return value logged", c.st()["fsret"] == 0x8000000F)
    for name, data, code in (
            ("empty file", b"", g2.E_SHORT), ("header cut short", TEST[:12], g2.E_SHORT),
            ("magic of NOVA.BIN", header(magic=gh.MAGIC), g2.E_HDR),
            ("version 2", header(version=2), g2.E_HDR), ("null length", header(length=0), g2.E_HDR),
            ("length not a multiple of 4", header(length=0x102), g2.E_HDR),
            ("4 bytes too long", header(length=g2.MAX_BODY + 4), g2.E_LONG),
            ("length 0xFFFFFFF0", header(length=0xFFFFFFF0), g2.E_LONG),
            ("truncated in the middle of a block", TEST[:0x50000 + 0x124], g2.E_SHORT),
            ("truncated at a block boundary", TEST[:0x50000], g2.E_SHORT),
            ("2 bytes short", TEST[:-2], g2.E_SHORT),
            ("wrong last word", TEST[:-1] + b"\0", g2.E_SUM),
            ("wrong declared sum", header(length=0x8FF0), g2.E_SUM)):
        refused(name, data, code)
    for n, err in ((1, 0x8000000B), (1, 0xA401), (2, 0xA407), (40, 0xB001), (69, 0x8000000B)):
        c = refused(f"error {err:#x} at read {n}", TEST, g2.E_READ, script={n: err})
        check("error logged", c.st()["fsret"] == err)
    refused("odd count", TEST, g2.E_SHORT, script={3: 0x3FFE})
    c = refused("DRAM different at the read-back", TEST, g2.E_COPY, corrupt=ZONE + 0x80001)
    check("different sum read back", c.st()["readback"] != c.st()["sum"])

    print("\n[zone not empty]")
    last = ZONE + len(TEST) - 1
    for at in (ZONE, ZONE + 0x80001, last):
        c = Cam()
        c.poke(at, b"\xfe")
        before = c.zone()
        s = c.run(f"byte at {at:#x}")
        check("refused, address of the word, nothing written, closed",
              s["code"] == g2.E_ZONE and s["first"] == at & ~3 and c.zone() == before
              and c.calls == ["open", "read", "close"] and not c.entered and not c.log)
    c = Cam()
    c.poke(last + 1, b"\xfe")
    s = c.run("byte right after the image")
    check("accepted: outside the length to write", s["code"] == 0 and c.peek(last + 1, 1) == b"\xfe")


def sizes() -> None:
    print("\n[limit sizes and partial reads]")
    for n in (4, g2.CHUNK - 16, g2.CHUNK - 12, g2.CHUNK, g2.MAX_BODY):
        data = small(n)
        c = Cam(data)
        s = c.run(f"body of {n:#x}")
        check("loaded and called", s["code"] == 0 and loaded(c, data) and len(c.entered) == 1)
    c = Cam(small(0x9000) + b"suite ignoree")
    check("bytes after the declared end ignored", c.run("longer file")["code"] == 0
          and loaded(c, small(0x9000)))
    c = Cam(small(0x9000))
    c.short = 0x1004
    check("partial reads", c.run("partial")["code"] == 0 and loaded(c, small(0x9000)))


def warm() -> None:
    print("\n[warm restart: the stub copies the payload again, the zone survived]")
    for name, first, second in (("same image", TEST, TEST),
                                ("shorter", TEST, small(0x5000, 7)),
                                ("longer", small(0x5000, 7), TEST)):
        c = Cam(first)
        c.run("first one")
        c.poke(gh.PAYLOAD_BASE, BLOB)
        c.files[b"a:\\NOVA2.BIN"] = second
        s = c.run(name)
        check(f"{name}: old one erased, new one exact, rest at 0xFF",
              s["code"] == 0 and s["old"] == 1 and s["passes"] == 2 and loaded(c, second)
              and len(c.entered) == 1)

    for name, at in (("modified image", ZONE + 0x80000), ("damaged mark", ZONE + 1)):
        c = Cam()
        c.run("first one")
        c.poke(gh.PAYLOAD_BASE, BLOB)
        c.poke(at, b"\x00")
        before = c.zone()
        s = c.run(name)
        check(f"{name}: refused, zone intact, address noted",
              s["code"] == g2.E_ZONE and s["first"] == ZONE and not c.entered
              and s["old"] == (2 if at > ZONE + 16 else 0) and c.zone() == before)

    c = Cam()
    c.run("first one")
    c.poke(gh.PAYLOAD_BASE, BLOB)
    c.files[b"a:\\NOVA2.BIN"] = None
    s = c.run("file removed")
    check("warm without a file: zone not touched", s["code"] == g2.E_OPEN and loaded(c, TEST))

    c = Cam()
    c.script = {30: 0xA407}
    c.run("read error")
    c.poke(gh.PAYLOAD_BASE, BLOB)
    c.script = {}
    check("warm after a failure: loads normally", c.run("new attempt")["code"] == 0
          and loaded(c, TEST))


def chain() -> None:
    print("\n[complete chain: real stub 0x02B0 -> NOVA_STAGE2.BIN -> NOVA2_TEST.BIN]")
    c = Cam()
    c.poke(stub.STUB_BASE, (tp.HERE / stub.OUT_NAME).read_bytes())
    c.poke(gh.PAYLOAD_BASE, b"\xff" * len(BLOB))
    s = c.run("chain", stub.STUB_BASE)
    check("stub 0x55555555, second stage loaded and called",
          c.peek(stub.MARKER, 4) == b"\x55" * 4 and s["code"] == 0 and loaded(c, TEST)
          and len(c.entered) == 1)
    s = c.run("next fs_open", stub.STUB_BASE)
    check("the stub does not start the loader again", s["passes"] == 1 and not c.calls)


def main() -> int:
    blob, _g = gp.assemble(g2.build)
    check("the files match the generator",
          (blob, gh.nova_wrap(blob), g2.build_test()) == (BLOB, NOVA, TEST))
    for low in (False, True):
        print(f"\n[nominal] payload through the alias {'BAS' if low else 'HAUT'}")
        nominal(low)
    failures()
    sizes()
    warm()
    chain()
    print("\nRESULT:", "PASS" if tp.ok else "FAIL")
    return 0 if tp.ok else 1


if __name__ == "__main__":
    sys.exit(main())
