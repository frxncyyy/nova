#!/usr/bin/env python3
"""Runs NOVA2_MENU.BIN in the simulated camera of lx100ii_loader: real stub -> real STAGE2 -> real menu -> hooks.

Real firmware bytes, two aliases on the same memory; the rest of the address space is absent, so a
stray access stops the emulation. acre_tsk is intercepted, then the task runs as a coroutine that yields
at each dly_tsk. Layer visibility is the firmware's, on the RAM dump. NOT modelled: caches, parallel cores, scheduler, real time, GPU.

Usage: python test/lx100ii/test_menu_unicorn.py   (after build_lx100ii.sh)
"""
import atexit
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import unicorn
import unicorn.arm_const as ac

ROOT = Path(__file__).resolve().parents[2]
WS = Path(os.environ.get("LX100II_ROOT", ROOT.parent))      # firmware, RAM dumps: see LX100II.md
sys.path.insert(0, str(ROOT / "lx100ii_loader"))
import gen_payload_hello as gh  # noqa: E402
import gen_payload_persist as gp  # noqa: E402
import gen_payload_stage2 as g2  # noqa: E402
import gen_payload_toggle as gt  # noqa: E402
import gen_stub_runner2_pb1 as stub  # noqa: E402
import test_payload_persist_unicorn as tp  # noqa: E402
import test_payload_stage2_unicorn as ts  # noqa: E402
import test_payload_toggle_unicorn as tg  # noqa: E402
from test_payload_persist_unicorn import BUFS, LIVE, R0, R4, STACK, check  # noqa: E402

OUT = ROOT / "out/lx100ii"
MENU = (OUT / "NOVA2_MENU.BIN").read_bytes()
SYM = {n: int(a, 16) for a, _t, n in (l.split() for l in (OUT / "menu.sym").read_text().splitlines())}
ST, ST_LEN = 0x84BCF200, 0xE0
VIS_SITE, VIS_WORD = 0x84021094, 0xFB65F7F1
SHADOW, APPLY = 0x05E82124, 0x84012762                # layer state (0x400 apart per output), routine that applies it
DUMP = (WS / "ram_85000000.bin").read_bytes()
TV_SITE = 0x84042E4C
LIM, LIM_WORD, LIM_OFF = 0x841836E0, 0xFCCBF657, 0xBD102000
TOUCH_SITE, TOUCH_SCAN, TOUCH_REC = 0x83F20F5C, 0x841A8D98, 0x06151288
CAM_LANG = 0x07E9E5A8                                # camera language: 1 English, 3 French
REC, REC2, CARD = 0x060965B9, 0x06096B1E, 0x05E651BE  # recording, 4K burst; card state, 2 = in place
APP = 0x05E6096C                                     # firmware screen, 1 = shooting
WRITE, REMOVE = 0x8408C218, 0x8417221E
CFG, NEW, LNG = b"a:\\NOVA.CFG", b"a:\\NOVA.NEW", b"a:\\NOVALANG.BIN"
FIND = {0x8411F524: "on_volume", 0x8411F0CC: "on_find", 0x8411F246: "on_find_close"}   # the firmware's file search
SEEK_SRV, TELL_SRV = 0x8411E506, 0x8411E594          # services called by the real fs_seek 0x8408C254
LANG_FILE = WS / "nova-release-1.0.0/NOVALANG.BIN"   # official NOVA 1.0.0
LANGS = LANG_FILE.read_bytes()
LUT, LUTS = b"a:\\NOVALUTS.BIN", (WS / "nova-release-1.0.0/NOVALUTS.BIN").read_bytes()   # official NOVA 1.0.0
SEC_SITE, WB_SITE, TABLES, TAB_LEN, REQ = 0x840234F4, 0x8413FC6C, 0x8446B716, 0x1752, 0x062CEE00
SITES = (gp.SITE, gt.KEY_SITE, VIS_SITE, TOUCH_SITE, SEC_SITE, WB_SITE)
WORDS = (gp.SITE_WORD, gt.KEY_WORD, VIS_WORD, 0xFF1CF287, 0xB088B510, 0xF013B510)
DATA, DATA_LEN = 0x84B68000, 0x84BCF000 - 0x84B68000
FRAME, FRAME_LEN = SYM["lx_frame"], 480 * 2160
ACRE, DLY = 0x83F6B21C, 0x8413C670
STACK_LEN = 0x4000
F = ("magic code swap_old swap_new key_old key_new task kill state beat loops scans mask opens keys lost swaps blits other "
     "refused frames ms ms_max blit_ms screen stack_free shown in_swap").split()
UP, DOWN, RIGHT, LEFT, TRASH, AEL, SET = 8, 0x10, 0x20, 0x40, 0x80, 0x400, 0x1000
NOVA = -1                                           # press: opens NOVA (MENU held, Open NOVA with); with the menu open, closes it (closeq, without the 4 s wait after a real shutter press)
W, H, STRIDE = 864, 480, 0x1400


def bl(site: int, sym: str) -> int:
    return struct.unpack("<I", gp.bl_bytes(site, SYM[sym]))[0]


def bw(site: int, sym: str) -> int:
    return bl(site, sym) & ~0x40000000


def hooks() -> tuple[int, ...]:
    return (bl(gp.SITE, "swap_wrap"), bl(gt.KEY_SITE, "key_wrap"), bl(VIS_SITE, "vis_wrap"), bl(TOUCH_SITE, "touch_wrap"),
            bw(SEC_SITE, "sec_wrap"), bw(WB_SITE, "wb_wrap"))


class Cam(ts.Cam):
    """ts.Cam (files, zone) + the real key glue of tg.Cam + our task."""
    on_scan, on_key, poll = tg.Cam.on_scan, tg.Cam.on_key, tg.Cam.poll

    def __init__(self, data: bytes = MENU) -> None:
        real, hooks = unicorn.Uc.hook_add, []

        def add(mu, kind, *a, **k):
            h = real(mu, kind, *a, **k)
            if kind == unicorn.UC_HOOK_MEM_WRITE:
                hooks.append(h)
            return h
        unicorn.Uc.hook_add = add
        try:
            super().__init__(data)
        finally:
            unicorn.Uc.hook_add = real
        self.all_writes = hooks
        self.mask, self.calls2, self.acre_ret, self.tsk = 0, [], 229, None
        self.sleeps: list[int] = []
        self.drawn = 0
        self.foreign: list[tuple] = []
        self.applied: list[tuple] = []
        self.mmio: set[int] = set()
        self.mu.hook_add(unicorn.UC_HOOK_MEM_UNMAPPED, self.on_absent)
        for a in (APPLY, APPLY & gp.LOW):
            self.mu.hook_add(unicorn.UC_HOOK_CODE, self.on_apply, begin=a, end=a)
        self.poke(tg.SCAN, ts.BX)
        for base in (0x05E69000, 0x06171000, 0x7F083000, CAM_LANG & ~0xFFF, REC & ~0xFFF, CARD & ~0xFFF, APP & ~0xFFF, REQ & ~0xFFF):
            self.mu.mem_map(base, 0x1000)
        self.mu.mem_write(CAM_LANG, b"\x01")
        self.mu.mem_write(CARD, b"\x02")
        self.mu.mem_write(APP, b"\x01\0\0\0")
        self.history: list[dict] = []                 # content of the card after each step that changes it
        self.wfail = None                             # write: number of bytes accepted, or error code
        self.files[LNG], self.files[LUT] = LANGS, LUTS
        self.ours = self.lost_reads = 0
        self.uncleaned = False
        for srv, fn in ((SEEK_SRV, self.on_seek), (TELL_SRV, self.on_tell), (WRITE, self.on_fwrite), (REMOVE, self.on_remove)):
            for a in (srv, srv & gp.LOW):
                self.mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)
        self.find, self.finds = None, []
        for srv, fn in FIND.items():
            for a in (srv, srv & gp.LOW):
                self.mu.hook_add(unicorn.UC_HOOK_CODE, getattr(self, fn), begin=a, end=a)
        self.mu.reg_write(ac.UC_ARM_REG_C1_C0_2, 0xF << 20)          # NEON active, as on the camera (the firmware's memclr)
        self.mu.reg_write(ac.UC_ARM_REG_FPEXC, 1 << 30)
        self.mu.mem_map(0x05E82000, 0x1000)
        self.mu.mem_write(0x05E82000, DUMP[0xE82000:0xE83000])
        self.mu.mem_map(0x05E63000, 0x1000)
        self.mu.mem_write(0x05E63000, DUMP[0xE63000:0xE64000])
        self.mu.mem_map(0x05E6F000, 0x1000)
        self.mu.mem_write(0x05E6F000, DUMP[0xE6F000:0xE70000])
        self.poke(0x840A5F48, ts.BX)                   # the firmware's indicator_set (status lamp): bx lr
        for addr, fn in ((tg.SCAN, self.on_scan), (gt.KEY_FUNC, self.on_key), (ACRE, self.on_acre)):
            for a in (addr, addr & gp.LOW):
                self.mu.hook_add(unicorn.UC_HOOK_CODE, fn, begin=a, end=a)

    # ---- NOVALANG.BIN: open/read/close simulated, the real fs_seek runs and only its two services are replaced
    def on_open(self, *a) -> None:
        obj, path, mode, r3 = self.regs(R0, 4)
        name = bytes(self.mu.mem_read(path, 24)).split(b"\0")[0]
        if name not in (CFG, NEW, LNG, LUT) and name[:6] != b"a:\\LUT":
            return super().on_open(*a)
        wr = (mode, r3) == (1, 1) and name in (CFG, NEW)
        assert wr and SYM["stack"] <= obj < SYM["stack"] + STACK_LEN or (obj, mode, r3) == (SYM["g_stream"], 2, 0), "fs_open"
        assert not self.ours, "two files open"
        self.name, self.pos = name, 0
        if wr:
            self.files[name] = b""                    # the worst case: the old content disappears as soon as the file is opened
            self.snap()
        self.data = self.files.get(name)
        ok = isinstance(self.data, bytes)
        if ok:
            self.ours = 2 if wr else 1
            self.mu.mem_write(obj, bytes([0, 0, 0, 0, 1, not wr, wr, 1]) + bytes(12) + struct.pack("<3I", 0x77, 0, 0))
        self.fs("wopen" if wr else "open", 0 if ok else self.data or 0x8000000F)

    def snap(self) -> None:
        self.history.append({k: self.files.get(k) for k in (CFG, NEW)})

    def on_fwrite(self, *_a) -> None:
        _obj, buf, n = self.regs(R0, 3)
        assert self.ours == 2 and buf < 0x10000000, "fs_write"
        self.uncleaned |= ("clean", buf | 0x80000000, n) != self.log[-1] or buf % 64 != 0
        got = bytes(self.mu.mem_read(buf, n))
        k = n if self.wfail is None else self.wfail if self.wfail < n else 0
        for part in (k // 2, k):
            self.files[self.name] = got[:part]
            self.snap()
        self.calls.append("write")
        self.ret(self.wfail if self.wfail is not None else n)

    def on_remove(self, mu, *_a) -> None:
        name = bytes(mu.mem_read(self.regs(R0, 1)[0], 16)).split(b"\0")[0]
        assert name in (CFG, NEW) and not self.ours, "fs_remove"
        had = self.files.pop(name, None)
        self.snap()
        self.calls.append("remove")
        self.ret(0 if had is not None else 0x80000010)

    def on_read(self, *a) -> None:
        if not self.ours:
            return super().on_read(*a)
        _obj, buf, n = self.regs(R0, 3)
        got = self.data[self.pos:self.pos + n]
        if buf < 0x10000000:                          # firmware 0x83F8D1DA / 0x83F99662: direct copy below 0x10000000
            self.mu.mem_write(buf, got)
            self.uncleaned |= ("clean", buf | 0x80000000, n) != self.log[-1] or buf % 64 != 0
        else:                                         # elsewhere (0x84...): announces the length but writes into another view
            self.lost_reads += 1
        self.pos += len(got)
        self.fs("read", len(got))

    def on_close(self, *a) -> None:
        self.ours = 0
        super().on_close(*a)

    def ret(self, r0: int) -> None:
        self.clobber(r0)
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    def on_seek(self, mu, *_a) -> None:
        h, _r1, lo, hi = self.regs(R0, 4)
        neg, whence, zero = struct.unpack("<3I", mu.mem_read(mu.reg_read(ac.UC_ARM_REG_SP), 12))
        assert (h, hi, neg, zero) == (0x77, 0, 0, 0) and whence in (0, 2), "fs_seek"
        self.pos = lo + (len(self.data) if whence else 0)
        self.calls.append("seek")
        self.ret(0)

    # ---- LUTS folder: the contract read in the firmware (0x0411F0CC, loop 0x03F44BF8), the callback really runs
    def on_volume(self, mu, *_a) -> None:
        drive, out = self.regs(R0, 2)
        assert drive == 0, "volume"
        mu.mem_write(out, struct.pack("<I", 0x5EED))
        self.ret(0)

    def on_find(self, mu, *_a) -> None:
        sp = mu.reg_read(ac.UC_ARM_REG_SP)
        if self.find is None:
            vol, spec, h, arr = self.regs(R0, 4)
            found, limit, h2 = struct.unpack("<3I", mu.mem_read(sp, 12))
            path, flags, top, zero, cb, _user = struct.unpack("<IHHIII", mu.mem_read(spec, 20))
            pat = bytes(mu.mem_read(path, 16)).split(b"\0")[0]
            assert vol == 0x5EED and not zero and flags == 3 and not limit and found and h2 and not self.ours and (top or cb) and (arr or cb), "fs_find"
            mu.mem_write(h, struct.pack("<I", 0))
            mu.mem_write(h2, struct.pack("<I", 0x99))
            hit = [(n[8:], 0x20) for n in self.files if n[:8] == b"a:\\LUTS\\"] + [(b"SUB.CUB", 0x10)] if pat == b"\\LUTS\\*.CUB" and cb else []
            self.find = [hit, found, cb, mu.reg_read(ac.UC_ARM_REG_LR), sp, 0]
            self.finds.append(pat)
        elif self.regs(R0, 1)[0] == 0:
            self.find[0] = []
        hit, found, cb, lr, top, n = self.find
        if not hit:
            mu.mem_write(found, struct.pack("<I", n))
            self.find = None
            mu.reg_write(ac.UC_ARM_REG_SP, top)
            mu.reg_write(ac.UC_ARM_REG_LR, lr)
            return self.ret(0xA508)
        name, attr = hit.pop(0)
        self.find[5] += 1
        mu.reg_write(ac.UC_ARM_REG_SP, top - 0x3E8)    # the stack the firmware takes
        mu.mem_write(top - 0x100, name.ljust(0x58, b"\0") + bytes([attr]) + bytes(0x27))
        self.clobber(top - 0x100)
        mu.reg_write(ac.UC_ARM_REG_LR, 0x8411F0CD)
        mu.reg_write(ac.UC_ARM_REG_PC, cb)

    def on_find_close(self, *_a) -> None:
        assert tuple(self.regs(R0, 2)) == (0, 0x99), ("fs_find_close", self.regs(R0, 2))
        self.ret(0)

    def on_tell(self, mu, *_a) -> None:
        mu.mem_write(mu.reg_read(R0 + 1), struct.pack("<Q", self.pos))
        self.ret(0)

    def on_absent(self, mu, _access, addr, _size, _v, _u) -> bool:
        """Pages that ONLY the firmware touches: RAM from the dump, registers at zero; our code stops there."""
        if g2.ENTRY <= mu.reg_read(ac.UC_ARM_REG_PC) < SYM["image_end"]:
            return False
        page = addr & ~0xFFF
        self.page(page)
        return True

    def page(self, page: int) -> None:
        self.mu.mem_map(page, 0x1000)
        if 0x05000000 <= page < 0x06000000:
            self.mu.mem_write(page, DUMP[page - 0x05000000:page - 0x05000000 + 0x1000])
        else:
            self.mmio.add(page)

    def on_apply(self, *_a) -> None:
        self.applied.append(struct.unpack("<11I", self.mu.mem_read(self.mu.reg_read(R0), 44)))

    def words(self) -> tuple[int, ...]:
        return tuple(struct.unpack("<I", self.peek(a, 4))[0] for a in SITES)

    def shadow(self) -> bytes:
        return bytes(self.mu.mem_read(SHADOW, 0x800))

    def on_acre(self, *_a) -> None:                   # firmware bytes left intact
        self.tsk = struct.unpack("<6I", self.mu.mem_read(self.mu.reg_read(R0), 24))
        self.sp_acre = self.mu.reg_read(ac.UC_ARM_REG_SP) % 8
        self.clobber(self.acre_ret & 0xFFFFFFFF)
        self.mu.reg_write(ac.UC_ARM_REG_PC, self.mu.reg_read(ac.UC_ARM_REG_LR))

    def chain(self) -> None:
        self.poke(stub.STUB_BASE, (tp.HERE / stub.OUT_NAME).read_bytes())
        self.start(stub.STUB_BASE, tp.ARGS, 0x84BE1235, gh.EXIT)
        self.boot_log, self.boot_writes = list(self.log), list(self.writes)
        for h in self.all_writes:                     # too slow for the rendering: replaced by ranges
            self.mu.hook_del(h)
        self.all_writes = []
        rw = unicorn.UC_HOOK_MEM_READ | unicorn.UC_HOOK_MEM_WRITE
        for lo, hi in ((0x03000000, 0x05000000), (tp.WIN, g2.ENTRY), (SYM["image_end"], FRAME),
                       (g2.ZONE_END, DATA), (ST + ST_LEN, tp.WIN + tp.WIN_SIZE)):
            self.mu.hook_add(rw, self.on_foreign, begin=lo, end=hi - 1)
        self.mu.hook_add(unicorn.UC_HOOK_MEM_WRITE, self.on_foreign, begin=g2.ENTRY, end=SYM["image_end"] - 1)

    def on_foreign(self, mu, access, addr, size, _v, _u) -> None:
        pc = mu.reg_read(ac.UC_ARM_REG_PC)
        low = SYM["fs_buf"] & gp.LOW
        if low <= addr and addr + size <= low + 4096 and access in (unicorn.UC_MEM_READ, unicorn.UC_MEM_WRITE):
            return                                    # our card buffer, read and written through its low alias
        if g2.ENTRY <= pc < SYM["image_end"]:         # accesses by OUR code, not by the firmware's glue
            self.foreign.append((hex(pc), access, hex(addr), size))

    # ---- the task: one turn = up to the next dly_tsk
    def spawn(self) -> None:
        _atr, exinf, fn, _pri, size, stk = self.tsk
        mu = self.mu
        mu.reg_write(R0, exinf)
        mu.reg_write(ac.UC_ARM_REG_SP, stk + size)
        mu.reg_write(ac.UC_ARM_REG_LR, 0xFFFFFFFE)
        self.ctx, self.next = mu.context_save(), fn

    def turn(self, limit: int = 0) -> bool:
        """One turn; limit > 0: stops half way after that many instructions (preemption)."""
        mu = self.mu
        mu.context_restore(self.ctx)
        mu.emu_start(self.next | 1, DLY, timeout=0 if limit else 60_000_000, count=limit)
        pc = mu.reg_read(ac.UC_ARM_REG_PC)
        done = pc & ~1 == DLY
        assert done or limit, f"the task does not yield any more, pc {pc:#x}"
        if done:
            self.sleeps.append(mu.reg_read(R0))
            n = self.s("frames")                      # a frame costs about 40 ms on the camera (measured: 28 + copy)
            self.tick(self.now + self.sleeps[-1] + (40 if n != self.drawn else 0))
            self.drawn = n
            self.clobber(0)
            pc = mu.reg_read(ac.UC_ARM_REG_LR)
        self.ctx, self.next = mu.context_save(), pc
        return done

    def settle(self) -> int:
        """Turns until the menu stops drawing; returns the number of frames."""
        first = last = self.s("frames")
        still = 0
        for _ in range(400):
            self.turn()
            n = self.s("frames")
            still, last = (still + 1 if n == last else 0), n
            if still == 3:
                return n - first
        check("the menu settles", False)
        return 0

    def s(self, *names: str):
        v = dict(zip(F, struct.unpack(f"<{len(F)}I", self.peek(ST, len(F) * 4))))
        return v[names[0]] if len(names) == 1 else tuple(v[n] for n in names)

    def press(self, key: int, n: int = 12) -> None:
        if key == NOVA:
            if self.s("state") == 3 and self.s("shown"):
                return self.poke(ST + 0x88, struct.pack("<I", 1))
            key, n = SET, 60
        self.poll(0, 0, *[key] * n, 0, 0)

    def osd(self, i: int = 0) -> bytes:
        return bytes(self.mu.mem_read(BUFS[i], tp.SIZE))


def visible(buf: bytes) -> bytes:
    return b"".join(buf[y * STRIDE:y * STRIDE + W * 4] for y in range(H))


def outside(buf: bytes) -> bytes:
    return b"".join(buf[y * STRIDE + W * 4:(y + 1) * STRIDE] for y in range(H)) + buf[H * STRIDE:]


SIMDIR = None
def sim(script: str, name: str, lang: int = 1) -> bytes:
    """The PC simulator plays the same keys; returns the picture in OSD format."""
    global SIMDIR
    if SIMDIR is None:                               # a folder per process: the suite runs in parallel
        SIMDIR = Path(tempfile.mkdtemp(prefix="lx_sim_"))
        atexit.register(shutil.rmtree, SIMDIR, True)
        (SIMDIR / "NOVALUTS.BIN").write_bytes(LUTS)
    (SIMDIR / "NOVALANG.BIN").write_bytes(LANGS)
    subprocess.run([ROOT / "host/sim_lx.exe", SIMDIR, f"{script} !{name}", str(lang)], check=True, stdout=subprocess.DEVNULL)
    rgb = (SIMDIR / f"{name}.ppm").read_bytes().split(b"255\n", 1)[1]
    out = bytearray(b"\xff") * (W * H * 4)            # word 0xRRGGBBAA, little-endian: AA BB GG RR
    out[3::4], out[2::4], out[1::4] = rgb[0::3], rgb[1::3], rgb[2::3]
    return bytes(out)


def ready() -> Cam:
    c = Cam()
    c.chain()
    c.spawn()
    for _ in range(4):
        c.turn()
    c.poll(0, 0)
    return c


def quiet(c: Cam) -> None:
    """start-up message already over (group hud)"""
    c.poke(SYM["bc_state"], bytes(4))
    c.turn()
    c.turn()


def opened() -> Cam:
    c = ready()
    c.press(NOVA)
    c.settle()
    return c


def boot() -> None:
    print("\n[chain: stub 0x02B0 -> NOVA_STAGE2.BIN -> NOVA2_MENU.BIN]")
    c = Cam()
    firmware = c.peek(tp.WIN, tp.WIN_SIZE)
    c.chain()
    check("exit 0x8411E0FC, r0-r7/SP/lr given back",
          c.mu.reg_read(ac.UC_ARM_REG_PC) == gh.EXIT and c.regs(R0, 4) == tp.ARGS and c.regs(R4, 4) == LIVE
          and c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK and c.mu.reg_read(ac.UC_ARM_REG_LR) == 0x84BE1235)
    check("stage2 code 0, menu code 0, kill 0", (c.st()["code"], *c.s("code", "kill")) == (0, 0, 0))
    want = hooks()
    check("sites hooked to our wrappers, words found and read back in the status",
          c.words() == want
          and c.s("swap_old", "key_old", "swap_new", "key_new") == (gp.SITE_WORD, gt.KEY_WORD, *want[:2]))
    check("acre_tsk: TA_ACT, priority 180, our own 16 KB stack, SP aligned",
          c.tsk == (2, 0, SYM["lx_task"] | 1, 180, STACK_LEN, SYM["stack"]) and c.sp_acre == 0 and c.s("task") == 229)
    cleans = [x[1:] for x in c.boot_log if x[0] == "clean"]
    last = [(a, 4) for s in SITES for a in (s, s & gp.LOW)]
    low = {a for a, _n in cleans}
    check("low alias of data and image cleaned BEFORE use; sites cleaned last, then I-cache",
          cleans[-24:] == [*last[:6], (LIM, 4), (LIM & gp.LOW, 4), *last[6:8], (TV_SITE, 4), (TV_SITE & gp.LOW, 4), (0x8403E020, 4), (0x0403E020, 4), (0x83FAC140, 4), (0x03FAC140, 4), (0x840E5294, 4), (0x040E5294, 4), (0x84117CE0, 4), (0x04117CE0, 4), *last[8:]] and c.boot_log[-1] == ("icache",)
          and all(p & gp.LOW in low for p in [*range(DATA, DATA + DATA_LEN, 0x1000), *range(FRAME, g2.ZONE_END, 0x1000)]))
    after = bytearray(c.peek(tp.WIN, tp.WIN_SIZE))
    for lo, n in ((g2.ZONE, len(MENU)), (DATA, DATA_LEN), (ST, ST_LEN), (g2.STATUS, 0x50), *((a, 4) for a in SITES),
                  (gh.PAYLOAD_BASE, 0x1000), (stub.STUB_BASE, 0x1000), (0x8463DE40, 0x11C)):
        after[lo - tp.WIN:lo - tp.WIN + n] = firmware[lo - tp.WIN:lo - tp.WIN + n]
    check("nothing else written in 32 MB", bytes(after) == firmware)
    check("exact image in the zone", c.peek(g2.ZONE, len(MENU)) == MENU)

    print("  -- before the task is ready")
    c.press(NOVA)
    check("key ignored", c.s("opens", "state") == (0, 0))
    check(".data copied by the entry, .bss at zero, stack marked",
          c.peek(DATA, SYM["data_end"] - DATA) == MENU[16 + SYM["data_load"] - g2.ENTRY:]
          and [a for a in range(SYM["bss_start"], SYM["bss_end"], 4) if any(c.peek(a, 4))] == sorted((SYM["armed"], SYM["raw_seen"])) and struct.unpack("<I", c.peek(SYM["raw_seen"], 4))[0] == SET and c.peek(SYM["stack"], STACK_LEN) == b"\xef" * STACK_LEN)
    c.spawn()
    c.turn()
    check("the task sleeps 2 s first", c.sleeps == [2000] and c.s("state") == 1)
    c.turn()
    check("menu ready, nothing on screen", c.s("state", "shown", "frames") == (2, 0, 0))


def browse() -> None:
    print("\n[tour: pixels of the ARM binary = PC simulator]")
    c = ready()
    for b in BUFS:
        c.mu.mem_write(b, tp.ui(5))
    image = c.peek(g2.ZONE, len(MENU))
    worst = 0
    steps = (("home", NOVA, "", 0), ("films", SET, "S", 0x101), ("4th film", RIGHT, "SRRR", 0x101), ("detail", 0x200, "SRRRQ", 0x203),
             ("next film", RIGHT, "SRRRQR", 0x203), ("back to shelf", TRASH, "SRRRQRB", 0x102), ("next shelf", DOWN, "SRRRQRBD", 0x102),
             ("back home", TRASH, "SRRRQRBDB", 0), ("tile", RIGHT, "SRRRQRBDBR", 0), ("Live LUT page", SET, "SRRRQRBDBRS", 0x101), ("back from LUT", TRASH, "SRRRQRBDBRSB", 0), ("Video tile", RIGHT, "SRRRQRBDBRSBR", 0), ("Video page", SET, "SRRRQRBDBRSBRS", 0x101), ("back", TRASH, "SRRRQRBDBRSBRSB", 0), ("next tile", RIGHT, "SRRRQRBDBRSBRSBR", 0),
             ("Overlays page", SET, "SRRRQRBDBRSBRSBRS", 0x101),
             ("guide 2.39", RIGHT, "SRRRQRBDBRSBRSBRSR", 0x101), ("choice", SET, "SRRRQRBDBRSBRSBRSRS", 0x101), ("choice closed", TRASH, "SRRRQRBDBRSBRSBRSRSB", 0x101))
    for i, (name, key, script, _scr) in enumerate(steps):
        for _ in range(3 if name == "4th film" else 1):
            c.press(key)
            n = c.settle()
        want = sim(script, f"t{i}")
        a, b = c.osd(0), c.osd(1)
        got = visible(a)
        bad = sum(want[k:k + 4] != got[k:k + 4] for k in range(0, len(want), 4)) if visible(a) != want else 0
        check(f"{name}: two buffers identical to the simulator, {n} frames", visible(a) == want == visible(b), f"{bad} pixels differ" if bad else "")
        worst = max(worst, n)
        if not i:
            check("outside 864x480: intact", outside(a) == outside(tp.ui(5)) == outside(b))
    check("NVS2 image never modified", c.peek(g2.ZONE, len(MENU)) == image)
    sites = {hex(x) for x in (gp.LCD_REC,)}
    check("no access by our code to the firmware's memory", not [f for f in c.foreign if f[2] not in sites], c.foreign[:3] or "")
    free = c.s("stack_free")
    stack = c.peek(SYM["stack"], STACK_LEN)
    check("stack: more than half never touched", free == len(stack) - len(stack.lstrip(b"\xef")) // 4 * 4 and free > STACK_LEN // 2,
          f"{STACK_LEN - free} bytes used of {STACK_LEN}")
    check("sleeps of the task", set(c.sleeps) == {2000, 30, 16, 4}, set(c.sleeps))


def swaps() -> None:
    print("\n[swaps while the menu is open]")
    c = opened()
    menu = visible(c.osd())
    good = regs = True
    for _ in range(12):
        c.present()
        f = next(e for e in c.log if e[0] == "funnel")
        w = next(e for e in c.log if e[0] == "wait")
        s = next(e for e in c.log if e[0] == "swap")
        good &= all(visible(b) == menu for b in s[2]) and [e[0] for e in c.log].index("wait") < [e[0] for e in c.log].index("swap")
        regs &= f[1:] == (tp.SURF, f[2], f[3], f[4], (gp.SITE + 4) | 1) and w[1] == 0 and c.mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET \
            and c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK and c.regs(R4, 4) == LIVE
        c.turn()
    check("12 swaps: the UI is covered BEFORE each presentation", good)
    check("registers, SP and lr given back to the firmware", regs)
    check("status", c.s("swaps", "blits", "refused", "in_swap") == (12, 12, 0, 0), c.s("swaps", "blits"))
    used = [a for a in range(STACK - 0x400, STACK, 4) if bytes(c.mu.mem_read(a, 4)) != bytes(4)]
    check("stack of the GUI task (firmware glue included)", STACK - used[0] < 0x200, f"{STACK - used[0]} bytes")

    c.present(tp.SCR_TV)
    s = next(e for e in c.log if e[0] == "swap")
    check("TV surface: not touched", c.s("other") == 1 and c.s("blits") == 12)

    print("  -- swap in the middle of a rendering (preemption)")
    c.press(SET)
    for k in (3_000, 200_000, 900_000, 5_000_000):
        mid = c.turn(k)
        c.present()
        check(f"cut after {k} instructions: swap without error", c.mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET and not mid)
    c.settle()
    check("final picture right", visible(c.osd(0)) == sim("S", "t") == visible(c.osd(1)))

    print("  -- closing")
    quiet(c)
    c.press(NOVA)
    c.settle()
    zero = bytes(W * H * 4)
    check("closed: transparent buffers, outside intact", visible(c.osd(0)) == zero == visible(c.osd(1)) and c.s("shown", "state") == (0, 2))
    for b in BUFS:
        c.mu.mem_write(b, tp.ui(7))
    c.present()
    s = next(e for e in c.log if e[0] == "swap")
    check("menu closed: transparent swap, no GPU wait and no write", s[2] == [tp.ui(7)] * 2 and "wait" not in [e[0] for e in c.log])
    c.press(NOVA)
    c.settle()
    check("reopens on home or on the screen it was left at", c.s("shown", "state", "opens") == (1, 3, 2))
    for _ in range(4):
        if c.s("shown"):
            c.press(TRASH)
            c.settle()
    check("trash from home: closes too", c.s("shown", "screen") == (0, 0xFFFFFFFF))
    c.press(SET)
    c.settle()
    check("menu closed: the navigation keys do nothing", c.s("shown") == 0 and c.s("lost") == 0)
    check("no access by our code to the firmware's memory", not c.foreign, c.foreign[:3] or "")


CFGOFF = {n: 4 * i for i, n in enumerate(re.findall(r"\w+", " ".join(re.findall(r"^    int ([^;]+);", re.sub(r"/\*.*?\*/", "", (ROOT / "src/feat.h").read_text(encoding="utf-8"), flags=re.S).split("} config;")[0], re.M)).replace(" int ", " ")))}


def combo() -> None:
    """Open NOVA with (NOVA's fw.c) and the lamp of the Start-up indicator."""
    print("\n[opening and lamp]")
    COMBO, LAMP = SYM["cfg"] + CFGOFF["open_combo"], 0x840A5F48
    out = lambda c: struct.unpack("<I", c.mu.mem_read(gt.KEY_MASK, 4))[0]

    def scan(c: Cam, *ks: int) -> list[int]:          # what the camera receives at each scan
        r = []
        for k in ks:
            c.poll(k)
            r.append(out(c))
        return r
    for i, (key, name) in enumerate(((SET, "MENU"), (0x800, "DISP"), (0x10000, "Fn1"))):
        c = ready()
        c.poke(COMBO, struct.pack("<I", i))
        check(f"{name} short: masked while held, replayed for 8 scans at the release, does not open", scan(c, *[key] * 54, *[0] * 10) == [0] * 54 + [key] * 8 + [0] * 2 and c.s("opens") == 0)
        check(f"{name} held: opens once, the camera sees nothing", scan(c, *[key] * 90, *[0] * 12) == [0] * 102 and c.s("opens") == 1)
        c.settle()
        check(f"{name}: menu on screen", c.s("state", "shown") == (3, 1))
        c.poke(ST + 0x88, struct.pack("<I", 1))
        c.settle()
        rest = [k for k in (SET, 0x800, 0x10000) if k != key]
        check(f"{name}: the other two keys pass at once", [scan(c, k, k, 0)[:2] for k in rest] == [[k, k] for k in rest])
    c = ready()
    c.poll(*[AEL] * 100, 0, 0)
    c.settle()
    check("AF/AE LOCK no longer opens", c.s("opens", "shown") == (0, 0))
    c.poke(COMBO, struct.pack("<I", 1))
    c.poke(SYM["fn_lock"], b"\1")
    c.poke(SYM["cfg"] + CFGOFF["g9_lock_disp"], struct.pack("<I", 1))
    check("Operation lock on DISP: no opening, no replay", scan(c, *[0x800] * 90, *[0] * 10) == [0] * 100 and c.s("opens") == 0)
    c = ready()
    c.tick(c.now + 2000)
    check("silent task: MENU stays with the camera", scan(c, *[SET] * 60, 0) == [SET] * 60 + [0] and c.s("opens") == 0)
    c = ready()
    c.poke(ST + 0x1C, struct.pack("<I", 2))
    check("kill switch: MENU stays with the camera", scan(c, *[SET] * 60, 0) == [SET] * 60 + [0] and c.s("opens") == 0)

    def lamp(mode: int, off: int = 0, block: int = 0) -> list[tuple[int, int]]:
        """(duration, state) seen at the lamp; off: the camera switches it off at that moment; block: the task is then held up"""
        c = Cam()
        log = []

        def on_lamp(mu, *_a) -> None:
            assert mu.reg_read(R0) == 1
            log.append((c.now, mu.reg_read(R0 + 1)))
            mu.mem_write(0x05E6FD02, bytes([log[-1][1]]))
        for a in (LAMP, LAMP & gp.LOW):
            c.mu.hook_add(unicorn.UC_HOOK_CODE, on_lamp, begin=a, end=a)
        c.files[b"a:\\NOVA.CFG"] = f"# NOVA settings v2: x\nsplash={mode}\nend\n".encode()
        c.chain()
        c.spawn()
        while c.now < 14000:
            c.turn()
            t = c.now - log[0][0] if log else 0
            if off and t >= off:
                log.append((c.now, 0))
                c.mu.mem_write(0x05E6FD02, b"\0")
                off = 0
            if block and t >= 500:
                c.tick(c.now + block)
                block = 0
        return [(b - a, v) for (a, v), (b, _w) in zip(log, log[1:] + log[-1:])]
    shape = lambda r: [v for _d, v in r]
    good = [1, 0] * 3 + [1, 0]
    for mode, name in enumerate(("Off", "LED", "Screen", "LED + Screen")):
        r = lamp(mode)
        check(f"{name}: lamp", shape(r) == good and all(100 <= d <= 200 for d, _v in r[:6]) and 750 <= r[6][0] <= 850 if mode & 1 else r == [], r)
    r = lamp(1, off=1200)
    check("switched off by the camera during the end: lit again at once", shape(r) == good[:7] + [0, 1, 0] and r[7][0] <= 60 and 750 <= r[6][0] + r[7][0] + r[8][0] <= 850, r)
    r = lamp(1, block=1500)
    check("task held up 1.5 s: three blinks and the end stay visible", shape(r) == good and 750 <= r[6][0] <= 850, r)


def keys() -> None:
    print("\n[keys]")
    c = ready()
    c.poll(*[SET] * 100)
    c.settle()
    check("held 1 s: a single opening", c.s("opens", "kill", "shown") == (1, 0, 1))
    c.poll(0, 0)
    n = c.s("keys")
    c.poll(SET, 0, 0, SET, 0, 0)
    check("bounce of a single reading ignored", c.s("keys") == n)
    c.poll(SET, SET, SET, 0, 0, kind=1)
    check("message 0xE001 (old mask) ignored", c.s("keys") == n)
    c.press(0x10000)
    c.press(0x100000)
    check("Fn1, LVF not passed on", c.s("keys") == n)
    c.press(0x200)
    check("Q.MENU passed on: film details", c.s("keys") == n + 1)
    c.settle()
    for _ in range(20):
        c.press(RIGHT)
        c.press(LEFT)
    check("queue full: 32 kept, 8 counted as lost", c.s("lost") == 8, c.s("lost"))
    c.settle()
    check("the menu still follows", c.s("shown") == 1)
    c.calls.clear()
    c.poll(SET)
    ours = c.calls[-1]
    ref = tg.booted()
    ref.poll(SET)
    check("the original function receives the same arguments as with NOVA_TOGGLE", ours == ref.calls[-1])


def breakers() -> None:
    print("\n[kill switches]")
    c = opened()
    c.tick(c.now + 1600)
    for b in BUFS:
        c.mu.mem_write(b, tp.ui(7))
    c.present()
    s = next(e for e in c.log if e[0] == "swap")
    check("task silent for 1.6 s: the camera's UI comes back", c.s("blits") == 0 and s[2] == [tp.ui(7)] * 2)
    c.turn()
    c.present()
    check("the task runs again: menu covers again", c.s("blits") == 1)
    c.poll(0, 0, *[AEL] * 305)
    c.settle()
    check("AF/AE LOCK held 3 s: kill 2, screen given back", c.s("kill", "shown") == (2, 0) and visible(c.osd()) == bytes(W * H * 4))
    c.poll(0, 0)
    c.press(NOVA)
    c.settle()
    check("nothing more until the next start", c.s("shown", "blits") == (0, 1))
    c = opened()
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    c.present()
    check("kill written over USB: transparent swap at once", c.s("blits") == 0)
    c.settle()
    check("then menu closed and buffers given back", c.s("shown") == 0 and visible(c.osd()) == bytes(W * H * 4))


def limit() -> None:
    """Video page: the 29:59 limit, judged by the real code of the video engine."""
    print("\n[29:59 limit]")
    words = lambda c: {struct.unpack("<I", c.mu.mem_read(a, 4))[0] for a in (LIM, LIM & gp.LOW)}

    def limited(c: Cam) -> int:                       # what the wrapper called by the video engine answers
        keep = c.mu.context_save()
        c.mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        c.mu.reg_write(ac.UC_ARM_REG_LR, tp.RET | 1)
        c.mu.emu_start(0x041836DF, tp.RET, count=500)
        got = c.mu.reg_read(R0), c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK
        c.mu.context_restore(keep)
        return got[0] if got[1] else -1
    status = lambda c: struct.unpack("<I", c.peek(ST + 0xA4, 4))[0]

    def page() -> Cam:
        c = opened()
        for k in (RIGHT, RIGHT, SET):
            c.press(k)
            c.settle()
        return c
    c = page()
    check("at start and with the page open: original limit", words(c) == {LIM_WORD} and limited(c) == 1 and status(c) == 0)
    before = c.peek(0x84183600, 0x200)
    c.press(SET)
    c.settle()
    after = c.peek(0x84183600, 0x200)
    check("SET: 4 bytes changed through both aliases, the video engine is no longer limited",
          words(c) == {LIM_OFF} and limited(c) == 0 and status(c) == 1 and before[:0xE0] + after[0xE0:0xE4] + before[0xE4:] == after)
    check("the three hooks stay in place", c.words() == hooks())
    c.press(NOVA)
    c.settle()
    check("NOVA closed: the limit stays lifted", limited(c) == 0)
    c.press(NOVA)
    c.settle()
    c.press(SET)
    c.settle()
    check("restored from the menu: original bytes and answer", c.peek(0x84183600, 0x200) == before and limited(c) == 1 and status(c) == 0)
    c.press(SET)
    c.settle()
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    c.settle()
    c.turn()
    check("kill switch: original limit", words(c) == {LIM_WORD} and limited(c) == 1)
    near = range(0x041836DC, 0x041836E8)
    check("no other access to the firmware", not [f for f in c.foreign if int(f[2], 16) & gp.LOW not in (*near, 0x03FDB07C, 0x03FDB080)], c.foreign[:3] or "")
    for name, at in (("site", LIM), ("before", LIM - 4), ("after", LIM + 4), ("test", 0x83FDB07C)):
        c = page()
        c.poke(at, bytes([c.peek(at, 1)[0] ^ 1]))
        old = words(c)
        c.press(SET)
        c.settle()
        check(f"unexpected byte ({name}): refused, nothing written", words(c) == old and status(c) == 2)


def touch() -> None:
    """The real code around 0x83F20F5C; only the reading of the panel (I2C) is replaced."""
    print("\n[touch screen]")

    class T(Cam):
        def finger(self, st: int, x: int = 0, y: int = 0, new: int = 1) -> int:
            """one pass of the camera's task; returns 1 if the message goes to the original interface"""
            def scan(mu, *_a) -> None:
                assert mu.reg_read(R0) == TOUCH_REC and mu.reg_read(R0 + 1) == 0
                mu.mem_write(TOUCH_REC, struct.pack("<5H", x, y, 0, 0, st))
                mu.reg_write(R0, new)
                mu.reg_write(ac.UC_ARM_REG_PC, mu.reg_read(ac.UC_ARM_REG_LR))
            mu, keep = self.mu, self.mu.context_save()
            hooks = [mu.hook_add(unicorn.UC_HOOK_CODE, scan, begin=a, end=a) for a in (TOUCH_SCAN, TOUCH_SCAN & gp.LOW)]
            mu.reg_write(ac.UC_ARM_REG_SP, STACK)
            live = [0x1000 + i for i in range(8)]
            for i, v in enumerate(live):
                mu.reg_write(R4 + i, v)
            mu.emu_start(0x83F20F55, 0x83F20F60, count=2000)
            got = mu.reg_read(R0)
            assert mu.reg_read(ac.UC_ARM_REG_PC) == 0x83F20F60 and mu.reg_read(ac.UC_ARM_REG_SP) == STACK and self.regs(R4, 8) == live
            for h in hooks:
                mu.hook_del(h)
            mu.context_restore(keep)
            return got

        def tap(self, x: int, y: int) -> list[int]:      # x, y: menu space 720x480
            for _ in range(10):
                self.turn()
            out = [self.finger(1, x * 8 // 9, y)]
            self.settle_n(2)
            out.append(self.finger(2, x * 8 // 9, y))
            self.settle()
            return out

        def settle_n(self, n: int) -> None:
            for _ in range(n):
                self.turn()
    extra = lambda c: struct.unpack("<3I", c.peek(ST + 0xA8, 12))
    c = T()
    c.mu.mem_map(TOUCH_REC & ~0xFFF, 0x1000)
    c.chain()
    c.spawn()
    for _ in range(3):
        c.turn()
    c.poll(0, 0, 0, 0)
    check("menu closed: everything goes to the camera, nothing to NOVA", [c.finger(1, 5, 5), c.finger(3, 9, 9), c.finger(2, 9, 9), c.finger(0, 0, 0, 0)] == [1, 1, 1, 0] and extra(c)[0] == 0)
    c.finger(1, 300, 200)
    c.press(NOVA)
    c.settle()
    home = c.osd()
    check("finger put down before the opening: stays with the camera until its release", [c.finger(3, 310, 200), c.finger(2, 310, 200)] == [1, 1] and extra(c)[0] == 0)
    for _ in range(10):
        c.turn()
    check("touch on the Overlays tile: page open, camera not told", c.tap(630, 130) == [0, 0] and c.s("screen") == 0x101 and c.osd() != home)
    check("coordinates: 640 -> 720, limited", extra(c)[2] == 2 << 28 | (630 * 8 // 9) * 9 // 8 << 12 | 130)
    page = c.osd()
    for _ in range(10):
        c.turn()
    c.finger(1, 500, 200)
    for i in range(60):                                # burst without letting the task run
        c.finger(3, 500 - i * 5, 200)
    c.finger(2, 200, 200)
    c.settle()
    check("burst of 60 drags: release never lost, next section", extra(c)[1] == 0 and c.osd() != page and c.s("screen") == 0x101)
    for _ in range(10):
        c.turn()
    c.mu.mem_write(SHADOW + 0x2E0, struct.pack("<I", 0x050002D0))
    c.settle()
    before = c.osd()
    c.tap(50, 30)
    check("eye at the viewfinder: the nose controls nothing, the camera does not see it either", c.s("screen") == 0x101 and c.osd() == before)
    c.mu.mem_write(SHADOW + 0x2E0, struct.pack("<I", 0x036001E0))
    c.settle()
    c.tap(50, 30)
    check("back to the monitor: Back returns home", c.s("screen") == 0)
    for _ in range(10):
        c.turn()
    c.finger(1, 600, 30)
    c.settle_n(2)
    c.press(NOVA)
    c.settle()
    check("menu closed with the finger down: the rest hidden from the camera, then it gets its touch screen back",
          [c.finger(3, 600, 40), c.finger(2, 600, 40), c.finger(1, 5, 5), c.finger(2, 5, 5)] == [0, 0, 1, 1])
    c.press(NOVA)
    c.settle()
    got = c.tap(680, 30)
    c.turn()
    check("touching the cross closes NOVA", got == [0, 0] and c.s("shown", "state") == (0, 2))
    c.press(NOVA)
    c.settle()
    c.finger(1, 100, 100)
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    check("kill switch: touch screen given back at once", c.finger(3, 100, 100) == 1)
    check("only the record is read, never written by us", not [f for f in c.foreign if int(f[2], 16) & gp.LOW not in range(LIM & gp.LOW, (LIM & gp.LOW) + 4)], c.foreign[:3] or "")


def refusals() -> None:
    print("\n[refusals: no site touched]")
    for name, at, code in (("swap bl", gp.SITE, 1), ("swap signature", 0x847A0630, 2), ("key bl", gt.KEY_SITE, 4),
                           ("key signature", 0x83FCD008, 5), ("layer bl", VIS_SITE, 8), ("layer routine", 0x84012764, 8),
                           ("constructor", 0x84020FC8, 8), ("lock taken", 0x84020F8C, 8), ("lock released", 0x840213F4, 8),
                           ("touch bl", TOUCH_SITE, 10), ("touch reader", TOUCH_SCAN + 4, 10), ("touch record", 0x83F211BC, 10)):
        c = Cam()
        c.poke(at, bytes([c.peek(at, 1)[0] ^ 1]))
        before = c.words()
        c.chain()
        check(f"{name} modified: code {code}, no task", c.s("code", "kill") == (code, 1) and c.tsk is None
              and c.words() == before and c.st()["code"] == 0)
    c = Cam()
    c.acre_ret = -25
    c.chain()
    check("acre_tsk refused: code 7, original sites", c.s("code", "kill", "task") == (7, 1, 0xFFFFFFE7)
          and c.words() == WORDS)

    class Bad(Cam):
        site = 0

        def on_clean(self, *a) -> None:
            start = self.regs(R0, 1)[0]
            super().on_clean(*a)
            if self.site and start == self.site:
                self.site = 0
                self.poke(start, b"\0\0\0\0")
    for site, code in zip(SITES, (3, 6, 9, 11)):
        c = Bad()
        c.site = site
        c.chain()
        check(f"wrong read-back of {site:#x}: code {code}, the four original bl restored, kill 1", c.s("code", "kill") == (code, 1) and c.words() == WORDS)


def overlays() -> None:
    print("\n[AF mark and level gauge: the firmware's real constructor, routine and leaves]")
    def word(b: bytes, o: int) -> int:
        return struct.unpack_from("<I", b, o)[0]
    def others(b: bytes) -> bytes:                    # everything but the word of layer A of the monitor
        return b[:0x1CC] + b[0x1D0:]
    def fw_pass(c: Cam, out: int, mask: int, force: int) -> tuple:
        c.applied.clear()
        c.start(0x84020FC6, [out, mask, force, 0], RET_OK | 1, RET_OK)
        ok = c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK and c.regs(R4, 4) == LIVE
        check(f"firmware pass ({out}, {mask:#x}, {force}): stack and registers given back", ok and len(c.applied) == 1)
        return c.applied[0]
    RET_OK = tp.RET
    c = ready()
    stock = fw_pass(c, 0, 0, 1)
    base = c.shadow()
    print("     original request", [hex(x) for x in stock], "word", hex(word(base, 0x1CC)), "registers", [hex(p) for p in sorted(c.mmio)])
    check("menu closed: request intact, layer shown as in the dump", stock[8] == 1 and word(base, 0x1CC) == 0x10001C41)
    c.applied.clear()
    c.press(NOVA)
    c.settle()
    check("opening: ONE pass, only v[4] and v[8] set to zero", c.applied == [tuple(0 if i in (4, 8) else x for i, x in enumerate(stock))], c.applied)
    check("the firmware switches the layer off (0x10001C40) and changes nothing else",
          word(c.shadow(), 0x1CC) == 0x10001C40 and others(c.shadow()) == others(base) and struct.unpack("<I", c.peek(ST + 0x94, 4))[0] == 0x10001C40)
    lock = bytes(c.mu.mem_read(0x60000 + 0x13 * 64, 4))
    check("lock 0x13 released, interrupts enabled again", lock == bytes(4) and not c.mu.reg_read(ac.UC_ARM_REG_CPSR) & 0x80)
    check("the firmware asks for it again with the menu open: stays off", fw_pass(c, 0, 0, 1)[8] == 0 and word(c.shadow(), 0x1CC) & 1 == 0)
    tv = fw_pass(c, 1, 0xFF, 0)
    check("TV output: request intact", tv[0] == 1 and tv[1] == 1 and tv[4] | tv[8])
    c.mu.mem_write(SHADOW, base)
    blank = fw_pass(c, 0, 0x01, 0)
    check("monitor switched off by the firmware: request intact", blank[1] == 0)
    again = fw_pass(c, 0, stock_mask(c), 0)
    check("mask changed during the menu: still off", again[4] == again[8] == 0)
    c.applied.clear()
    c.press(NOVA)
    c.settle()
    check("closing: ONE pass, original request, layer back exactly as it was", c.applied == [stock] and c.shadow() == base, c.applied)
    for name, hide in (("half-press", lambda: c.poke(ST + 0x88, struct.pack("<I", 1))), ("kill", lambda: c.poke(ST + 0x1C, struct.pack("<I", 9)))):
        c.press(NOVA)
        c.settle()
        off = word(c.shadow(), 0x1CC) & 1
        hide()
        c.settle()
        check(f"{name}: layer off, then back", off == 0 and c.shadow() == base and c.s("shown") == 0)
    c = opened()
    c.tick(c.now + 1600)
    check("silent task: the firmware's next pass gives the layer back", fw_pass(c, 0, 0, 1)[8] == 1 and c.shadow()[:0x400] == base[:0x400])
    check("no access by our code to the firmware's memory", not c.foreign, c.foreign[:3] or "")


def guides() -> None:
    """Guides on a real capture of live view (osd0.bin, 16:9), then the viewfinder."""
    print("\n[frame guides and viewfinder]")
    cam = (WS / "osd0.bin").read_bytes()[:H * STRIDE].ljust(tp.SIZE, b"\0")
    shadow = lambda o, v: c.mu.mem_write(SHADOW + o, struct.pack("<I", v))
    layers = lambda v: c.mu.mem_write(0x05E63E4C, bytes([v]))
    def camera() -> None:                             # the camera redraws both buffers, then swaps
        for b in BUFS:
            c.mu.mem_write(b, cam)
        c.present()
    def lines(b: bytes) -> tuple[int, int]:           # (pixels of line, damaged pixels of the camera)
        w, o = memoryview(b).cast("I"), memoryview(cam).cast("I")
        return sum(1 for x in w if x == 0xFFFFFFFD), sum(1 for x, y in zip(w, o) if y and x != y)
    real = tp.ui
    tp.ui = lambda _n: cam                            # what the GPU delivers during the wait
    try:
        c = ready()
        quiet(c)
        camera()
        check("no setting: live view intact, no GPU wait", c.osd(0) == cam == c.osd(1) and "wait" not in [e[0] for e in c.log])
        c.press(NOVA)
        c.settle()
        for k in (RIGHT, DOWN, SET, RIGHT):      # Guides page, 2.39:1; outside 40 % as in NOVA
            c.press(k)
            c.settle()
        check("the menu hides everything during the setting", lines(c.osd())[0] == 0)
        c.press(NOVA)
        c.settle()
        check("closing: guides drawn by the task, without a swap", c.osd(0) == c.osd(1) and lines(c.osd())[0] == 4 * 864)
        for _ in range(3):
            camera()
            n, broken = lines(c.osd(0))
            check("new picture from the camera: guides back before the swap, icons intact",
                  n > 3300 and not broken and c.osd(0) == c.osd(1) and [e for e in c.log if e[0] == "swap"][0][2][0] == c.osd(0), (n, broken))
        dark = memoryview(c.osd()).cast("I")[50 * 1280 + 300]
        check("outside darkened to 40 %", dark == 101, hex(dark))
        layers(0x98)
        c.turn()
        c.turn()
        check("camera menu or playback: guides removed", c.osd(0) == cam == c.osd(1))
        camera()
        check("and not put back by the swap", c.osd(0) == cam)
        layers(0x99)
        c.turn()
        c.turn()
        check("back to live view: guides back", lines(c.osd())[0] > 3300)
        shadow(0x244, 0x024001E0)
        shadow(0x248, 0xB0)
        shadow(0x24C, 1)
        c.turn()
        c.turn()
        got = memoryview(c.osd()).cast("I")
        xs = {i % 1280 for i, x in enumerate(got) if x == 0xFFFFFFFD}
        check("aspect ring on 1:1: guides moved to the new picture", (min(xs), max(xs)) == (144, 719), (min(xs), max(xs)))
        shadow(0x244, 0xFFFF0001)
        c.turn()
        c.turn()
        check("absurd geometry: no guide, capture intact", c.osd(0) == cam)
        for o, v in ((0x2E0, 0x050002D0), (0x244, 0x03E6029A), (0x248, 0xAC), (0x24C, 13)):
            shadow(o, v)
        c.press(NOVA)
        c.settle()
        a = memoryview(c.osd()).cast("I")
        check("viewfinder: NOVA covers the whole 1280x720", all(x & 255 == 255 for x in a) and c.osd(0) == c.osd(1))
        shadow(0x2E0, 0x036001E0)
        c.settle()
        c.turn()
        check("back to the monitor with the menu open: complete 864x480 picture", all(memoryview(visible(c.osd())).cast("I")[i] & 255 == 255 for i in range(0, W * H, 7))
              and memoryview(c.osd()).cast("I")[10] >> 8 != 0)
        c.poke(ST + 0x1C, struct.pack("<I", 9))
        c.settle()
        camera()
        check("kill: nothing left", c.osd(0) == cam)
        check("no access by our code to the firmware's memory", not c.foreign, c.foreign[:3] or "")
    finally:
        tp.ui = real


def stock_mask(_c: Cam) -> int:
    """Cached mask of the monitor in the dump (first byte of the constructor's block)."""
    lit = struct.unpack("<I", _c.peek((0x84020FCA + 4 & ~3) + 0x45C, 4))[0]
    return DUMP[lit - 0x05000000]


def warm() -> None:
    print("\n[warm restart: zone and data survived, firmware reloaded]")
    c = opened()
    c.press(SET)
    c.settle()
    d = Cam()
    for lo, n in ((g2.ZONE, g2.ZONE_END - g2.ZONE), (DATA, DATA_LEN), (0x84BCF000, 0x400)):
        d.poke(lo, c.peek(lo, n))
    d.chain()
    d.spawn()
    for _ in range(4):
        d.turn()
    d.poll(0, 0)
    d.press(NOVA)
    d.settle()
    check("stage2 accepts the intact image, the menu starts from scratch", (d.st()["code"], d.st()["old"]) == (0, 1)
          and d.s("code", "opens", "shown") == (0, 1, 1) and visible(d.osd()) == sim("", "t"))


def languages() -> None:
    print("\n[languages: NOVALANG.BIN read from the card]")
    c = ready()
    low = []
    for a in (CAM_LANG, REC, CARD):
        c.mu.hook_add(unicorn.UC_HOOK_MEM_READ | unicorn.UC_HOOK_MEM_WRITE, lambda _m, acc, a, n, _v, _u: low.append((acc, a, n)),
                      begin=a & ~0xFFF, end=a | 0xFFF)

    def byte(a: int, n: int) -> None:
        c.mu.mem_write(a, bytes([n]))

    def wait(ms: int) -> None:
        end = c.now + ms
        while c.now < end:
            c.turn()

    def home() -> tuple[bytes, list[str]]:            # opens, looks, closes
        c.calls.clear()
        c.press(NOVA)
        c.settle()
        v = visible(c.osd())
        c.press(TRASH)
        c.settle()
        return v, [x for x in c.calls if isinstance(x, str)]   # without the keys
    en, fr = sim("", "t"), sim("", "t", 3)
    check("English: the simulator's picture, card never read", home() == (en, []))
    byte(CAM_LANG, 3)
    v, calls = home()
    check("camera in French: French, file opened and closed once", v == fr != en and [x for x in calls if x != "read"] == ["open", "seek", "close"], calls)
    check("language already loaded: not read again at the next opening", home() == (fr, []))
    page = c.peek(0x84BCF000, 0x200)
    good = [(n, home()[0] == sim("", "t", n)) for n in (0, 2, 5, 8, 12, 20, 23, 28, 29, 255) if byte(CAM_LANG, n) is None]
    check("10 other camera values, Russian and absurd ones included: the simulator's picture", all(g for _n, g in good), [n for n, g in good if not g] or "")
    check("the largest block (Russian) does not overflow into the status pages", c.peek(0x84BCF000, 0x200) == page)
    byte(CAM_LANG, 1)
    c.press(NOVA)
    c.settle()
    for k in (RIGHT, DOWN, RIGHT, SET, RIGHT, RIGHT, RIGHT, RIGHT):   # Interface page, Language: English, Italiano, Deutsch, Francais
        c.press(k)
        c.settle()
    check("chosen by hand: applied at once", visible(c.osd()) == sim("RDRSRRRR", "t"))
    byte(CAM_LANG, 2)
    c.press(TRASH)
    c.settle()
    check("the choice wins over the camera", visible(c.osd()) == sim("RDRSRRRRB", "t", 2))

    c = ready()
    byte(CAM_LANG, 3)
    c.files[b"a:\\NOVALANG.BIN"] = None
    check("file missing: English", home() == (en, ["open"]))
    c.files[b"a:\\NOVALANG.BIN"] = 0xB001
    check("file system busy: English", home() == (en, ["open"]))
    for what, bad in (("truncated", LANGS[:60000]), ("empty", b""), ("another file", b"NOVA" + LANGS[4:]), ("block too large", LANGS[:104] + struct.pack("<I", 0x40000) + LANGS[108:])):
        c.files[b"a:\\NOVALANG.BIN"] = bad
        v, calls = home()
        check(f"file {what}: English, file closed", v == en and calls[-1] == "close" and not c.ours, calls)
    c.files[b"a:\\NOVALANG.BIN"] = LANGS
    for a, name in ((REC, "recording"), (REC2, "4K burst")):
        byte(a, 1)
        wait(100)
        check(f"{name} running: card never touched", home() == (en, []))
        byte(a, 0)
        wait(100)
        check(f"{name} over for less than 2 s: not yet", home() == (en, []))
    wait(2100)
    byte(CARD, 0)
    check("card removed: never read", home() == (en, []))
    byte(CARD, 2)
    wait(100)
    check("card back for less than 4 s: not yet", home() == (en, []))
    wait(4100)
    check("then French", home()[0] == fr)
    check("camera states: read, never written, nothing around them", {x[0] for x in low} == {unicorn.UC_MEM_READ} and {x[1] for x in low} == {CAM_LANG, REC, REC2, CARD}, {hex(x[1]) for x in low})
    check("no other access to the firmware", not c.foreign, c.foreign[:3] or "")
    check("every read served, high cache line cleaned before each", not c.lost_reads and not c.uncleaned, c.lost_reads)
    n = c.s("stack_free")
    check("stack: more than half never touched by our code", n > STACK_LEN // 2, n)


def cfgs(c: Cam) -> tuple:                            # saved, failures, deferred, reading
    return struct.unpack("<3Ii", c.peek(ST + 0xC0, 16))


def settings() -> None:
    print("\n[settings: NOVA.CFG]")

    def wait(c: Cam, ms: int) -> None:
        end = c.now + ms
        while c.now < end:
            c.turn()

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def boot(**files) -> Cam:
        c = Cam()
        for k, v in files.items():
            c.files[{"cfg": CFG, "new": NEW}[k]] = v
        c.chain()
        c.poll(0, 0)
        c.spawn()
        c.turn()
        wait(c, 1500)
        return c

    def val(f: bytes) -> dict:
        return dict(x.split("=") for x in f.decode().splitlines() if "=" in x)
    fs = lambda c: [x for x in c.calls if isinstance(x, str)]
    cv = lambda c, sym: struct.unpack("<I", c.peek(SYM[sym], 4))[0]
    c = boot()
    check("no file: defaults, nothing written", cfgs(c) == (0, 0, 0, 0) and not c.history and "wopen" not in c.calls, cfgs(c))
    wait(c, 5000)
    c.calls.clear()
    keys(c, NOVA, TRASH)
    wait(c, 3000)
    check("menu opened and closed without a change: card not touched", not fs(c), fs(c))
    keys(c, NOVA, RIGHT, DOWN, SET, RIGHT, RIGHT, DOWN, RIGHT, DOWN, RIGHT)          # guide 2:1, outside 60 %, safe area 90 %
    wait(c, 6000)
    check("menu open: nothing written", not c.history)
    keys(c, TRASH, TRASH)
    wait(c, 600)
    f = c.files[CFG]
    check("menu closed: saved and read back, copy removed", cfgs(c)[:2] == (1, 0) and NEW not in c.files and not c.ours, cfgs(c))
    check("file: NOVA's format", f.startswith(b"# NOVA settings v2: ") and f.endswith(b"\nend\n") and val(f) == {
        "look": "0", "look_strength": "100", "look_colour": "1", "film_var": "0", "lut": "0", "film_wb": "1", "wb_ab": "0", "wb_gm": "0", "rec_limit_off": "0", "guides": "2", "guide_dim": "3", "safe": "1", "theme": "0", "lang": "0", "touch_ctl": "1", "hud": "1", "splash": "3", "open_combo": "0", "rec_frame2": "0",
        "alc_off": "0", "g9_isolo": "0", "g9_eo_multi": "0", "g9_eo_centre": "0", "g9_eo_spot": "0", "g9_night_lcd": "0", "g9_night_lcdlv": "3", "g9_night_evf": "0", "g9_night_evflv": "3", "g9_night_luma": "1", "g9_boot": "0", "texture": "0", "sscan": "0", "sscan_hz": "5000", "grain": "1", "grain_type": "0",
        "g9_lock_cursor": "1", "g9_lock_dial": "1"} | {k: "0" for k in ("g9_af_mag", "g9_af_hold", "g9_af_disp", "g9_af_force", "g9_fna_btn", "g9_fna_fn", "g9_fnb_btn", "g9_fnb_fn", "g9_lock_disp", "g9_rec_wb")} | {k: "0" for k in TONE + MIX}, val(f))
    check("order: copy, read-back, file, read-back, removal", [x for x in fs(c) if x != "read"] == ["wopen", "write", "close", "open", "close"] * 2 + ["remove"], fs(c))
    hist = c.history
    wait(c, 6000)
    check("nothing more afterwards", cfgs(c)[0] == 1)
    old = f.replace(b"guides=2", b"guides=5").replace(b"guide_dim=3", b"guide_dim=1")
    d = boot(cfg=old)
    keys(d, NOVA, RIGHT, DOWN, SET, DOWN, DOWN, RIGHT, TRASH, TRASH)
    wait(d, 600)
    new = val(d.files[CFG])
    check("restart: settings restored, then changed", cfgs(d)[3] == 1 and (new["guides"], new["guide_dim"], new["safe"]) == ("5", "1", "2"), new)
    seen = []
    for h in [{CFG: old, NEW: None}, *d.history]:     # power cut after each step: the old or the new one must be read back
        e = boot(**{k: v for k, v in (("cfg", h[CFG]), ("new", h[NEW])) if v is not None})
        seen.append((cfgs(e)[3], val(bytes(e.peek(SYM["nova_scratch"], 600)).split(b"\0")[0]).get("safe")))
    check(f"power cut at each of the {len(d.history)} steps: old or new setting, never lost", all(a in (1, 2) and v in ("1", "2") for a, v in seen), seen)
    for what, h in (("cut in the middle", f[:90]), ("empty", b""), ("unreadable", bytes(range(1, 255)) * 20)):
        e = boot(cfg=h)
        keys(e, NOVA)
        check(f"NOVA.CFG {what}, no copy: defaults, normal menu", (cfgs(e)[3] <= 0 or what == "unreadable") and cv(e, "cfg_load_result") == cfgs(e)[3] & 0xFFFFFFFF and visible(e.osd()) == sim("", "t"), cfgs(e))
    e = boot(cfg=f.replace(b"guides=2", b"guides=99").replace(b"safe=1", b"vq=5\nsafe=x"))
    keys(e, NOVA, RIGHT, DOWN, SET)
    check("out-of-range values and unknown keys: ignored", visible(e.osd()) == sim("RDSDRU", "t"))
    e = boot(cfg=f.replace(b"rec_limit_off=0", b"rec_limit_off=1").replace(b"lang=0", b"lang=2"))
    check("at start-up: 29:59 limit lifted, the camera's bytes checked", struct.unpack("<I", e.peek(LIM, 4))[0] == LIM_OFF)
    keys(e, NOVA)
    check("at start-up: chosen language applied", visible(e.osd()) != sim("", "t") and "seek" in e.calls)
    keys(e, RIGHT, DOWN, DOWN, SET, DOWN, SET)              # Tools: reset
    for _ in range(3):
        if CFG in e.files:
            keys(e, SET)
    check("Reset NOVA settings: file deleted, limit restored", CFG not in e.files and struct.unpack("<I", e.peek(LIM, 4))[0] == LIM_WORD, fs(e)[-4:])
    keys(e, TRASH, TRASH)
    wait(e, 3000)
    check("after the reset: no file created again", CFG not in e.files)

    change = (NOVA, RIGHT, DOWN, SET, RIGHT, TRASH, TRASH)
    for name, addr, bad, good in (("recording running", REC, 1, 0), ("4K burst running", REC2, 1, 0), ("card absent", CARD, 0, 2), ("playback", APP, 2, 1)):
        c = boot()
        c.mu.mem_write(addr, bytes([bad]))
        wait(c, 100)
        keys(c, *change)
        wait(c, 6000)
        no = not c.history
        c.mu.mem_write(addr, bytes([good]))
        wait(c, 1000)
        soon = not c.history
        wait(c, 6000)
        check(f"{name}: no write, then saved", no and (soon or addr == APP) and CFG in c.files and cfgs(c)[0] == 1, (no, soon, cfgs(c)))
    c = boot()
    keys(c, *change[:-2])
    c.poll(*[1] * 12, 0, 0)                            # half-press: closes the menu
    wait(c, 3700)
    no = not c.history
    wait(c, 1500)
    check("shutter: 4 s without a write", no and cfgs(c)[0] == 1, (no, cfgs(c)))
    for what, w in (("card full", 40), ("error", 0x8000000C)):
        c = boot(cfg=old)
        c.wfail = w
        keys(c, *change)
        wait(c, 3000)
        check(f"{what}: the old file is never touched", c.files[CFG] == old and cfgs(c)[0] == 0 and cfgs(c)[1] == 1 and not c.ours, cfgs(c))
        n = c.calls.count("wopen")
        wait(c, 20000)
        check(f"{what}: no hammering on the card", c.calls.count("wopen") == n == 1, n)
        c.wfail = None
        wait(c, 61000)
        check(f"{what}, then a healthy card: saved", cfgs(c)[0] == 1 and c.files[CFG] != old, cfgs(c))
    c = boot()
    c.mu.mem_write(ST + 0x1C, struct.pack("<I", 9))
    keys(c, *change)
    wait(c, 6000)
    check("kill switch: no write", not c.history)
    check("data written through the low alias, high line cleaned before", not c.uncleaned and not d.uncleaned)
    check("no other access to the firmware", not d.foreign, d.foreign[:3] or "")
    n = d.s("stack_free")
    check("stack: more than half never touched by our code", n > STACK_LEN // 2, n)


def packed(tab: bytes) -> bytes:
    """Order of the hardware nodes: eight sub-grids by parity, each in eight groups by the axes at the edge."""
    out = []
    for d in range(8):
        for g in (0, 4, 1, 2, 5, 6, 3, 7):
            for y in range(d >> 2 & 1, 9, 2):
                for cb in range(d >> 1 & 1, 9, 2):
                    for cr in range(d & 1, 9, 2):
                        if (y == 8) << 2 | (cr == 8) << 1 | (cb == 8) == g:
                            a, b, c = tab[((y * 9 + cb) * 9 + cr) * 3:][:3]
                            out += [a, c | b << 6]
    return struct.pack("<1458H", *out)


def record(name: str) -> bytes:
    return next(LUTS[8 + i * 2212 + 24:][:2187] for i in range(326) if LUTS[8 + i * 2212:][:20].split(b"\0")[0].decode() == name)


IMG, NODES, REGS = 0x06200000, 0x05E8AD3C, 0x7C02C200


def call(c: Cam, fn: int, r0: int) -> dict:       # returns the registers written; stack and registers must be preserved
    writes, mu = {}, c.mu
    keep = mu.context_save()
    h = mu.hook_add(unicorn.UC_HOOK_MEM_WRITE, lambda _m, _a, at, n, v, _u: writes.__setitem__(at, v & (1 << 8 * n) - 1), begin=0x70000000, end=0x7FFFFFFF)
    for i in range(8):
        mu.reg_write(R4 + i, 0x44440000 + i)
    mu.reg_write(R0, r0)
    mu.reg_write(ac.UC_ARM_REG_SP, STACK)
    mu.reg_write(ac.UC_ARM_REG_LR, tp.RET | 1)
    mu.emu_start(fn | 1, tp.RET, count=200000)
    ok = mu.reg_read(ac.UC_ARM_REG_SP) == STACK and [mu.reg_read(R4 + i) for i in range(8)] == [0x44440000 + i for i in range(8)] and mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET
    mu.hook_del(h)
    mu.context_restore(keep)
    assert ok, "back"
    return writes


def hw_lut(c: Cam, unit: int) -> tuple[bytes, dict]:
    sec = struct.pack("<IBBHI", unit, 0, 0, 0, 0) + bytes(0xB78 - 12)
    c.mu.mem_write(IMG, sec)
    c.mu.mem_write(NODES, b"\xEE" * 0x2000)
    w = call(c, 0x040234F4, IMG)
    assert bytes(c.mu.mem_read(IMG, 0xB78)) == sec, "firmware section modified"
    out = b""                                     # eight blocks of at most 125 nodes, announced by {count, address}
    for i in range(8):
        n, at = struct.unpack("<H2xI", c.mu.mem_read(NODES + unit * 0x40 + i * 8, 8))
        out += bytes(c.mu.mem_read(at, n * 4)) if n != 0xEEEE else b""
    return out, w


def prep(c: Cam) -> Cam:
    c.mu.mem_map(IMG, 0x1000)
    done = {a for lo, hi, _p in c.mu.mem_regions() for a in range(lo, hi, 0x1000) if 0x05E8A000 <= a < 0x05E8D000}
    for a in {0x05E8A000, 0x05E8B000, 0x05E8C000} - done:
        c.page(a)
    return c


def films() -> None:
    """Films: judged by the firmware's real code that sends the LUT (0x040234F4) and the gains (0x0413FC6C) to the hardware."""
    print("\n[films]")
    rom = None

    lut = hw_lut

    def gains(c: Cam, unit: int) -> tuple[int, ...]:
        g = (0x400 + 500, 0x400, 0x402, 0x400 + 900)
        img = bytearray(0x100)
        struct.pack_into("<I", img, 0, unit)
        for o in (0x10, 0x2E, 0x44, 0x4C, 0x54):
            struct.pack_into("<4H", img, o, *g)
        c.mu.mem_write(IMG, bytes(img))
        w = call(c, 0x0413FC6C, IMG)
        got = bytes(c.mu.mem_read(IMG, 0x100))
        all3 = {struct.unpack_from("<4H", got, o) for o in (0x10, 0x2E, 0x44)} | {tuple(w[REGS + unit * 0x800 + 0x42 + i * 2] for i in range(4))}
        assert len(all3) == 1 and got[0x4C:0x5C] == bytes(img[0x4C:0x5C]), "gains"
        return tuple(round(a * 100 / b) for a, b in zip(all3.pop(), g))

    def keys(c: Cam, *k: int) -> Cam:
        for x in k:
            c.press(x)
            c.settle()
        return c
    look = lambda c: struct.unpack("<I", c.peek(ST + 0xD0, 4))[0]
    tables = lambda c: c.peek(TABLES, TAB_LEN)
    req = lambda c: struct.unpack("<I", c.mu.mem_read(REQ, 4))[0]
    ptrs = lambda c, row: struct.unpack("<4I", c.peek(0x8446BD7C + row * 0x18 + 4, 16))

    def fresh() -> Cam:
        return prep(ready())

    c = fresh()
    rom = tables(c)
    base = [lut(c, u) for u in (0, 1)]
    check("no film: the camera's sections and gains intact", all(b[0] == b"" for b in base) and gains(c, 0) == gains(c, 1) == (100,) * 4 and look(c) == 0)
    keys(c, NOVA, SET)
    check("shelf open: nothing written", tables(c) == rom and req(c) == 0)
    c.press(SET)
    n = c.settle()
    check("loading animation played", n > 15, n)
    check("SET loads the film: status, recompute request", (look(c), req(c)) == (9 << 8 | 7, 1), hex(look(c)))
    nm = c.peek(SYM["lut_name"], 20 * 326)
    names = [nm[i * 20:][:20].split(b"\0")[0].decode() for i in range(326)]
    got = [lut(c, u) for u in (0, 1)]
    hit = [n for n in names if packed(record(n)) == got[0][0]]
    check("LUT sent by the real firmware, units 0 and 1: exact table of NOVALUTS.BIN", hit and got[0][0] == got[1][0], hit)
    print("    film 9 ->", hit)
    check("white balance of the film: B 95, V 99, R 107 % on the three copies and the hardware", gains(c, 0) == gains(c, 1) == (95, 99, 99, 107), gains(c, 0))
    rows = [*range(1, 6), *range(9, 0x18), *range(0x23, 0x27), *range(0x37, 0x3B)]
    std = c.peek(SYM["rec_standard"], 42)
    check("curve: the 28 rows of the 7 styles carry NOVA's standard curve", all(len({*ptrs(c, r)}) == 1 and c.peek(ptrs(c, r)[0], 42) == std for r in rows))
    fam = rom[0xBEE:]
    now = tables(c)
    check("colours: families 0 to 4 = Standard; following families and other rows intact",
          now[0xBEE:] == fam[:0x13E] * 5 + fam[0x13E * 5:] and now[:0x666] == rom[:0x666]
          and all(now[0x666 + i * 0x18:][:0x18] == rom[0x666 + i * 0x18:][:0x18] for i in range(0x3B) if i not in rows))
    old = {ptrs(c, 1)[0]}
    keys(c, TRASH, DOWN, SET, LEFT, LEFT)              # Fine-tune: strength 80 %
    g80 = gains(c, 0)
    half = lut(c, 0)[0]
    check("strength 80 %: LUT and balance follow, curve through a new pointer", half not in (got[0][0], b"") and g80 == (97, 99, 99, 105) and ptrs(c, 1)[0] not in old, g80)
    keys(c, RIGHT, RIGHT, DOWN, DOWN, SET)
    check("film balance off: original gains, full LUT", gains(c, 0) == (100,) * 4 and lut(c, 0)[0] == got[0][0])
    keys(c, SET, TRASH, TRASH)
    check("menu closed: the film stays", lut(c, 1)[0] == got[0][0] and not c.s("shown"))
    end = c.now + 8000
    while c.now < end:
        c.turn()
    saved = c.files.get(CFG, b"")
    check("film saved in NOVA.CFG", b"look=9\n" in saved and b"look_strength=100\n" in saved)
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    off = lut(c, 0)[0]
    c.turn()
    c.turn()
    check("kill switch: LUT and gains transparent at once, original tables at the next turn", off == b"" and gains(c, 0) == (100,) * 4 and tables(c) == rom)
    d = Cam()
    d.files[CFG] = saved
    d.chain()
    prep(d)
    d.poll(0, 0)
    d.spawn()
    end = d.now + 6000
    while d.now < end:
        d.turn()
    check("at start-up: film restored without opening the menu", lut(d, 0)[0] == got[0][0] and look(d) == 9 << 8 | 7 and req(d) == 1, hex(look(d)))
    keys(d, NOVA, SET, SET)
    check("SET on the loaded film: removed, original tables to the byte", tables(d) == rom and look(d) == 0 and lut(d, 0)[0] == b"" and gains(d, 1) == (100,) * 4)
    for what, data in (("missing", None), ("truncated", LUTS[:8 + 2212 * 3]), ("damaged", LUTS[:8] + LUTS[8:].replace(record(hit[0]), b"\xff" * 2187))):
        e = Cam()
        e.files[LUT] = data
        e.chain()
        prep(e)
        e.spawn()
        for _ in range(4):
            e.turn()
        e.poll(0, 0)
        keys(e, NOVA, SET, SET)
        check(f"NOVALUTS.BIN {what}: no LUT sent, menu alive", lut(e, 0)[0] == b"" and not look(e) & 3 and e.s("state") == 3)
    e.files[LUT] = LUTS
    keys(e, SET, SET)
    check("file back: the film loads at the next attempt", lut(e, 0)[0] == got[0][0])
    e = fresh()
    e.poke(TABLES + 100, bytes([rom[100] ^ 1]))
    keep = tables(e)
    keys(e, NOVA, SET, SET)
    check("unknown tables: refused, nothing written", tables(e) == keep and look(e) >> 31 == 1 and lut(e, 0)[0] == b"" and req(e) == 0)
    for at in (SEC_SITE + 4, WB_SITE + 8, 0x841530B8):
        e = Cam()
        e.poke(at, bytes([e.peek(at, 1)[0] ^ 1]))
        e.chain()
        check(f"unexpected byte near {at:#x}: code 12, no hook", e.s("code", "kill") == (12, 1) and e.words()[:1] == WORDS[:1])
    allow = lambda f: TABLES <= int(f[2], 16) | 0x80000000 < TABLES + TAB_LEN or int(f[2], 16) in (REQ, gp.LCD_REC)
    bad = [f for f in c.foreign + d.foreign if not allow(f) and not IMG <= int(f[2], 16) < IMG + 0x1000]
    check("no other access to the firmware", not bad, bad[:4] or "")
    print("    free stack", d.s("stack_free"))


def cube_file(n: int, title: str, f) -> bytes:
    v = [x / (n - 1) for x in range(n)]
    return (f'TITLE "{title}"\r\n# trial\r\nLUT_3D_SIZE {n}\r\n' + "".join("%.6f %.6f %.6f\r\n" % f(r, g, b) for b in v for g in v for r in v)).encode()


def cube_table(f, lift: bool = False) -> bytes:
    """Floating point reference: NOVA's tools/cube2gx3.py, for an affine cube (interpolation is exact there)."""
    out, code = [], [min(255, 32 * i) for i in range(9)]
    for y in code:
        for cb in code:
            for cr in code:
                a, u, v = (32 + y * .875, (cb - 128) * .875, (cr - 128) * .875) if lift else (y, cb - 128, cr - 128)
                rgb = a + 1.402 * v, a - .344136 * u - .714136 * v, a + 1.772 * u
                clip = [min(255, max(0, x)) for x in rgb]
                r, g, b = (x + w * 255 - k for x, w, k in zip(rgb, f(*(k / 255 for k in clip)), clip))
                l = .299 * r + .587 * g + .114 * b
                out += [min(63, max(0, int((x / 4 + .5) // 1))) for x in (l, 128 + (b - l) / 1.772, 128 + (r - l) / 1.402)]
    return bytes(out)


def unpacked(h: bytes) -> bytes:
    """Inverse of packed()."""
    v, at, tab = struct.unpack("<1458H", h), iter(range(0, 1458, 2)), bytearray(2187)
    for d in range(8):
        for g in (0, 4, 1, 2, 5, 6, 3, 7):
            for y in range(d >> 2 & 1, 9, 2):
                for cb in range(d >> 1 & 1, 9, 2):
                    for cr in range(d & 1, 9, 2):
                        if (y == 8) << 2 | (cr == 8) << 1 | (cb == 8) == g:
                            i = next(at)
                            tab[((y * 9 + cb) * 9 + cr) * 3:((y * 9 + cb) * 9 + cr) * 3 + 3] = bytes((v[i] & 63, v[i + 1] >> 6 & 63, v[i + 1] & 63))
    return bytes(tab)


TONE = ["t_contrast", "t_shadows", "t_highlights", "t_mid", "t_black", "t_white"]        # order of the page
MIX = [f"cm_{k}{i}" for k in "sh" for i in range(8)]


def tuned(rec: bytes, v: dict) -> bytes:
    """NOVA curve after the tone setting, redone separately in floating point, then rounded like a record."""
    xs, ys = [0], [0]
    for i in range(28):
        xs.append(xs[-1] + (1 << (rec[i // 2] >> 4 * (i & 1) & 15)))
        ys.append(ys[-1] + 32 * rec[14 + i])
    width, clip = [6, 6, *[7] * 12, *[8] * 6, *[9] * 4, 10, 11, 12, 12], lambda y: min(1, max(0, y))
    out, x, acc = bytearray(width[2 * i] | width[2 * i + 1] << 4 for i in range(14)), 0, 0
    for w in width:
        x = min(16384, x + (1 << w))
        k = next(i for i in range(28) if x <= xs[i + 1])
        y = (ys[k] + (ys[k + 1] - ys[k]) * (x - xs[k]) / (xs[k + 1] - xs[k])) / 16384
        y = clip(y)
        y = clip(y + y * (1 - y) * v.get("t_mid", 0) * .024)
        y = clip(y + (y - .45) * y * (1 - y) * v.get("t_contrast", 0) / 25)
        y = clip(y + y * (1 - y) ** 3 * v.get("t_shadows", 0) * .06)
        y = clip(y + y ** 3 * (1 - y) * v.get("t_highlights", 0) * .06)
        lo, hi = v.get("t_black", 0) * 164 / 16384, 1 - v.get("t_white", 0) * 164 / 16384
        t = round((lo + (hi - lo) * y) * 512)
        out.append(min(255, max(0, t - acc)))
        acc += out[-1]
    return bytes(out)


def tones() -> None:
    """Tone tuner and colour mixer: curves and families put into the firmware's tables, against a computation redone here."""
    print("\n[tone and colours]")
    look = lambda c: struct.unpack("<I", c.peek(ST + 0xD0, 4))[0]
    tables = lambda c: c.peek(TABLES, TAB_LEN)
    first = (1, 2, 3, 4, 5, 0x23, 0x37)
    rows = [[a, *(range(a + 8, a + 19, 5) if a < 6 else range(a + 1, a + 4))] for a in first]
    ptr = lambda c, r: struct.unpack("<4I", c.peek(0x8446BD7C + r * 0x18 + 4, 16))

    def curves(c: Cam) -> list[bytes]:                # one curve per style, the same on its four rows
        got = []
        for style in rows:
            at = {p for r in style for p in ptr(c, r)}
            assert len(at) == 1, "rows of a style"
            got.append(c.peek(at.pop(), 42))
        return got

    def close(a: bytes, b: bytes) -> bool:            # cumulated curves within one step, same split
        ca, cb = ([sum(q[14:i]) for i in range(15, 43)] for q in (a, b))
        return a[:14] == b[:14] and max(abs(x - y) for x, y in zip(ca, cb)) <= 1
    BAND = [5, 6, 7, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 5]
    sg = lambda v: v - 256 if v > 127 else v

    def mixed(fam: bytes, sat: dict, hue: dict) -> bytes:
        f = bytearray(fam)
        for i in range(32):
            b = BAND[i // 2]
            for o in (0x40, 0x60):
                f[o + i] = min(255, f[o + i] * (100 + sat.get(b, 0)) // 100)
            for o in (0x80, 0xA0):
                f[o + i] = max(-128, min(127, sg(f[o + i]) + hue.get(b, 0))) & 255
        return bytes(f)
    fams = lambda t: [t[0xBEE + i * 0x13E:][:0x13E] for i in range(9)]

    def keys(c: Cam, *k: int) -> Cam:
        for x in k:
            c.press(x)
            c.settle()
        return c
    c = prep(ready())
    rom = tables(c)
    own = [c.peek(ptr(c, r)[0] | 0x80000000, 42) for r in first]
    keys(c, NOVA, DOWN, SET, *[DOWN] * 5, SET)
    check("page open: nothing written", tables(c) == rom and look(c) == 0)
    keys(c, *[RIGHT] * 4)                             # contrast +20
    v = {"t_contrast": 20}
    got = curves(c)
    check("contrast +20: each style keeps its own curve, adjusted", all(close(g, tuned(o, v)) and g != o for g, o in zip(got, own)))
    check("no LUT and no gains, original colours, recompute requested", look(c) == 4 and hw_lut(c, 0)[0] == b"" and tables(c)[0xBEE:] == rom[0xBEE:] and c.mu.mem_read(REQ, 1) == b"\1", hex(look(c)))
    for name, key, n, step in (("t_shadows", LEFT, 3, -5), ("t_highlights", LEFT, 10, -5), ("t_mid", RIGHT, 2, 5), ("t_black", RIGHT, 6, 1), ("t_white", RIGHT, 5, 1)):
        keys(c, DOWN, *[key] * n)
        v[name] = n * step
        check(f"{name} {v[name]:+} more", all(close(g, tuned(o, v)) for g, o in zip(curves(c), own)))
    keys(c, NOVA)
    end = c.now + 8000
    while c.now < end:
        c.turn()
    saved = c.files.get(CFG, b"")
    check("NOVA.CFG: the six settings", all(f"\n{k}={x}\n".encode() in saved for k, x in v.items()), saved[:60])
    last = curves(c)
    keys(c, NOVA)
    while c.s("screen") & 0xFF:
        keys(c, TRASH)
    keys(c, UP, SET, SET)                             # shelf: first film
    std = c.peek(SYM["rec_standard"], 42)
    film = look(c) >> 8
    table = hw_lut(c, 0)[0]
    check("film on top: NOVA's neutral curve, adjusted, and the film's LUT", film == 9 and table and all(close(g, tuned(std, v)) for g in curves(c)), hex(look(c)))
    keys(c, SET)
    check("film removed: the tone setting stays", curves(c) == last and look(c) == 4 and fams(tables(c)) == fams(rom))

    print("  -- mixer")
    d = prep(ready())
    keys(d, NOVA, DOWN, SET, *[DOWN] * 6, SET, *[RIGHT] * 6, DOWN, *[LEFT] * 4, DOWN, DOWN, *[LEFT] * 20, DOWN, DOWN, *[RIGHT] * 20)
    sat = {0: 30, 1: -20, 3: -100, 5: 100}
    was = fams(rom)
    want = [mixed(f, sat, {}) for f in was[:5]] + was[5:]
    check("saturation: reds +30, oranges -20, greens -100, blues +100; families 0 to 4 only", fams(tables(d)) == want and tables(d)[:0xBEE] == rom[:0xBEE] and look(d) == 4, hex(look(d)))
    keys(d, DOWN, DOWN, DOWN, SET, *[RIGHT] * 5, DOWN, *[LEFT] * 24)
    hue = {0: 5, 1: -24}
    want = [mixed(f, sat, hue) for f in was[:5]] + was[5:]
    check("hue: reds +5, oranges -24 as well", fams(tables(d)) == want)
    keys(d, NOVA)
    end = d.now + 8000
    while d.now < end:
        d.turn()
    conf = d.files.get(CFG, b"")
    e = Cam()
    e.files[CFG] = conf.replace(b"t_mid=0", b"t_mid=10")
    e.chain()
    prep(e)
    e.poll(0, 0)
    e.spawn()
    end = e.now + 6000
    while e.now < end:
        e.turn()
    check("at start-up: tone and mixer restored", fams(tables(e)) == want and all(close(g, tuned(o, {"t_mid": 10})) for g, o in zip(curves(e), own)))
    e.poke(ST + 0x1C, struct.pack("<I", 9))
    e.turn()
    e.turn()
    check("kill switch: original tables", tables(e) == rom)
    f = prep(ready())
    f.poke(TABLES + 100, bytes([rom[100] ^ 1]))
    keep = tables(f)
    keys(f, NOVA, DOWN, SET, *[DOWN] * 5, SET, RIGHT)
    check("unknown tables: refused, nothing written", tables(f) == keep and look(f) >> 31 == 1)
    allow = lambda g: TABLES <= int(g[2], 16) | 0x80000000 < TABLES + TAB_LEN or int(g[2], 16) in (REQ, gp.LCD_REC) or IMG <= int(g[2], 16) < IMG + 0x1000
    bad = [g for x in (c, d, e, f) for g in x.foreign if not allow(g)]
    check("no other access to the firmware", not bad, bad[:4] or "")


def peek() -> None:
    """Peek: live view visible everywhere but the bar, settings applied at each step, back to the opaque menu."""
    print("\n[peek]")
    look = lambda c: struct.unpack("<I", c.peek(ST + 0xD0, 4))[0]
    words = lambda b: memoryview(b).cast("I")

    def keys(*k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def seen(b: bytes) -> bool:                       # 864x480: free picture above the bar, opaque bar
        w = words(visible(b))
        bar = [w[y * W + x] & 255 for y in range(400, 460) for x in range(40, W - 40)]
        return not any(w[:380 * W]) and set(bar) == {255} and set(x & 255 for x in w) == {0, 255}
    opaque = lambda b: all(x & 255 == 255 for x in words(visible(b)))
    c = prep(ready())
    for b in BUFS:
        c.mu.mem_write(b, tp.ui(5))
    keys(NOVA, DOWN, SET, *[DOWN] * 5, SET)
    page = visible(c.osd())
    check("menu: opaque", opaque(c.osd()))
    keys(0x800)
    check("DISP: live view visible, bar only, two buffers, outside intact", seen(c.osd(0)) and c.osd(0) == c.osd(1) and outside(c.osd()) == outside(tp.ui(5)))
    first = visible(c.osd())
    keys(RIGHT, RIGHT)
    two = look(c), c.peek(TABLES, TAB_LEN)
    check("right: the contrast is applied at once, bar up to date", two[0] == 4 and seen(c.osd()) and visible(c.osd()) != first)
    keys(LEFT)
    check("left: applied again", c.peek(TABLES, TAB_LEN) != two[1])
    for b in BUFS:
        c.mu.mem_write(b, tp.ui(7))
    bar = visible(c.osd(0))
    c.present()
    s = next(e for e in c.log if e[0] == "swap")
    check("the camera redraws: its icons stay erased before the swap", all(seen(b) for b in s[2]) and visible(s[2][0]) != bar)
    keys(LEFT, 0x800)
    check("DISP again: opaque menu, same page", visible(c.osd(0)) == page == visible(c.osd(1)))
    keys(TRASH, TRASH, UP, SET)
    shelf = c.s("screen")
    keys(0x800, RIGHT)
    a = look(c)
    keys(RIGHT)
    b = look(c)
    check("shelf: each step loads the film", a & 3 and b & 3 and a >> 8 != b >> 8 and seen(c.osd()), (hex(a), hex(b)))
    keys(TRASH)
    check("trash: back to the shelf, film kept", c.s("screen") & 0xFFF == shelf & 0xFFF and opaque(c.osd()) and look(c) == b, hex(c.s("screen")))
    for o, v in ((0x2E0, 0x050002D0), (0x244, 0x03E6029A), (0x248, 0xAC), (0x24C, 13)):
        c.mu.mem_write(SHADOW + o, struct.pack("<I", v))
    keys(0x800)
    w = words(c.osd())
    check("viewfinder: live view visible everywhere, edges included, opaque bar", not any(w[:560 * 1280]) and not any(w[y * 1280 + x] for y in range(720) for x in (*range(100), *range(1180, 1280)))
          and w[640 * 1280 + 640] & 255 == 255 and c.osd(0) == c.osd(1))
    keys(0x800)
    check("viewfinder: opaque menu, black edges", all(x & 255 == 255 for x in words(c.osd())[:720 * 1280]))
    c.mu.mem_write(SHADOW + 0x2E0, struct.pack("<I", 0x036001E0))
    c.settle()
    keys(0x800)
    c.poll(0, 0, 1, 1, 1, 0, 0)                       # half-press
    c.settle()
    check("half-press during the peek: closed, screen given back", c.s("shown") == 0 and not any(visible(c.osd(0))) and not any(visible(c.osd(1))))
    keys(NOVA)
    check("opened again: opaque menu", opaque(c.osd()))
    allow = lambda g: TABLES <= int(g[2], 16) | 0x80000000 < TABLES + TAB_LEN or int(g[2], 16) in (REQ, gp.LCD_REC) or IMG <= int(g[2], 16) < IMG + 0x1000
    bad = [g for g in c.foreign if not allow(g)]
    check("no other access to the firmware", not bad, bad[:4] or "")


def hud() -> None:
    """Chip, start-up message and red frame, on the real capture of live view (osd0.bin)."""
    print("\n[on-screen indicators]")
    cam = (WS / "osd0.bin").read_bytes()[:H * STRIDE].ljust(tp.SIZE, b"\0")
    base, real = memoryview(cam).cast("I"), tp.ui
    box = [(y, x) for y in range(48, 76) for x in range(326, 537)]      # 272..448 of 720, below the icons

    def state(c: Cam) -> tuple[int, int, int]:        # (chip words, red words, damaged icons); 2 equal buffers
        w = memoryview(c.osd()).cast("I")
        assert c.osd(0) == c.osd(1)
        return (sum(1 for y, x in box if w[y * 1280 + x]), sum(1 for x in w if x == 0xEB2828FD), sum(1 for a, b in zip(w, base) if b and a != b))

    def wait(c: Cam, ms: int) -> None:
        end = c.now + ms
        while c.now < end:
            c.turn()

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def start(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        for b in BUFS:
            c.mu.mem_write(b, cam)
        c.poll(0, 0)
        c.spawn()
        return c
    tp.ui = lambda _n: cam
    try:
        c = start()
        best = 0
        for _ in range(60):
            c.turn()
            best = max(best, state(c)[0])
            if best:
                break
        check("start-up: NOVA ready below the icons, icons intact", best > 3000 and state(c)[2] == 0, state(c))
        c.present()
        sw = next(e for e in c.log if e[0] == "swap")
        check("the camera redraws: chip back before the swap", sw[2][0] == c.osd(0) and state(c)[0] == best)
        wait(c, 3600)
        check("then it disappears on its own", c.osd(0) == cam == c.osd(1), state(c))
        keys(c, NOVA, SET, SET, NOVA)
        c.present()                                   # the camera redraws its icons after the menu
        wait(c, 200)
        film = state(c)
        check("film loaded, menu closed: chip", film[0] > 2500 and film[1:] == (0, 0), film)
        c.mu.mem_write(0x05E63E4C, b"\x98")
        wait(c, 100)
        check("camera menu or playback: chip removed", c.osd(0) == cam == c.osd(1))
        c.mu.mem_write(0x05E63E4C, b"\x99")
        wait(c, 100)
        check("back to live view: it is back", state(c) == film)
        c.mu.mem_write(REC, b"\1")
        wait(c, 100)
        check("recording, red frame off: nothing red", state(c) == film)
        c.mu.mem_write(REC, b"\0")
        wait(c, 100)
        keys(c, NOVA)
        menu = visible(c.osd())
        check("menu opened again: picture of the menu, no trace of the chip", all(x & 255 == 255 for x in memoryview(menu).cast("I")))
        keys(c, NOVA)
        wait(c, 3000)
        conf = c.files[CFG]
        d = start(conf.replace(b"rec_frame2=0", b"rec_frame2=1").replace(b"splash=3", b"splash=0").replace(b"hud=1", b"hud=0"))
        wait(d, 5000)
        check("chip and start-up off: nothing, even with a film", d.osd(0) == cam == d.osd(1))
        d.mu.mem_write(REC, b"\1")
        wait(d, 100)
        red = state(d)
        check("recording: complete red outline, icons intact", red[0] == 0 and red[2] == 0 and red[1] > 2 * 4 * 864 + 2 * 5 * 472 - 100, red)
        d.present()
        check("put back at each frame", state(d) == red)
        d.mu.mem_write(REC, b"\0")
        wait(d, 100)
        check("end of the recording: removed", d.osd(0) == cam == d.osd(1))
        d.mu.mem_write(REC, b"\1")
        wait(d, 100)
        d.poke(ST + 0x1C, struct.pack("<I", 9))
        wait(d, 600)
        check("kill switch: nothing left", d.osd(0) == cam == d.osd(1))
        allow = lambda g: TABLES <= int(g[2], 16) | 0x80000000 < TABLES + TAB_LEN or int(g[2], 16) in (REQ, gp.LCD_REC) or IMG <= int(g[2], 16) < IMG + 0x1000
        bad = [g for x in (c, d) for g in x.foreign if not allow(g)]
        check("no other access to the firmware", not bad, bad[:4] or "")
    finally:
        tp.ui = real


def livelut() -> None:
    """Live LUT: files of the card, V-Log base, opacity, film underneath; LUT judged at the output of the firmware's real code."""
    print("\n[live lut]")
    teal = lambda r, g, b: (r * .9 + .05, g * .95, b * .8 + .15)
    soft = lambda r, g, b: (r * .8 + .02, g * .8 + .02, b * .8 + .02)
    gx3 = record("Tint test Cr+")
    card = {b"a:\\LUT03.GX3": b"GX3L\1\0MYTINT\0\0\0\0" + gx3, b"a:\\LUT04.GX3": b"autre chose", b"a:\\LUTS\\BAD.CUB": cube_file(3, "x", teal)[:-40],
            b"a:\\LUTS\\SOFT.CUB": cube_file(9, "Soft V-Log to 709", soft), b"a:\\LUTS\\TEAL.CUB": cube_file(17, "Teal", teal)}
    look = lambda c: struct.unpack("<I", c.peek(ST + 0xD0, 4))[0]
    tables = lambda c: c.peek(TABLES, TAB_LEN)
    curve = lambda c: c.peek(struct.unpack("<I", c.peek(0x8446BD7C + 0x18 + 4, 4))[0], 42)
    near = lambda h, t: len(h) == 2916 and max(abs(a - b) for a, b in zip(unpacked(h), t)) <= 1
    out = lambda c: hw_lut(c, 0)[0]

    def wait(c: Cam, ms: int) -> Cam:
        end = c.now + ms
        while c.now < end:
            c.turn()
        return c

    def start(files: dict, ms: int = 9000) -> Cam:
        c = Cam()
        c.files.update(files)
        c.chain()
        prep(c)
        c.poll(0, 0)
        c.spawn()
        return wait(c, ms)

    def keys(c: Cam, *k: int) -> Cam:
        for x in k:
            c.press(x)
            c.settle()
        return c

    def names(c: Cam) -> list[str]:
        n = struct.unpack("<I", c.peek(SYM["n_luts"], 4))[0]
        return [c.peek(SYM["lut_name"] + i * 20, 20).split(b"\0")[0].decode() for i in range(328, n)]
    rnd = bytes(range(64)) * 34 + bytes(11)
    assert unpacked(packed(rnd)) == rnd
    c = start(card)
    check("card: .GX3 and .CUB listed in order, foreign file and folder ignored", names(c) == ["MYTINT", "BAD", "SOFT", "TEAL"], names(c))
    check("a single search, the first form is enough", c.finds == [b"\\LUTS\\*.CUB"], c.finds)
    ok = list(c.peek(SYM["cube_cache_ok"], 3))
    check("background conversion: damaged file refused, the other two ready", ok == [255, 1, 1], ok)
    rom = tables(c)
    check("nothing selected: nothing sent", out(c) == b"" and look(c) == 0)
    opens = c.calls.count("open")
    keys(c, NOVA, RIGHT, SET)
    check("screen open: no new folder listing and no conversion", c.finds == [b"\\LUTS\\*.CUB"] and c.calls.count("open") - opens <= 1)
    keys(c, DOWN, DOWN, DOWN, SET)
    check(".GX3: exact table in the hardware, style tables intact", out(c) == packed(gx3) == hw_lut(c, 1)[0] and tables(c) == rom and look(c) == 1)
    keys(c, DOWN, SET)
    check("damaged .cube: refused, the camera goes back to its colours, menu alive", out(c) == b"" and look(c) == 0 and c.s("state") == 3)
    keys(c, DOWN, DOWN, SET)
    full = out(c)
    check(".cube Rec.709: NOVA's reference table within 1", near(full, cube_table(teal)) and tables(c) == rom)
    keys(c, UP, SET)
    std = c.peek(SYM["vlog_rec"], 42)
    check(".cube V-Log (from its title): V-Log curve applied, LUT taken at the lifted points", near(out(c), cube_table(soft, True)) and curve(c) == std and look(c) == 5, hex(look(c)))
    keys(c, DOWN, SET)
    check("back to a Rec.709 LUT: original curve", out(c) == full and tables(c) == rom)
    keys(c, UP, UP, UP, UP, SET)                       # Input base row
    check("base changed by hand: V-Log, and back", near(out(c), cube_table(teal, True)) and curve(c) == std)
    keys(c, SET)
    check("base restored: previous picture", out(c) == full and tables(c) == rom)
    keys(c, UP, LEFT, LEFT, LEFT, LEFT, LEFT)          # opacity 50 %
    half = unpacked(out(c))
    ident = [min(63, 8 * k) for y in range(9) for b in range(9) for r in range(9) for k in (y, b, r)]
    check("opacity 50 %: half way to the picture without LUT", max(abs(h - (a + b) / 2) for h, a, b in zip(half, unpacked(full), ident)) <= 1)
    keys(c, RIGHT, RIGHT, RIGHT, RIGHT, RIGHT)
    check("opacity 100 %: full table", out(c) == full)
    keys(c, TRASH, LEFT, SET, SET)
    both = out(c)
    check("film on top: both composed, status film + LUT", both not in (b"", full) and look(c) & 0xFF05 == 9 << 8 | 5, hex(look(c)))
    keys(c, TRASH, RIGHT, SET, SET)
    film = out(c)
    check("LUT off: the film stays alone", film not in (b"", both, full) and look(c) & 0xFF05 == 9 << 8 | 5)
    keys(c, *[DOWN] * 1, SET)                          # first LUT of the project: Identity (test)
    check("identity LUT on the film: the film's picture within 1", near(out(c), unpacked(film)))
    keys(c, UP, UP, SET)
    check("V-Log LUT: the film steps aside", near(out(c), cube_table(soft, True)) and look(c) == 5, hex(look(c)))
    keys(c, SET)
    check("V-Log LUT off: the film comes back", out(c) == film and look(c) >> 8 == 9)
    keys(c, DOWN, SET, NOVA)
    wait(c, 8000)
    saved = c.files.get(CFG, b"")
    check("NOVA.CFG: LUT stored by name, chosen bases, film", all(x in saved for x in (b"\nlutname=TEAL\n", b"\nlutbase.TEAL.CUB=0\n", b"\nlook=9\n")) and saved.endswith(b"\nend\n"), saved[-120:])
    check("menu closed: film and LUT stay", out(c) == both)

    d = start({CFG: saved, b"a:\\LUTS\\AAA.CUB": card[b"a:\\LUTS\\SOFT.CUB"], b"a:\\LUTS\\TEAL.CUB": card[b"a:\\LUTS\\TEAL.CUB"]})
    check("restart with other files: same LUT found by name", names(d) == ["AAA", "TEAL"] and out(d) == both)
    d.files.pop(b"a:\\LUTS\\TEAL.CUB")
    d.mu.mem_write(CARD, b"\0")
    wait(d, 500)
    d.mu.mem_write(CARD, b"\2")
    wait(d, 8000)
    check("card changed, LUT missing: list made again, LUT off, film kept", names(d) == ["AAA"] and out(d) == film)
    e = start({CFG: saved.replace(b"lutname=TEAL", b"lutname=SOFT").replace(b"look=9", b"look=0"), b"a:\\LUTS\\SOFT.CUB": card[b"a:\\LUTS\\SOFT.CUB"]})
    check("restart on a LUT known as V-Log by its title: base applied after the conversion", near(out(e), cube_table(soft, True)) and look(e) == 5, hex(look(e)))
    e.poke(ST + 0x1C, struct.pack("<I", 9))
    wait(e, 500)
    check("kill switch: everything back to the original", out(e) == b"" and tables(e) == rom)

    f = start({}, 4500)
    f.files[b"a:\\LUTS\\BIG.CUB"] = cube_file(17, "Big", teal)
    f.mu.mem_write(CARD, b"\0")
    wait(f, 300)
    f.mu.mem_write(CARD, b"\2")
    for _ in range(4000):
        if f.ours and f.name.endswith(b"BIG.CUB"):
            break
        f.turn(200_000)
    f.mu.mem_write(REC, b"\1")
    reads = f.calls.count("read")
    wait(f, 3000)
    check("recording started during a conversion: reading dropped", f.calls.count("read") - reads <= 2 and not f.ours and f.peek(SYM["cube_cache_ok"], 1) == b"\0", f.calls.count("read") - reads)
    f.mu.mem_write(REC, b"\0")
    wait(f, 6000)
    check("recording over: conversion resumed and successful", f.peek(SYM["cube_cache_ok"], 1) == b"\1")
    allow = lambda g: TABLES <= int(g[2], 16) | 0x80000000 < TABLES + TAB_LEN or int(g[2], 16) in (REQ, gp.LCD_REC) or IMG <= int(g[2], 16) < IMG + 0x1000
    bad = [g for x in (c, d, e, f) for g in x.foreign if not allow(g)]
    check("no other access to the firmware", not bad, bad[:4] or "")
    n = min(x.s("stack_free") for x in (c,))
    check("stack: more than a quarter never touched, file search included", n > STACK_LEN // 4, n)
    check("reads through the safe alias only", not any(x.uncleaned or x.lost_reads for x in (c, d, e, f)))


def sscan() -> None:
    """Video > Synchro Scan: shutter lines computed by the real code of 0x04042E46 (live view and video)."""
    print("\n[synchro scan]")
    SITE, MODE, SETTV, TIMING = TV_SITE, 0x062CDC80, 0x05EFEBDE, 0x05F1B100
    WORD = 0xFEFEF7FF
    tim = bytearray(DUMP[0xF1B100:0xF1B140])
    struct.pack_into("<H", tim, 4, 2396)                 # frames twice as long (30 per second): 1/50 fits
    vd, mg = struct.unpack_from("<H", tim, 4)[0], struct.unpack_from("<H", tim, 0xC)[0]
    step = struct.unpack_from("<H", tim, 0x12)[0]
    words = lambda c: {struct.unpack("<I", c.mu.mem_read(a, 4))[0] for a in (SITE, SITE & gp.LOW)}

    def lines(c: Cam, tv: int) -> int:
        mu, keep = c.mu, c.mu.context_save()
        mu.mem_write(IMG, struct.pack("<h", tv))
        for i in range(8):
            mu.reg_write(R4 + i, 0x44440000 + i)
        mu.reg_write(R4 + 2, TIMING)
        mu.reg_write(ac.UC_ARM_REG_R10, IMG)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.emu_start(0x04042E47, 0x04042E50, count=5000)
        got = mu.reg_read(R0)
        assert mu.reg_read(ac.UC_ARM_REG_PC) == 0x04042E50 and mu.reg_read(ac.UC_ARM_REG_SP) == STACK
        assert [mu.reg_read(R4 + i) for i in (0, 1, 2, 3, 4, 5, 7)] == [0x44440000, 0x44440001, TIMING, *(0x44440000 + i for i in (3, 4, 5, 7))]
        mu.context_restore(keep)
        return got

    def put(c: Cam, mode: int = 0x12, film: int = 1, tv: int = 0x600) -> None:
        c.mu.mem_write(MODE, bytes([mode]))
        c.mu.mem_write(REC, bytes([film]))
        c.mu.mem_write(SETTV, struct.pack("<h", tv))

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        done = {a for lo, hi, _p in c.mu.mem_regions() for a in range(lo, hi, 0x1000)}
        for a in {x & ~0xFFF for x in (MODE, SETTV, TIMING)} - done:
            c.mu.mem_map(a, 0x1000)
        c.mu.mem_write(TIMING, bytes(tim))
        put(c, film=0)
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()
    c = fresh()
    tvs = (0x500, 0x5ED, 0x600, 0x700, 0x9FF, 0xA00)
    stock = [lines(c, t) for t in tvs]
    check("at start: original call", words(c) == {WORD} and len(set(stock)) >= 5, (stock, vd, mg, step))
    put(c, mode=0x0B, film=0)
    keys(c, NOVA, RIGHT, RIGHT, SET, DOWN, SET)
    check("in mode P: refused, nothing written", words(c) == {WORD})
    put(c, film=0)
    keys(c, SET)
    check("in M: hook installed", len(words(c)) == 1 and words(c) != {WORD})
    check("not recording: original lines", [lines(c, t) for t in tvs] == stock)
    put(c)
    # lines proportional to the duration, judged against the camera's Tv table (0x600 = 1/64)
    got = lines(c, 0x600)
    check("recording in M: 1/50.00", abs(got / stock[2] - 64 / 50) < 0.01, (got, stock[2]))
    put(c, mode=0x11)
    check("recording in S: same", lines(c, 0x600) == got)
    check("exposure that does not follow the selected speed: original", [lines(c, t) for t in tvs if t != 0x600] == [x for t, x in zip(tvs, stock) if t != 0x600])
    for mode in (0x0B, 0x10):
        put(c, mode=mode)
        check(f"recording in mode {mode:#x}: original", lines(c, 0x600) == stock[2])
    put(c, tv=0xA00)
    check("speed out of range: original", lines(c, 0xA00) == stock[5])
    put(c)
    keys(c, DOWN, RIGHT, RIGHT, RIGHT)
    fine = lines(c, 0x600)
    check("three steps: 50.30 Hz, lines 50.00/50.30", fine < got and abs(fine / got - 50.0 / 50.3) < 0.003, (fine, got))
    put(c, film=0)
    keys(c, NOVA)
    for _ in range(260):
        c.turn()
    conf = c.files.get(CFG, b"")
    check("saved", b"sscan=1\n" in conf and b"sscan_hz=5030\n" in conf)
    put(c)
    check("menu closed: stays active", lines(c, 0x600) == fine)
    e = fresh(conf)
    put(e)
    check("read back at start-up", lines(e, 0x600) == fine)
    for hz in (2400, 100000):
        f = fresh(conf.replace(b"sscan_hz=5030", b"sscan_hz=%d" % hz))
        put(f)
        n = lines(f, 0x600)
        ok = n == min(round(got * 5000 / hz), vd - mg) or abs(n - got * 5000 / hz) < 3
        check(f"{hz / 100:.0f} Hz: limited", ok and step <= n <= vd - mg, (n, step, vd - mg))
    keys(c, NOVA, DOWN, SET)                              # the page opens again on its first row
    check("off: original call", words(c) == {WORD} and [lines(c, t) for t in tvs] == stock)
    e.poke(ST + 0x1C, struct.pack("<I", 9))
    e.settle()
    e.turn()
    check("kill switch: original call", words(e) == {WORD} and lines(e, 0x600) == stock[2])
    for at in (SITE, SITE - 4, SITE + 4, 0x84042C4C, 0x84042BD0):
        f = fresh()
        f.poke(at, bytes([f.peek(at, 1)[0] ^ 1]))
        old = words(f)
        keys(f, NOVA, RIGHT, RIGHT, SET, DOWN, SET)
        check(f"unexpected byte at {at:#x}: refused, nothing written", words(f) == old)


def expo() -> None:
    """Exposure: compensation (0x03FAC140), choice of the ISO limits (0x040908A4) and use of the table (0x03FAAC58) by the real code."""
    print("\n[exposure]")
    SITE, TAB = 0x83FAC140, 0x84311BF0
    S0, CF, STOP = IMG + 0x100, IMG + 0x800, IMG + 0xF00                       # exposure structure and camera settings
    half = lambda *v: struct.pack(f"<{len(v)}h", *v)
    STOCK = half(0x600, 0x100, 0x400, 0x200, 0x400, 0x500)
    word = lambda c: {struct.unpack("<I", c.mu.mem_read(a, 4))[0] for a in (SITE, SITE & gp.LOW)}
    table = lambda c: bytes(c.mu.mem_read(TAB & gp.LOW, 12)) if c.mu.mem_read(TAB, 12) == c.mu.mem_read(TAB & gp.LOW, 12) else b""

    def run(c: Cam, at: int, end: int, regs: dict) -> int:
        mu, keep = c.mu, c.mu.context_save()
        for i in range(8):
            mu.reg_write(R4 + i, 0x44440000 + i)
        for r, v in regs.items():
            mu.reg_write(r, v)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.reg_write(ac.UC_ARM_REG_LR, STOP | 1)
        mu.emu_start(at | 1, end, count=5000)
        got = mu.reg_read(R0)
        assert mu.reg_read(ac.UC_ARM_REG_PC) == end and mu.reg_read(ac.UC_ARM_REG_SP) == STACK
        assert all(mu.reg_read(R4 + i) == regs.get(R4 + i, 0x44440000 + i) for i in range(8))
        mu.context_restore(keep)
        return got

    def bv(c: Cam, mode: int, ec: int = 0) -> int:          # Bv after the compensation, starting at 0x500
        s = bytearray(0xA0)
        s[0] = mode
        c.mu.mem_write(S0, bytes(s))
        c.mu.mem_write(CF, half(0x500))
        run(c, 0x03FAC140, STOP, {R0: S0, R0 + 1: CF, R0 + 2: ec, R0 + 3: CF})
        return struct.unpack("<h", c.mu.mem_read(CF, 2))[0]

    def limits(c: Cam, lo: int = 0, hi: int = 0x800, flash: int = 0) -> tuple:
        mu = c.mu
        mu.mem_write(S0, bytes(0xA0))
        mu.mem_write(CF, bytes(0x100))
        mu.mem_write(S0 + 0x6C, half(0x100))                 # floor measured with auto ISO
        mu.mem_write(S0 + 0x94, struct.pack("<I", 0x04311C0C if flash else 0x04311BFC))
        mu.mem_write(CF + 0xE0, struct.pack("<I", 1))
        mu.mem_write(CF + 0xF6, half(lo, hi))
        run(c, 0x040908A4, 0x04090944, {R4: S0, R4 + 1: CF})
        return struct.unpack("<2h", mu.mem_read(S0 + 0x6E, 4))

    def solve(c: Cam, tv: int) -> tuple:                     # speed and ISO chosen for a given light at ISO 0x100
        lo, hi = limits(c)
        c.mu.mem_write(S0 + 0x6E, half(lo, hi))
        c.mu.mem_write(S0 + 0x7A, half(-0x8000))
        tv += lo - 0x100
        c.mu.mem_write(CF, half(tv))
        sv = run(c, 0x03FAAC58, STOP, {R0: S0, R0 + 1: 0x04311BFC, R0 + 2: CF})
        return struct.unpack("<h", c.mu.mem_read(CF, 2))[0], sv

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c
    PAGE = (NOVA, RIGHT, RIGHT, RIGHT, SET)                  # ISO Auto min. row
    val = lambda c, k: struct.unpack("<i", c.peek(SYM["cfg"] + CFGOFF[k], 4))[0]
    light = (0x900, 0x700, 0x600, 0x500, 0x300, 0x180, 0x80, 0, -0x180, -0x300)
    c = fresh()
    was = [solve(c, t) for t in light]
    check("at start: original code and table", word(c) == {0x460CB510} and table(c) == STOCK and limits(c) == (0x100, 0x500), (word(c), table(c).hex(), limits(c)))
    check("camera: 1/60, then ISO, then a slower speed", was[0] == (0x900, 0x100) and was[3] == (0x600, 0x200) and was[-1][1] == 0x500, was)
    keys(c, *PAGE, RIGHT)
    check("200: nothing changes", val(c, "g9_isolo") == 1 and table(c) == STOCK)
    got = []
    for i in range(2, 14):
        keys(c, RIGHT)
        lo = (256 * (i + 2) + 1) // 3
        r = [solve(c, t) for t in light]
        got.append(val(c, "g9_isolo") == i and table(c) == half(0x600, lo, max(lo, 0x400), 0x200, max(lo, 0x400), 0x500) and limits(c) == (lo, 0x500)
                   and all(lo <= sv <= 0x500 for _tv, sv in r)
                   and all(a - b == x - y for (a, b), (x, y) in zip(r, was)))      # same exposure, at least the requested ISO
    check("250 to 3200: never below the minimum, exposure unchanged", len(got) == 12 and all(got), got)
    check("lower upper limit of the camera: it wins", limits(c, hi=0x300) == (0x300, 0x300), limits(c, hi=0x300))
    check("flash: original table", limits(c, flash=1) == (0x100, 0x100), limits(c, flash=1))
    c.mu.mem_write(REC, b"\1")
    c.settle()
    for _ in range(3):
        c.turn()
    check("during a recording: original table", table(c) == STOCK)
    c.mu.mem_write(REC, b"\0")
    for _ in range(3):
        c.turn()
    check("recording over: minimum back", limits(c) == (0x500, 0x500))
    check("code still original", word(c) == {0x460CB510})

    keys(c, DOWN, SET, RIGHT, RIGHT, DOWN, LEFT, DOWN, *[RIGHT] * 7)
    check("three offsets set, limited to 6", [val(c, "g9_eo_" + k) for k in ("multi", "centre", "spot")] == [2, -1, 6])
    check("hook installed", word(c) == {bw(SITE, "ec_wrap")})
    check("multi +2/6, centre -1/6, spot +1 EV", [0x500 - bv(c, m) for m in (2, 1, 0)] == [85, -42, 256], [0x500 - bv(c, m) for m in (2, 1, 0)])
    check("the camera's compensation added", 0x500 - bv(c, 2, 0x155) == 85 + 0x155)
    check("faces not read yet: offset of the last mode", [bv(c, m) for m in (2, 5, 0, 5)] == [0x500 - 85] * 2 + [0x400] * 2)
    check("other metering code: nothing", bv(c, 3) == 0x500)
    keys(c, NOVA)
    for _ in range(260):
        c.turn()
    conf = c.files.get(CFG, b"")
    check("saved", all(x in conf for x in (b"g9_isolo=13\n", b"g9_eo_multi=2\n", b"g9_eo_centre=-1\n", b"g9_eo_spot=6\n")))
    e = fresh(conf)
    check("start without Apply at start-up: nothing applied", word(e) == {0x460CB510} and table(e) == STOCK)
    f = fresh(conf.replace(b"g9_boot=0", b"g9_boot=1"))
    check("start with it: applied", bv(f, 0) == 0x400 and limits(f) == (0x500, 0x500))
    f.poke(ST + 0x1C, struct.pack("<I", 9))
    f.settle()
    f.turn()
    f.turn()
    check("kill switch: everything original", word(f) == {0x460CB510} and table(f) == STOCK and [solve(f, t) for t in light] == was)
    f = fresh(conf.replace(b"g9_isolo=13", b"g9_isolo=14").replace(b"g9_eo_spot=6", b"g9_eo_spot=7"))
    keys(f, NOVA)
    check("values out of range: defaults", (val(f, "g9_isolo"), val(f, "g9_eo_spot")) == (0, 0))
    keys(c, NOVA, *[LEFT] * 7)
    for k in ("spot", "centre", "multi"):
        c.poke(SYM["cfg"] + CFGOFF["g9_eo_" + k], bytes(4))
    keys(c, RIGHT, LEFT)
    for at in (SITE, SITE + 4, SITE + 12):
        f = fresh()
        f.poke(at, bytes([f.peek(at, 1)[0] ^ 1]))
        old = word(f)
        keys(f, *PAGE, DOWN, SET, RIGHT)
        check(f"unexpected byte at {at:#x}: refused, nothing written", word(f) == old)
    for at in (TAB, TAB + 8, TAB + 0xC, TAB + 0x10):
        f = fresh()
        f.poke(at, bytes([f.peek(at, 1)[0] ^ 1]))
        old = f.peek(TAB, 20)
        keys(f, *PAGE, RIGHT, RIGHT)
        check(f"unexpected byte at {at:#x}: refused, nothing written", f.peek(TAB, 20) == old)


def sound() -> None:
    """Auto level control off: flag read by the real code (0x04007342), bit 0x40 of register 0x810 (0x04007E32). Shutter count."""
    print("\n[sound, shutter count]")
    FLAG, SHOTS, STOP = 0x05E62E14, 0x03E6F004, IMG + 0xF00
    flag = lambda c: struct.unpack("<I", c.mu.mem_read(FLAG, 4))[0]

    def codec(c: Cam) -> tuple:                              # (register, value) the camera would write to the codec
        mu, keep = c.mu, c.mu.context_save()
        mu.reg_write(ac.UC_ARM_REG_LR, STOP | 1)
        mu.emu_start(0x04007343, STOP, count=50)
        agc = mu.reg_read(R0)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.mem_write(STACK, struct.pack("<I", agc))
        for i, v in enumerate((0x1F, 2, 3, 4)):
            mu.reg_write(R0 + i, v)
        mu.emu_start(0x04007E33, 0x04007E56, count=50)
        got = mu.reg_read(R0), mu.reg_read(R0 + 1)
        mu.context_restore(keep)
        return got

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        done = {a for lo, hi, _p in c.mu.mem_regions() for a in range(lo, hi, 0x1000)}
        for p in {FLAG & ~0xFFF, SHOTS & ~0xFFF} - done:
            c.mu.mem_map(p, 0x1000)
        c.mu.mem_write(FLAG & ~0xFFF, DUMP[FLAG - 0x05000000 & ~0xFFF:][:0x1000])
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()
    ROW = (NOVA, RIGHT, RIGHT, SET, DOWN, DOWN, DOWN)
    val = lambda c: struct.unpack("<I", c.peek(SYM["cfg"] + CFGOFF["alc_off"], 4))[0]
    c = fresh()
    check("at start: the camera's automatic level", flag(c) == 1 and codec(c) == (0x810, 0x5F), (flag(c), codec(c)))
    keys(c, *ROW, SET)
    check("off: the codec receives 0x40 cleared", val(c) == 1 and flag(c) == 0 and codec(c) == (0x810, 0x1F), (val(c), flag(c), codec(c)))
    keys(c, NOVA)
    for _ in range(260):
        c.turn()
    conf = c.files.get(CFG, b"")
    check("saved", b"alc_off=1\n" in conf)
    e = fresh(conf)
    check("read back at start-up, like NOVA", flag(e) == 0)
    e.poke(ST + 0x1C, struct.pack("<I", 9))
    e.settle()
    e.turn()
    check("kill switch: automatic level back", flag(e) == 1)
    keys(c, NOVA, DOWN, DOWN, DOWN, SET)                  # the page opens again on its first row
    check("on again: automatic", val(c) == 0 and flag(c) == 1)
    for at, n in ((0x84007420, 1), (0x8400742C, 1), (0x84007344, 1), (0x840075A4, 1), (FLAG, 2)):
        f = fresh()
        f.mu.mem_write(at, bytes([f.mu.mem_read(at, 1)[0] ^ n]))
        old = flag(f)
        keys(f, *ROW, SET)
        check(f"unexpected byte at {at:#x}: refused, nothing written", flag(f) == old and val(f) == 0)
    check("counter: address of the camera's labels and of its increment", struct.unpack("<I", c.peek(0x84185AA0, 4))[0] == 0x03E6F000)
    for n in (0, 1350, 123456):
        c.mu.mem_write(SHOTS, struct.pack("<I", n))
        p = c.mu.context_save()
        c.mu.reg_write(ac.UC_ARM_REG_LR, STOP | 1)
        c.mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        c.mu.emu_start(SYM["inf_shots"] | 1, STOP, count=5000)
        t = bytes(c.mu.mem_read(c.mu.reg_read(R0), 12)).split(b"\0")[0]
        c.mu.context_restore(p)
        check(f"{n} releases shown", t == str(n).encode(), t)


def interrupt() -> None:
    """Recording started or card removed during the start-up reads: the saved settings are not lost."""
    print("\n[interrupted reads]")
    name = LUTS[8 + 199 * 2212:][:19].split(b"\0")[0]
    conf = b"# NOVA settings v2: x\nlut=200\nguides=3\nlutname=" + name + b"\nend\n"
    val = lambda c, k: struct.unpack("<I", c.peek(SYM["cfg"] + CFGOFF[k], 4))[0]
    u32 = lambda c, k: struct.unpack("<I", c.peek(SYM[k], 4))[0]

    def start(path: bytes, nth: int) -> Cam:                  # the recording starts at the n-th open or read after that of path
        class Cut(Cam):
            left = None

            def on_open(self, *a) -> None:
                got = bytes(self.mu.mem_read(self.regs(R0, 2)[1], 24)).split(b"\0")[0]
                super().on_open(*a)
                if self.left is None and got == path:
                    self.left = nth
                self.count()

            def on_read(self, *a) -> None:
                super().on_read(*a)
                self.count()

            def count(self) -> None:
                if self.left:
                    self.left -= 1
                    if not self.left:
                        self.mu.mem_write(REC, b"\1")
        c = Cut()
        c.files[CFG] = conf
        c.chain()
        c.poll(0, 0)
        c.spawn()
        c.turn()
        return c

    def wait(c: Cam, ms: int) -> None:
        end = c.now + ms
        while c.now < end:
            c.turn()
    for what, path, nth in (("NOVA.CFG opened, not read yet", CFG, 1), ("LUT list, at the start", LUT, 3), ("LUT list, in the middle", LUT, 150), *((f"following files, {k}", LUT, k) for k in (340, 343, 345))):
        c = start(path, nth)
        wait(c, 1500)
        was = c.mu.mem_read(REC, 1)[0]
        c.mu.mem_write(REC, b"\0")
        wait(c, 4000)
        got = val(c, "lut"), val(c, "guides"), u32(c, "n_luts")
        check(f"recording during the read ({what}): settings read again afterwards", was == 1 and got[:2] == (200, 3) and got[2] >= 328, (was, got))
        check("file intact", c.files[CFG] == conf and not c.history)
    c = start(b"none", 1)
    wait(c, 1500)
    check("settings read", val(c, "guides") == 3)
    c.mu.mem_write(CARD, b"\0")
    wait(c, 200)
    c.mu.reg_write(ac.UC_ARM_REG_LR, (IMG + 0xF00) | 1)
    keep = c.mu.context_save()
    c.mu.reg_write(ac.UC_ARM_REG_SP, STACK)
    c.mu.emu_start(SYM["feat_reset_all"] | 1, IMG + 0xF00)
    c.mu.context_restore(keep)
    check("reset without a card: defaults", val(c, "guides") == 0)
    c.mu.mem_write(CARD, b"\2")
    wait(c, 8000)
    check("card back: the old file does not return", b"guides=0" in c.files.get(CFG, b"guides=0"), c.files.get(CFG, b"")[:60])


def night() -> None:
    """Interface > Night mode: the firmware's real routine (0x04015CE0) puts our curves into the display registers."""
    print("\n[night mode]")
    state, tab, out, hwreg, sat = 0x05E63B44, 0x05E63B4C, 0x05E64360, 0x7C05646C, 0x7C056418
    stock = struct.unpack("<66I", DUMP[0xE63B4C:0xE63B4C + 264])
    rd = lambda c, a, n=1: struct.unpack(f"<{n}I", c.mu.mem_read(a, 4 * n))
    wr = lambda c, a, v: c.mu.mem_write(a, struct.pack("<I", v))

    def firm(c: Cam, fn: int, r0: int = 0) -> None:   # firmware routine, outside our task
        keep = c.mu.context_save()
        c.mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        c.mu.reg_write(ac.UC_ARM_REG_LR, tp.RET | 1)
        c.mu.reg_write(R0, r0)
        c.mu.emu_start(fn | 1, tp.RET, count=2000)
        assert c.mu.reg_read(ac.UC_ARM_REG_SP) == STACK
        c.mu.context_restore(keep)

    def frame(c: Cam) -> tuple:
        firm(c, 0x04015CE0)
        return rd(c, hwreg, 33)

    def switch(c: Cam, o: int) -> None:
        wr(c, out, o)
        firm(c, 0x04015CA4, o)

    def wait(c: Cam, ms: int) -> None:
        end = c.now + ms
        while c.now < end:
            c.turn()

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        if cfg:
            c.files[CFG] = cfg
        c.mu.mem_map(0x05E64000, 0x1000)
        c.mu.mem_write(0x05E64000, DUMP[0xE64000:0xE65000])
        c.mu.mem_map(0x7C056000, 0x1000)
        c.mu.mem_write(hwreg, struct.pack("<33I", *stock[::2]))
        wr(c, sat, 0x40)
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c
    page = (NOVA, RIGHT, DOWN, RIGHT, SET, *[DOWN] * 7, SET)
    chan = lambda i: (1, 0x44444444, 0x44444444, *[i | i << 16] * 8)
    red = lambda i: chan(i) + chan(0) * 2
    c = fresh()
    keys(c, *page)
    check("page open: nothing written", rd(c, tab, 66) == stock and rd(c, state) == (2,) and rd(c, sat) == (0x40,))
    keys(c, SET)
    t = rd(c, tab, 66)
    check("Monitor in red: monitor level 3, original viewfinder, update requested", t[::2] == red(10) and t[1::2] == stock[1::2] and rd(c, state) == (0,))
    check("next frame: red registers, chroma at 0", frame(c) == red(10) and rd(c, sat) == (0,) and rd(c, state) == (2,))
    wait(c, 500)
    check("then no more requests", rd(c, state) == (2,))
    keys(c, DOWN, RIGHT, RIGHT)
    check("level 5: full red", frame(c) == red(16), [hex(x) for x in rd(c, hwreg, 4)])
    switch(c, 1)
    wait(c, 400)
    check("eye at the viewfinder: original colours, chroma back", frame(c) == stock[1::2] and rd(c, sat) == (0x40,))
    switch(c, 0)
    wait(c, 400)
    check("back to the monitor: red", frame(c) == red(16) and rd(c, sat) == (0,))
    wr(c, sat, 0x48)                                  # the camera changes the saturation
    wait(c, 400)
    check("saturation changed by the camera: back to 0", rd(c, sat) == (0,))
    c.mu.mem_write(hwreg, struct.pack("<33I", *stock[::2]))
    wait(c, 400)
    check("display reset: update requested again", rd(c, state) == (0,) and frame(c) == red(16))
    keys(c, DOWN, SET)
    check("LVF in red: both outputs", rd(c, tab, 66)[1::2] == red(10) and rd(c, tab, 66)[::2] == red(16))
    frame(c)
    keys(c, DOWN, DOWN, SET)
    check("Brightness to red off: the camera's gain back", rd(c, sat) == (0x48,))
    keys(c, SET, NOVA)
    wait(c, 3000)
    conf = c.files[CFG]
    check("saved", all(k in conf for k in (b"g9_night_lcd=1", b"g9_night_lcdlv=5", b"g9_night_evf=1", b"g9_boot=0")))
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    wait(c, 600)
    check("kill switch: original table, registers and chroma", rd(c, tab, 66) == stock and frame(c) == stock[::2] and rd(c, sat) == (0x48,))
    d = fresh(conf)
    wait(d, 1000)
    check("restart: not applied without Apply at start-up", rd(d, tab, 66) == stock and rd(d, sat) == (0x40,))
    e = fresh(conf.replace(b"g9_boot=0", b"g9_boot=1"))
    wait(e, 1000)
    check("with it: applied at start-up", rd(e, tab, 66)[::2] == red(16) and frame(e) == red(16))
    keys(e, NOVA, RIGHT, DOWN, DOWN, SET, DOWN, SET)
    wait(e, 400)
    if rd(e, tab, 66) != stock:                       # confirmation asked
        keys(e, SET)
    check("Reset NOVA settings: everything given back", rd(e, tab, 66) == stock and rd(e, sat) == (0x40,))
    for at in (0x84015CF8, 0x84015D3C, 0x8413BF60):
        f = fresh()
        f.poke(at, bytes([f.peek(at, 1)[0] ^ 1]))
        keys(f, *page, SET)
        check(f"unexpected byte at {at:#x}: refused, nothing written", rd(f, tab, 66) == stock and rd(f, sat) == (0x40,) and rd(f, state) == (2,))


def grain() -> None:
    """Looks > Grain: shooting record of real photos: effect filled in by the camera's code (0x0403E612 and 0x0403F082), then dispatched (0x0415F814)."""
    print("\n[photo grain]")
    SITE, WORD = 0x8403E020, 0x460BB570
    D, FX, ARG, OBJ = IMG, IMG + 0x400, IMG + 0x1C00, IMG + 0x2000
    words = lambda c: {struct.unpack("<I", c.mu.mem_read(a, 4))[0] for a in (SITE, SITE & gp.LOW)}
    u32 = lambda c, a, n=1: struct.unpack(f"<{n}I", c.mu.mem_read(a, 4 * n))

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        done = {a for lo, hi, _p in c.mu.mem_regions() for a in range(lo, hi + 1, 0x1000)}
        for a in {*range(IMG + 0x1000, IMG + 0x3000, 0x1000), 0x05E6F000, 0x0629E000} - done:
            c.page(a)
        c.files[LUT] = LUTS
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c

    def shot(c: Cam, native: dict = {}) -> tuple:
        """Returns (complete record, type of effect, 4 settings) from both calls of the camera; registers, stack and settings must be intact."""
        mu, keep, out = c.mu, c.mu.context_save(), []
        for at, end in ((0x0403E612, 0x0403E636), (0x0403F082, 0x0403F0A6)):
            mu.mem_write(IMG, bytes(0x3000))
            for o, v in native.items():
                mu.mem_write(FX + o, struct.pack("<I", v))
            mu.mem_write(FX + 0x682, struct.pack("<H", 0x10E))       # photo format
            was = bytes(mu.mem_read(FX, 0x800))
            regs = (D, FX, 6, 1, 8, 9, 10, 11)
            for i, v in enumerate(regs[:5]):
                mu.reg_write(R4 + i, v)
            for x, v in zip((ac.UC_ARM_REG_R9, ac.UC_ARM_REG_R10, ac.UC_ARM_REG_R11), regs[5:]):
                mu.reg_write(x, v)
            sp = STACK - 0x100
            mu.mem_write(sp, b"\xA5" * 0x100)
            mu.reg_write(ac.UC_ARM_REG_SP, sp)
            mu.emu_start(at | 1, end, count=20000)
            assert mu.reg_read(ac.UC_ARM_REG_PC) == end and mu.reg_read(ac.UC_ARM_REG_SP) == sp and mu.reg_read(R0) == 0
            assert tuple(mu.reg_read(x) for x in (*range(R4, R4 + 5), ac.UC_ARM_REG_R9, ac.UC_ARM_REG_R10, ac.UC_ARM_REG_R11)) == regs
            assert bytes(mu.mem_read(FX, 0x800)) == was, "camera settings modified"
            assert bytes(mu.mem_read(sp + 0x68, 0x98)) == b"\xA5" * 0x98, "stack overflow"
            out.append(bytes(mu.mem_read(D, 0x200)))
        mu.context_restore(keep)
        assert out[0][:0x15D] + out[0][0x15E:] == out[1][:0x15D] + out[1][0x15E:], "the two calls differ"
        d = out[0]
        return d, struct.unpack_from("<I", d, 0x124)[0], struct.unpack_from("<4I", d, 0x128)

    def stage(c: Cam) -> list:
        """The camera's dispatcher with the last record: (effect routine, level or variant, size)."""
        mu, keep, got = c.mu, c.mu.context_save(), []
        mu.mem_write(OBJ, struct.pack("<I", OBJ + 0x40) + bytes(0x3C) + struct.pack("<8I", *[OBJ + 0x81] * 8) + bytes(0x20) + b"\x70\x47")
        mu.mem_write(ARG, struct.pack("<8I", 0, 0, IMG, 0, IMG, 0x100, 0x100, 0x100 | 0x870 << 16))
        mu.mem_write(STACK, struct.pack("<3I", ARG + 0x100, ARG + 0x140, 0x870 << 16 | 0x100))

        def stop(_m, at, _n, _u):
            if at in (0x041729A2, 0x041A0942):           # memory manager; run of the stage, not relevant here
                mu.reg_write(R0, OBJ)
                mu.reg_write(ac.UC_ARM_REG_PC, mu.reg_read(ac.UC_ARM_REG_LR))
            else:
                r0 = mu.reg_read(R0)
                got.append((at, struct.unpack("<H", mu.mem_read(r0 + 0x44, 2))[0] ))
                mu.emu_stop()
        hs = [mu.hook_add(unicorn.UC_HOOK_CODE, stop, begin=a, end=a) for a in (0x041729A2, 0x041A0942, LUMIX, ROUGH)]
        for i, v in enumerate((D + 0x124, ARG, OBJ, 1)):
            mu.reg_write(R0 + i, v)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.reg_write(ac.UC_ARM_REG_LR, tp.RET | 1)
        mu.emu_start(0x0415F815, tp.RET, count=20000)
        for h in hs:
            mu.hook_del(h)
        mu.context_restore(keep)
        return got

    LUMIX, ROUGH = 0x041F9EE8, 0x0419D074
    native = {"grainy monochrome": ({0x774: 1, 0x778: 3}, 7), "soft focus": ({0x744: 1, 0x748: 3}, 2), "the camera's own grain": ({0x784: 1, 0x788: 2, 0x78C: 1}, 9), "other effect": ({0x738: 1}, 1), "effect 3": ({0x74C: 1}, 3), "effect 6": ({0x760: 1}, 6),
              "effect 8": ({0x77C: 1}, 8)}
    c = fresh()
    ref = shot(c)
    nat = {n: shot(c, f) for n, (f, _k) in native.items()}
    check("at start: original instruction, no effect", words(c) == {WORD} and ref[1:] == (0, (0,) * 4))
    check("reference: the camera's effects are recognised", all(nat[n][1] == k for n, (_f, k) in native.items()), {n: v[1] for n, v in nat.items()})
    shot(c, native["the camera's own grain"][0])
    check("reference: the camera's own grain, level 2, Lumix stage", stage(c) == [(LUMIX, 2)], stage(c))
    shot(c, native["grainy monochrome"][0])
    check("reference: the camera's grainy monochrome, level 3, stage with the noise tile", stage(c) == [(ROUGH, 3)], stage(c))
    page = (NOVA, DOWN, SET, *[DOWN] * 7)
    keys(c, *page)
    check("menu open: nothing written", words(c) == {WORD})
    for lv in (1, 2, 3):
        keys(c, RIGHT)
        d = shot(c)
        check(f"Lumix level {lv}: effect 9 requested", d[1:] == (9, (1, lv, 1, 0x10E)), d[1:])
        check(f"Lumix level {lv}: same stage as the camera's grain", stage(c) == [(LUMIX, lv)])
        check("the rest of the record does not change", d[0][:0x124] == ref[0][:0x124] and d[0][0x138:] == ref[0][0x138:])
    check("hook installed through both aliases", len(words(c)) == 1 and words(c) != {WORD})
    for n, (f, _k) in native.items():
        check(f"photo with {n}: the camera's record", shot(c, f)[0] == nat[n][0])
    keys(c, DOWN, RIGHT)
    for lv, var in ((3, 4), (2, 2), (1, 0)):
        d = shot(c)
        check(f"Rough level {lv}: variant {var}, grainy monochrome stage", d[1] == 7 and d[2][:2] == (1, var) and stage(c) == [(ROUGH, var)], (d[1:], stage(c)))
        if lv > 1:
            keys(c, UP, LEFT, DOWN)
    keys(c, UP, RIGHT, NOVA)
    for _ in range(260):
        c.turn()
    conf = c.files.get(CFG, b"")
    check("saved", b"grain=3\n" in conf and b"grain_type=1\n" in conf)
    check("menu closed: stays active", shot(c)[1:] == (7, (1, 2, 0, 0)))
    e = fresh(conf)
    check("at start-up: not restored (NOVA's rule)", words(e) == {WORD} and shot(e)[0] == ref[0])
    keys(e, *page, LEFT)
    check("then restored at the first change", shot(e)[1:] == (7, (1, 0, 0, 0)))
    e.poke(ST + 0x1C, struct.pack("<I", 9))
    check("kill switch: the camera's record at once", shot(e)[0] == ref[0])
    e.settle()
    e.turn()
    check("kill switch: original instruction", words(e) == {WORD})
    keys(c, NOVA, *[DOWN] * 7, LEFT, LEFT)                # the page opens again on its first row
    check("off: original instruction", words(c) == {WORD} and shot(c)[0] == ref[0], (words(c), shot(c)[1:]))
    names = re.findall(r'^ \{"([^"]+)"', (ROOT / "src/looks.c").read_text(encoding="utf-8"), re.M)
    mono = names.index("Grit Mono 400") + 1              # strong grain in NOVA's table
    f = fresh(b"look=%d\n" % mono)
    check("film loaded, Grain on Off (default): nothing", words(f) == {WORD})
    keys(f, *page, LEFT)
    check("Film default with a film: that film's grain", shot(f)[1:] == (9, (1, 3, 1, 0x10E)), shot(f)[1:])
    f = fresh(b"grain=2\n")
    keys(f, *page, LEFT, LEFT)
    check("Film default without a film: nothing", words(f) == {WORD} and shot(f)[0] == ref[0])
    for at in (SITE, SITE + 4, 0x8403E07E, 0x8403E0A8, 0x8403E632, 0x8403F0A2):
        f = fresh()
        f.poke(at, bytes([f.peek(at, 1)[0] ^ 1]))
        old = words(f)
        keys(f, *page, RIGHT)
        check(f"unexpected byte at {at:#x}: refused, nothing written", words(f) == old)


def texture() -> None:
    """Looks > Texture: our values read by the firmware's real uploads (noise 0x0413FEE8, detail 0x0413FF54), then given back."""
    print("\n[texture]")
    NR, DET = 0x7C026484 + 0x14, 0x7C026876              # registers of sections 0x840 and 0x988, unit 1

    def shot(c: Cam, gains=(128, 130, 128, 131, 52, 53, 54, 55), nr=12, post=12) -> tuple:
        img = bytearray(0x2200)
        for o in (0, 0x840, 0x988):
            struct.pack_into("<I", img, o, 1)
        for o in (0x10, 0x2E, 0x44):
            struct.pack_into("<4H", img, o, 1000, 1001, 1002, 1003)
        struct.pack_into("<8H", img, 0x99A, *gains)
        struct.pack_into("<H", img, 0x85C, nr)
        img[0x1462] = post
        c.mu.mem_write(IMG, bytes(img))
        call(c, 0x0413FC6C, IMG)                         # our hook, at the start of the upload
        mid = c.mu.mem_read(IMG, 0x2200)
        w = call(c, 0x0413FEE8, IMG + 0x840) | call(c, 0x0413FF54, IMG + 0x988)
        call(c, 0x040234F4, IMG + 0x14E4)                # the LUT goes last: everything is given back
        assert bytes(c.mu.mem_read(IMG, 0x2200)) == bytes(img), "picture not given back"
        regs = sorted((a, v) for a, v in w.items() if a >= 0x7C026400)
        return struct.unpack_from("<8H", mid, 0x99A), struct.unpack_from("<H", mid, 0x85C)[0], mid[0x1462], regs

    def keys(c: Cam, *k: int) -> None:
        for x in k:
            c.press(x)
            c.settle()

    def fresh(cfg: bytes = b"") -> Cam:
        c = prep(Cam())
        for a in range(IMG + 0x1000, IMG + 0x3000, 0x1000):
            c.mu.mem_map(a, 0x1000)
        if cfg:
            c.files[CFG] = cfg
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c
    c = fresh()
    stock = (128, 130, 128, 131, 52, 53, 54, 55)
    ref = shot(c)
    check("off: nothing changed", ref[:3] == (stock, 12, 12))
    keys(c, NOVA, DOWN, SET, *[DOWN] * 9)
    got = {}
    for lv, g in ((1, 180), (2, 228), (3, 255)):
        keys(c, RIGHT)
        got[lv] = shot(c)
        check(f"level {lv}: detail {g}, noise 1, other gains intact", got[lv][:3] == ((g,) * 4 + stock[4:], 1, 1), got[lv][:3])
    a, b = dict(ref[3]), dict(got[2][3])
    diff = {k: (a[k], b[k]) for k in a if a[k] != b[k]}
    check("the firmware sends these values, and only these", a.keys() == b.keys() and any(v == (12, 1) for v in diff.values())
          and any(v[1] & 0xFF00 == 228 << 8 for v in diff.values()) and any(v[1] & 0xFF == 228 for v in diff.values()) and 3 <= len(diff) <= 4, {hex(k): tuple(map(hex, v)) for k, v in diff.items()})
    zero = shot(c, (0,) * 8, 0, 0)
    check("detail and noise at zero in this mode: left at zero", zero[:3] == ((0,) * 8, 0, 0))
    keys(c, LEFT)
    check("detail already stronger: not lowered", shot(c, (252,) * 4 + stock[4:], 1, 1)[:3] == ((252,) * 4 + stock[4:], 1, 1))
    keys(c, NOVA)
    end = c.now + 3000
    while c.now < end:
        c.turn()
    conf = c.files[CFG]
    check("saved", b"texture=2\n" in conf)
    d = fresh(conf)
    d.turn()
    check("restart: restored", shot(d)[:3] == ((228,) * 4 + stock[4:], 1, 1))
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    check("kill switch: the camera's picture", shot(c)[:3] == (stock, 12, 12))


def fn() -> None:
    """NOVA Fn: the camera's real dispatchers (0x040E5294, scope 0x04117CD6, deferred press 0x040EBAC0) with our two hooks."""
    print("\n[NOVA Fn]")
    FN, SC, TAB = 0x840E5294, 0x84117CE0, 0x060999F7
    STOCK = bytes.fromhex("22349b35323522274c4c")
    EXEC, OPEN, CLOSE, RAW, MAG, AVAIL, ZOOM = 0x040E489C, 0x040E3A58, 0x041248A8, 0x041246CA, 0x0411C3EA, 0x04117422, 0x0411979A
    words = lambda c: [{struct.unpack("<I", c.mu.mem_read(a, 4))[0] for a in (x, x & gp.LOW)} for x in (FN, SC)]
    tab = lambda c: bytes(c.mu.mem_read(TAB, 10))
    b8 = lambda c, a: c.mu.mem_read(a, 1)[0]
    u16 = lambda c, a: struct.unpack("<H", c.mu.mem_read(a, 2))[0]
    OFF = [{0x2500B570}, {0x2C82B3ED}]

    def fresh(boot: int = 1, **kv: int) -> Cam:
        c = prep(Cam())
        done = {a for lo, hi, _p in c.mu.mem_regions() for a in range(lo, hi + 1, 0x1000)}
        for a in {0x05E64000, 0x05E65000, 0x06099000, 0x0609A000, 0x062CD000, 0x7C056000} - done:
            c.page(a)
        c.mu.mem_write(0x7C05646C, struct.pack("<33I", *struct.unpack("<66I", DUMP[0xE63B4C:0xE63B4C + 264])[::2]))
        c.mu.mem_write(TAB, STOCK)
        c.mu.mem_write(0x062CDC80, b"\x10")                # mode A
        c.mu.mem_write(0x060999E8, struct.pack("<H", 400))
        c.mu.mem_write(0x05E658A4, bytes(0x40))
        c.files[LUT] = LUTS
        c.files[CFG] = "".join(f"{k}={v}\n" for k, v in dict(g9_boot=boot, **kv).items()).encode()
        c.ev, c.okopen, c.allowed = [], True, True

        def stub(_m, at, _n, _u) -> None:
            mu, r = c.mu, c.regs(R0, 4)
            at &= gp.LOW
            ret = 1
            if at == EXEC:
                c.ev.append(("exec", r[0]))
            elif at == OPEN:
                c.ev.append(("open", *r))
                ret = int(c.okopen)
                if ret:
                    mu.mem_write(0x05E658A7, bytes([r[0]]))
            elif at == RAW:
                c.ev.append(("raw", *r))
                mu.mem_write(0x05E658A7, bytes([r[0]]))
            elif at == CLOSE:
                c.ev.append(("close",))
                mu.mem_write(0x05E658A7, b"\0")
            elif at == MAG:
                c.ev.append(("mag", r[0]))
                mu.mem_write(0x060999E8, struct.pack("<H", r[0]))
            elif at == AVAIL:
                ret = int(c.allowed)
            elif at == ZOOM:
                ret = 0
            mu.reg_write(R0, ret)
            for x in (R0 + 1, R0 + 2, R0 + 3, ac.UC_ARM_REG_R12):
                mu.reg_write(x, 0xDEADBEEF)
            mu.reg_write(ac.UC_ARM_REG_PC, mu.reg_read(ac.UC_ARM_REG_LR))
        for f in (EXEC, OPEN, CLOSE, RAW, MAG, AVAIL, ZOOM):
            for a in (f, f | 0x80000000):
                c.mu.hook_add(unicorn.UC_HOOK_CODE, stub, begin=a, end=a)
        c.chain()
        c.spawn()
        for _ in range(4):
            c.turn()
        c.poll(0, 0)
        return c

    def ui(c: Cam, at: int, r0: int, r1: int = 0x11111111) -> tuple:
        """One camera routine in the UI task; registers and stack must be intact. Returns (r0, events)."""
        mu, keep = c.mu, c.mu.context_save()
        c.ev.clear()
        for i in range(8):
            mu.reg_write(R4 + i, 0x44440000 + i)
        mu.reg_write(R0, r0)
        mu.reg_write(R0 + 1, r1)
        mu.reg_write(ac.UC_ARM_REG_SP, STACK)
        mu.reg_write(ac.UC_ARM_REG_LR, tp.RET | 1)
        mu.emu_start(at | 1, tp.RET, count=20000)
        assert mu.reg_read(ac.UC_ARM_REG_PC) == tp.RET and mu.reg_read(ac.UC_ARM_REG_SP) == STACK, hex(mu.reg_read(ac.UC_ARM_REG_PC))
        assert [mu.reg_read(R4 + i) for i in range(8)] == [0x44440000 + i for i in range(8)], "registers"
        r = mu.reg_read(R0)
        mu.context_restore(keep)
        return r, list(c.ev)
    fire = lambda c, code: ui(c, 0x040E5294, code)
    key = lambda c, k, way=0: ui(c, 0x04117CD6, k, way)       # Fn key while the scope is open

    def turns(c: Cam, n: int = 6) -> None:
        for _ in range(n):
            c.turn()

    c = fresh(0, g9_fna_btn=3, g9_fna_fn=14)
    check("without Apply at start-up: nothing written", words(c) == OFF and tab(c) == STOCK)
    same = {k: fire(c, k) for k in (0x22, 0x30, 0x4C, 0x60, 0x73, 0x8A, 0xA0)}
    native = {k: (key(c, 0x15, w)) for w in (0, 1) for k in (w,)}
    c = fresh(1, g9_fna_btn=3, g9_fna_fn=14, g9_fnb_btn=6, g9_fnb_fn=6)
    check("at start-up: Fn3 and Fn6 taken, the others intact", tab(c) == STOCK[:2] + b"\x68" + STOCK[3:5] + b"\x69" + STOCK[6:] and all(len(w) == 1 for w in words(c)) and words(c) != OFF, tab(c).hex())
    check("camera codes: same effects as before", {k: fire(c, k) for k in same} == same, same)
    check("the camera's Fn keys in the scope: same", {w: key(c, 0x15, w) for w in (0, 1)} == native)
    c.mu.mem_write(0x0609998D, b"\x01")
    check("Style: Standard: native code 0x82", fire(c, 0x68)[1] == [("exec", 0x82)])
    c.mu.mem_write(0x0609998D, b"\0")
    check("already on Standard: nothing", fire(c, 0x68) == (1, []))
    c.mu.mem_write(0x0609996A, b"\0")
    check("WB: Shade: native code 0x76", fire(c, 0x69)[1] == [("exec", 0x76)])
    c.mu.mem_write(0x0609996A, b"\x0c")
    check("already on Shade: nothing", fire(c, 0x69) == (1, []))
    c.mu.mem_write(0x0609996A, b"\0")
    c.mu.mem_write(REC, b"\1")
    check("during a recording: refused", fire(c, 0x69) == (1, []))
    c.mu.mem_write(REC, b"\0")
    c.mu.mem_write(0x062CDC80, b"\x05")
    check("outside P, A, S, M: balance refused", fire(c, 0x69) == (1, []))
    c.mu.mem_write(0x062CDC80, b"\x10")
    c.allowed = False
    check("not allowed by the camera: refused", fire(c, 0x69) == (1, []) and fire(c, 0x68) == (1, []))
    c.allowed = True
    held = tab(c)
    c.mu.mem_write(0x03E5F0DF, STOCK)
    for wb in (0x1A, 0x00):                            # Shade by Fn, AWBc or AWB by hand, Shade again: the camera reloads its settings each time
        c.mu.mem_write(0x0609996A, b"\x0c")
        ui(c, 0x03FDABB2, 0x06099918)                  # real copy of the store -> active settings
        c.mu.mem_write(0x0609996A, bytes([wb]))
        wiped = tab(c) == STOCK
        turns(c, 1)
        check(f"settings reloaded, balance {wb:#x} chosen by hand: Fn sets Shade again", wiped and tab(c) == held and fire(c, 0x69)[1] == [("exec", 0x76)], tab(c).hex())
    new = bytearray(STOCK)
    new[2] = 0x30                                      # Fn3 reassigned in the camera's menu while NOVA holds it
    c.mu.mem_write(TAB, bytes(new))
    turns(c, 1)
    check("button reassigned in the camera's menu: still NOVA's", tab(c) == held)
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    turns(c)
    check("kill switch: table up to date and original sites", tab(c) == bytes(new) and words(c) == OFF)
    wb, st = [0, 1, 2, 0x0C, 3, 5, 8, 9, 0x0A, 0x0B, 0x0D], [0x82, 0x83, 0x84, 0x85, 0x86, 0x88, 0x89, 0x8A]
    got = []
    for i in range(3, 22, 2):
        c = fresh(1, g9_fna_btn=1, g9_fna_fn=i, g9_fnb_btn=2, g9_fnb_fn=min(i + 1, 21))
        c.mu.mem_write(0x0609996A, b"\xEE")
        c.mu.mem_write(0x0609998D, b"\xEE")
        got += [fire(c, 0x68)[1][0][1], fire(c, 0x69)[1][0][1]]
        for j, code in ((i, 0x68), (min(i + 1, 21), 0x69)):     # the value taken as "already set" is the one this native code sets
            c.mu.mem_write(0x0609996A if j < 14 else 0x0609998D, bytes([wb[j - 3] if j < 14 else j - 14]))
            assert fire(c, code) == (1, []), j
    check("the 11 balances and the 8 styles in the order of the list", got[:19] == [*range(0x73, 0x7E), *st], [hex(x) for x in got])

    c = fresh(1, g9_fna_btn=1, g9_fna_fn=1, g9_af_mag=2, g9_af_disp=1)
    check("scope: opened at 6x full screen, cause button", fire(c, 0x68) == (1, [("mag", 600), ("open", 2, 1, 0, 0)]))
    check("scope open, same key: closed, magnification restored", [key(c, 0x15, w)[1] for w in (0,)] == [[("close",), ("mag", 400)]] and u16(c, 0x060999E8) == 400)
    fire(c, 0x68)
    check("... and through the other scope screen", key(c, 0x15, 1)[1] == [("close",), ("mag", 400)])
    fire(c, 0x68)
    c.mu.mem_write(0x05E658A7, b"\0")
    check("closed by the camera: the next press opens it again", fire(c, 0x68)[1] == [("mag", 400), ("mag", 600), ("open", 2, 1, 0, 0)])
    key(c, 0x15)
    c.mu.mem_write(0x05E658A7, b"\2")
    check("the user's own MF magnifier: left alone", fire(c, 0x68) == (1, []))
    c.mu.mem_write(0x05E658A7, b"\0")
    c.okopen = False
    c.mu.mem_write(0x0609A5FD, b"\4")
    check("refused by the camera: magnification restored", fire(c, 0x68)[1] == [("mag", 600), ("open", 2, 1, 0, 0), ("mag", 400)])
    c = fresh(1, g9_fna_btn=1, g9_fna_fn=1, g9_af_force=1, g9_af_disp=2)
    c.okopen = False
    c.mu.mem_write(0x060999E4, struct.pack("<hh", -5, 7))
    for mode, want in ((4, True), (3, False), (5, False)):
        c.mu.mem_write(0x0609A5FD, bytes([mode]))
        ev = fire(c, 0x68)[1]
        check(f"AFS without lock, focus {mode}", ev == [("open", 3, 1, 0, 0)] + ([("raw", 3, 0xFFFFFFFB, 7, 0)] if want else []), ev)
        if want:
            key(c, 0x15)
    c = fresh(1, g9_fna_btn=2, g9_fna_fn=1, g9_af_hold=1)
    pend = lambda: (b8(c, 0x05E657B0), b8(c, 0x05E65720))
    c.poll(*[0x200] * 6)
    fire(c, 0x68)
    c.poll(0x200, 0x200)
    held = pend()
    c.poll(0, 0)
    check("Hold: nothing while held, then the deferred press of Fn2", held[0] == 0 and pend() == (1, 0x16), (held, pend()))
    slot = ui(c, 0x040EBAC0, 0x16)[0]
    check("release: closed, does not open again", b8(c, TAB + slot) == 0x68 and fire(c, 0x68)[1] == [("close",)] and b8(c, 0x05E658A7) == 0)
    c.mu.mem_write(0x05E657B0, b"\0")
    c.poll(*[0] * 5)
    check("a single deferred press", pend()[0] == 0)

    c = fresh(1, g9_fna_btn=4, g9_fna_fn=26, g9_fnb_btn=5, g9_fnb_fn=27, g9_lock_disp=1)
    seen = lambda: (struct.unpack("<I", c.mu.mem_read(gt.KEY_MASK, 4))[0], u16(c, gt.KEY_MASK + 0x2E), u16(c, gt.KEY_MASK + 0x32))

    def keys_seen(mask: int) -> tuple:
        c.mu.mem_write(gt.KEY_MASK + 0x2E, b"\1\0\0\0\xFF\xFF")
        c.poll(mask)
        r = seen()
        c.poll(0, 0)
        return r
    free = keys_seen(0x10878 | 3)
    fire(c, 0x68)
    locked = keys_seen(0x10878 | 3)
    check("Operation lock: arrows, DISP and dials blocked, the rest passes", free == (0x1087B, 1, 0xFFFF) and locked == (0x10003, 0, 0), (free, locked))
    fire(c, 0x68)
    check("second press: everything is back", keys_seen(0x78) == (0x78, 1, 0xFFFF))
    fire(c, 0x69)
    c.settle()
    check("Open NOVA: menu opened by our task", c.s("state") == 3 and c.s("shown") == 1)

    c = fresh(1, g9_fna_btn=1, g9_fna_fn=24, g9_fnb_btn=2, g9_fnb_fn=25)
    seen = lambda: struct.unpack("<I", c.mu.mem_read(gt.KEY_MASK, 4))[0]

    def scans(n: int, mask: int = 0) -> list[int]:
        out = []
        for _ in range(n):
            c.poll(mask)
            out.append(seen())
        return out
    for code, bit, name in ((0x68, 0x2000, "Video record"), (0x69, 0x100, "Rec / playback switch")):
        for again in (1, 2):
            got = fire(c, code), fire(c, code), scans(14, 1)
            check(f"{name}, press {again}: key held for 12 scans, then released, shutter intact", got == ((1, []), (1, []), [bit | 1] * 12 + [1] * 2), got)
    fire(c, 0x68)
    c.poke(ST + 0x1C, struct.pack("<I", 9))
    check("kill switch: no simulated key", scans(3) == [0] * 3)

    c = fresh(1, g9_fna_btn=1, g9_fna_fn=2, g9_fnb_btn=2, g9_fnb_fn=23)
    tabn = lambda: struct.unpack("<66I", c.mu.mem_read(0x05E63B4C, 264))
    stock = tabn()
    fire(c, 0x68)
    none_yet = tabn() == stock
    turns(c)
    on = tabn()
    fire(c, 0x68)
    turns(c)
    check("Night mode: monitor and viewfinder in red, then back, by our task", none_yet and on != stock and on[::2] == on[1::2] and tabn() == stock)
    fire(c, 0x69)
    turns(c, 20)
    look = c.s("state"), struct.unpack("<I", c.peek(ST + 0xD0, 4))[0] >> 8 & 0xFFFF
    check("Style: Cinelike V: film loaded", look[1] > 0, look)
    c.press(NOVA)
    c.settle()
    c.press(NOVA)
    end = c.now + 4000
    while c.now < end:
        c.turn()
    conf = c.files[CFG]
    check("saved", f"look={look[1]}\n".encode() in conf and b"g9_fnb_fn=23\n" in conf and b"g9_fna_btn=1\n" in conf)
    c = fresh(1, g9_fna_btn=1, g9_fna_fn=14, look=look[1])
    fire(c, 0x68)
    turns(c, 10)
    check("another style removes the Cinelike film", struct.unpack("<I", c.peek(ST + 0xD0, 4))[0] >> 8 & 0xFFFF == 0)
    c = fresh(1, g9_fna_btn=1, g9_fna_fn=14, look=look[1] - 2)
    fire(c, 0x68)
    turns(c, 10)
    check("but keeps another film", struct.unpack("<I", c.peek(ST + 0xD0, 4))[0] >> 8 & 0xFFFF == look[1] - 2)

    c = fresh(1, g9_fna_btn=3, g9_fna_fn=14, g9_fnb_btn=3, g9_fnb_fn=4)
    check("same button twice: A only", tab(c) == STOCK[:2] + b"\x68" + STOCK[3:])
    c = fresh(0)
    for k in (NOVA, RIGHT, DOWN, RIGHT, SET, *[DOWN] * 8, SET, RIGHT):
        c.press(k)
        c.settle()
    one = tab(c), words(c)
    for k in (DOWN, RIGHT):
        c.press(k)
        c.settle()
    two = tab(c)
    for k in (UP, RIGHT):
        c.press(k)
        c.settle()
    three = tab(c)
    for k in (LEFT, LEFT):
        c.press(k)
        c.settle()
    check("menu: Fn1 alone does nothing, function chosen: set, Fn2, then Off: everything given back", one == (STOCK, OFF) and two == b"\x68" + STOCK[1:] and three == STOCK[:1] + b"\x68" + STOCK[2:] and tab(c) == STOCK and words(c) == OFF,
          (one, two.hex(), three.hex(), tab(c).hex()))

    def bad(at: int) -> bool:
        real = Cam.chain

        def patched(c: Cam) -> None:
            c.poke(at, b"\0\xBF")
            real(c)
        Cam.chain = patched
        try:
            c = fresh(1, g9_fna_btn=1, g9_fna_fn=1)
        finally:
            Cam.chain = real
        return tab(c) == STOCK and c.s("state") == 2
    check("unexpected bytes: refused, table intact", all(bad(a) for a in (0x840E5298, 0x84117CE4, 0x840E3A58, 0x84124790, 0x840EEFC0)))


def main() -> int:
    for f in (films, tones, peek, hud, night, fn, sscan, expo, sound, interrupt, grain, texture, livelut, settings, languages, boot, browse, swaps, keys, breakers, overlays, guides, limit, touch, refusals, warm):
        f()
        sys.stdout.flush()
    print("\nRESULT:", "PASS" if tp.ok else "FAIL")
    return 0 if tp.ok else 1


if __name__ == "__main__":
    sys.exit(main())
