"""Camera access. Read-only access goes through the project's existing transport (gx80_usb_probe.LibUSB,
gx80_ram_patch.read, LibUSB.exchange_word); the only camera write the installer ever causes is running the
existing gx80_pubkey_patch.py --apply (RAM only), through ScriptRunner. Flashing is done by the camera itself
when the user presses Yes at the camera's own update prompt.
"""
from __future__ import annotations

import contextlib
import io
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import EXIT_START, InstallerError, paths, usbshim
from .targets import CameraFacts, Targets, h, sha


def usb_hint(msg: str) -> str:
    if "found 0" in msg:
        return ("The camera's service USB interface (04da:2370) was not found. Check: camera switched on, cable "
                "plugged into the camera's USB port and directly into the computer, then see the guide, step "
                "'Connect the camera' (service-mode key combination).")
    if "found 2" in msg or "found 3" in msg:
        return "More than one camera in service mode is connected. Connect only one."
    if "libusb -3" in msg:
        return ("Access to the USB device was denied. Linux: allow USB access (the installer offers it: choose Allow) and "
                "replug the camera. Windows: the WinUSB driver is not bound to the camera (see the guide, Zadig).")
    if "libusb -12" in msg or "libusb -5" in msg:
        return ("The operating system has no usable driver for the camera's service interface. Windows: bind "
                "WinUSB to 04DA:2370 with Zadig (see the guide).")
    if "libusb -6" in msg:
        return "Another program is using the camera (close Lumix Tether, Image App bridges, gphoto, etc.)."
    if "libusb -4" in msg or "libusb -7" in msg or "-71" in msg:
        return "The camera stopped answering. Unplug and replug the USB cable and try again."
    return "USB error."


class RealCamera:
    """Thin adapter over the existing scripts' transport. Opened per check, closed before any subprocess."""

    def __init__(self, targets: Targets, ui):
        self.t = targets
        self.ui = ui
        self.usb = None
        self._probe = None
        self._ramread = None

    def _import(self):
        root = str(paths.repo_root())
        if root not in sys.path:
            sys.path.insert(0, root)
        usbshim.install()
        try:
            import gx80_usb_probe  # noqa: WPS433 (existing project script)
            import gx80_ram_patch  # noqa: WPS433
        except ImportError as e:
            raise InstallerError(f"cannot load the project's USB scripts from {root}: {e}") from None
        self._probe, self._ramread = gx80_usb_probe, gx80_ram_patch

    def open(self) -> None:
        if not usbshim.libusb_available():
            raise InstallerError("The USB library (libusb) was not found. The installer carries its own copy: download "
                                 "the installer again and keep its folder together.")
        self._import()
        vid, pid = self.t.usb
        buf = io.StringIO()
        self.usb = self._probe.LibUSB()
        try:
            with contextlib.redirect_stdout(buf):
                self.usb.open(vid, pid)
        except (RuntimeError, OSError) as e:
            self.ui.log(buf.getvalue())
            self.close()
            raise InstallerError(f"{usb_hint(str(e))}\n  (detail: {e})", EXIT_START) from None
        self.ui.log(buf.getvalue())

    def close(self) -> None:
        if self.usb is not None:
            try:
                self.usb.close()
            finally:
                self.usb = None

    def usb_strings(self) -> dict:
        out = {}
        for i, k in ((1, "manufacturer"), (2, "product"), (3, "serial")):
            try:
                out[k] = self.usb.string(i)
            except Exception as e:  # informational only
                out[k] = f"<{e}>"
        return out

    def read(self, addr: int, n: int) -> bytes:
        try:
            return self._ramread.read(self.usb, addr, n)
        except (RuntimeError, ValueError, OSError) as e:
            raise InstallerError(f"{usb_hint(str(e))}\n  (read 0x{addr:x}: {e})", EXIT_START) from None

    def words(self, area: int, index: int, count: int) -> bytes:
        try:
            return b"".join(self.usb.exchange_word(i, area, 0.02).to_bytes(2, "little")
                            for i in range(index, index + count))
        except (RuntimeError, ValueError, OSError) as e:
            raise InstallerError(f"{usb_hint(str(e))}\n  (settings word read: {e})", EXIT_START) from None

    def facts(self) -> CameraFacts:
        self.open()
        try:
            return collect_facts(self, self.t)
        finally:
            self.close()


def collect_facts(cam, t: Targets) -> CameraFacts:
    """Read-only. Reads the version first and stops there if the version is not a supported profile, so no
    version-specific address is ever read on an unknown firmware."""
    f = CameraFacts()
    if hasattr(cam, "usb_strings"):
        f.usb_strings = cam.usb_strings()
    f.version_word = struct.unpack("<H", cam.read(t.version_word_addr, 2))[0]
    prof = t.profile(f.version_word)
    if prof is None:
        return f
    # Each read is profile-driven: a field whose address the profile omits is skipped, not read.
    # GX80 profiles carry every key, so this is identical to reading them all; a partial profile
    # (e.g. a camera still being brought up, where some addresses are not yet confirmed) recognizes
    # and reports what it can instead of crashing on a missing/placeholder address. The diagnose side
    # (targets.classify) already treats every one of these facts as optional.
    ident = prof.get("identity")
    if ident and "word_index" in ident:
        f.identity = cam.words(h(ident["area"]), h(ident["word_index"]), ident["words"])
    st = prof.get("settings", {})
    if "init_state_addr" in st:
        f.init_state = struct.unpack("<H", cam.read(h(st["init_state_addr"]), 2))[0]
    if "area_code_addr" in st:
        f.area_code = struct.unpack("<H", cam.read(h(st["area_code_addr"]), 2))[0]
    if "region_gate_addr" in st:
        f.region_gate = cam.read(h(st["region_gate_addr"]), 1)[0]
    if "pal_latch_addr" in st:
        f.pal_latch = struct.unpack("<I", cam.read(h(st["pal_latch_addr"]), 4))[0]
    if "hw_latch_addr" in st:
        f.hw_latch = struct.unpack("<H", cam.read(h(st["hw_latch_addr"]), 2))[0]
    bat = prof.get("battery")
    if bat and "bar_code_addr" in bat:
        f.battery_code = cam.read(h(bat["bar_code_addr"]), 1)[0]
    for name, b in prof.get("blocks", {}).items():
        if not name.startswith("_"):
            f.blocks[name] = sha(cam.read(h(b["addr"]), b["len"]))
    for a in prof.get("samples", {}):
        if not a.startswith("_"):
            f.samples[a] = sha(cam.read(h(a), 1024))
    ls = prof.get("loader_status")
    if ls and "addr" in ls:
        f.loader_status = struct.unpack("<5I", cam.read(h(ls["addr"]), 20))
        f.payload_head = cam.read(h(ls["payload_addr"]), 24)
    return f


def _key_windows(block: bytes, want_sha: str, offsets) -> list:
    """Offsets (from the given candidates) where the 64-byte window of `block` hashes to want_sha. Pure; for the
    G80 layout-aware key apply, where the update-verify pubkey sits at one of two RAM offsets by boot layout."""
    return [o for o in offsets if 0 <= o <= len(block) - 64 and sha(block[o:o + 64]) == want_sha]


def ram_key_apply_builtin(cam: "RealCamera", t: Targets, prof: dict, ui) -> int:
    """RAM-only public-key replacement for firmware versions the existing gx80_pubkey_patch.py does not cover
    (it is hard-wired to v1.2). Same method and guards as that script, same transport (gx80_policy_probe.write_word
    = USB opcode 0x9c, gx80_usb_probe 0x5c block reads): the 1 KiB block must hash to the official v1.x block
    before writing; 32 halfword writes; the whole block must then hash to the expected 'custom' block.
    Returns 0 ok, 1 mismatch after writing, 3 unexpected block before writing (nothing written)."""
    root = str(paths.repo_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    usbshim.install()
    import gx80_policy_probe  # existing script: halfword write 0x9c with ACK check
    blk = prof["blocks"][prof["ram_key"]["block"]]
    rk = prof["ram_key"]
    base = h(blk["addr"])
    custom = bytes.fromhex(t.public_key_le)
    cam.open()
    try:
        before = cam.read(base, 1024)
        okey_sha = rk.get("official_key_sha256")
        if okey_sha:
            # Layout-aware path (G80): the update-verify pubkey sits at one of several RAM offsets depending on boot
            # layout (0x1ce snapshot / 0x2ce post-reboot). Locate the official key by its own hash and write the
            # project key exactly over it, rather than hashing the whole block at one fixed offset (which STOPs in the
            # layout it was not captured in). Writes only those 64 bytes; the camera's own signature check gates the
            # flash afterward.
            offs = [int(o, 16) if isinstance(o, str) else int(o) for o in rk.get("key_offsets", [])]
            if _key_windows(before, sha(custom), offs) and not _key_windows(before, okey_sha, offs):
                ui.say("  The project key is already in the camera's RAM; nothing written.")
                return 0
            hits = _key_windows(before, okey_sha, offs)
            if len(hits) != 1:
                ui.say(f"  STOP: the official key was not found at exactly one expected place (found {len(hits)}); "
                       "nothing written.")
                return 3
            off = hits[0]
            want = before[:off] + custom + before[off + 64:]
            for i in range(0, 64, 2):
                gx80_policy_probe.write_word(cam.usb, 0x80000000 + base + off + i,
                                             int.from_bytes(custom[i:i + 2], "little"))
            after = cam.read(base, 1024)
            ok = after == want and sha(after[off:off + 64]) == sha(custom)
            ui.say("  full-block verification: "
                   + (f"OK (only the 64 key bytes changed, at block offset 0x{off:x})" if ok else "MISMATCH"))
            return 0 if ok else 1
        # --- GX80 whole-block path (unchanged) ---
        key_addr = h(rk["key_addr"])
        off = key_addr - base
        if sha(before) == blk["custom"]:
            ui.say("  The project key is already in the camera's RAM; nothing written.")
            return 0
        if sha(before) != blk["official"]:
            ui.say("  STOP: the key block is not the expected official block; nothing written.")
            return 3
        want = before[:off] + custom + before[off + 64:]
        if sha(want) != blk["custom"]:
            ui.say("  STOP: internal check of the expected block failed; nothing written.")
            return 3
        for i in range(0, 64, 2):
            gx80_policy_probe.write_word(cam.usb, 0x80000000 + key_addr + i, int.from_bytes(custom[i:i + 2], "little"))
        after = cam.read(base, 1024)
        ok = after == want
        ui.say("  full-block verification: " + ("OK (only the 64 key bytes differ)" if ok else "MISMATCH"))
        return 0 if ok else 1
    except (RuntimeError, OSError) as e:
        ui.say(f"  USB error during the RAM key step: {e}")
        return 1
    finally:
        cam.close()


AREA_PAL = {0x102, 0x109, 0x111, 0x108, 0x10a, 0x105, 0x112, 0x107, 0x10b, 0x10e, 0x10f, 0x113, 0x11b, 0x124}
# PAL areas per HIDDEN_FUNCTIONS.md section 5 (EG, EB, EC, EF, EE, GC, GH, GK, GN, GJ, SG, EP, GA, RE); only used by
# the simulator to make a retail camera of that region look plausible (PAL latch 1 while region rules are on).


class FakeCamera:
    """Simulated camera for --dry-run, selftest and tests. Works at the level of collected facts; records calls.

    Scenario: comma-separated tokens. Base state: stock | keyed | installed. Modifiers: fw=v1.2|v1.3,
    area=0xNNN, model=DMC-GX85, retail (region rules on, state 1), service (state 2), lowbatt, modified, weird,
    badmodel, version=0xNNNN (unknown firmware), unreadable-area. Old single names v11, gx85, eb, lowbatt,
    modified, weird, badmodel still work."""

    ALIASES = {"v11": "stock,version=0x0110", "v10": "stock,version=0x0100", "v13": "stock,fw=v1.3",
               "gx85": "stock,area=0x001,model=DMC-GX85", "eb": "stock,area=0x109", "unknown-area": "stock,area=0x10d"}

    def __init__(self, targets: Targets, scenario: str = "stock", fid: Optional[str] = None):
        self.t = targets
        self.calls: list[str] = []
        self.writes: list[str] = []
        self.ram_key = False
        self.unplugged = 0
        tokens = []
        for tok in (self.ALIASES.get(scenario, scenario)).split(","):
            tokens += self.ALIASES.get(tok.strip(), tok.strip()).split(",")
        opts = dict(tk.split("=", 1) for tk in tokens if "=" in tk)
        flags = {tk for tk in tokens if "=" not in tk}
        fid = fid or opts.get("fw", "v1.2")
        prof = targets.profile_by_id(fid)
        self.prof = prof
        b = prof.get("blocks", {})
        area = int(opts.get("area", next(iter(prof["areas"]["tested"]))), 16)
        model = opts.get("model", prof["identity"]["models"][0])
        retail = "retail" in flags or "service" in flags
        # Only the block variants the profile actually carries (a G80 profile has no stock 'ldr' or 'samples').
        stock_blocks = {nm: b[nm]["official"] for nm in ("key", "hook", "ldr", "version")
                        if nm in b and "official" in b[nm]}
        self.f = CameraFacts(
            usb_strings={"manufacturer": "simulated", "product": "simulated", "serial": "SIM0001"},
            version_word=h(prof["version_word"]),
            identity=prof["identity"]["manufacturer"].encode().ljust(32, b"\0") + model.encode().ljust(16, b"\0"),
            init_state=(2 if "service" in flags else 1) if retail else 0, area_code=area,
            region_gate=0 if retail else 1, pal_latch=(1 if area in AREA_PAL else 0) if retail else 0,
            hw_latch=0, battery_code=1,
            blocks=stock_blocks,
            samples={a: v for a, v in prof.get("samples", {}).items() if not a.startswith("_")},
            loader_status=(0xFFFFFFFF,) * 5, payload_head=b"\xff" * 24)
        known = {"stock", "keyed", "installed", "retail", "service", "lowbatt", "modified", "weird", "badmodel",
                 "unreadable-area", ""}
        unknown = flags - known
        if unknown or set(opts) - {"fw", "area", "model", "version"}:
            raise InstallerError(f"unknown simulation scenario {scenario!r}")
        if "keyed" in flags or "installed" in flags:
            self.f.blocks["key"] = b["key"]["custom"]
        if "installed" in flags:
            self.simulate_flash("installed")
        if "lowbatt" in flags:
            self.f.battery_code = 3
        if "modified" in flags:
            k = next(a for a in self.f.samples)
            self.f.samples[k] = "0" * 64
        if "weird" in flags:
            self.f.blocks["key"] = b["key"]["official"]
            self.f.blocks["hook"] = b["hook"]["loader"]
        if "badmodel" in flags:
            self.f.identity = b"Panasonic".ljust(32, b"\0") + b"DMC-GX9".ljust(16, b"\0")
        if "unreadable-area" in flags:
            self.f.area_code = None
        if "version" in opts:
            self.f = CameraFacts(version_word=int(opts["version"], 16))

    def open(self):
        self.calls.append("open")
        if self.unplugged:
            self.unplugged -= 1
            raise InstallerError("The camera was not found (simulated: cable unplugged).", EXIT_START)

    def close(self):
        self.calls.append("close")

    def facts(self) -> CameraFacts:
        self.open()
        self.calls.append("facts")
        import copy
        return copy.deepcopy(self.f)

    # --- simulation hooks, used only by the dry-run flow and tests (never by real hardware code paths)
    def simulate_ram_key(self):
        self.ram_key = True

    def simulate_flash(self, result_state: str):
        """What the camera would look like after a completed update and restart (RAM reloaded from flash)."""
        self.ram_key = False
        b = self.prof["blocks"]
        loader = result_state == "installed"
        # G80 reverts the pubkey at runtime: key is always official, state is read from the hook block.
        if self.prof.get("runtime_key_reverts"):
            self.f.blocks["key"] = b["key"]["official"]
        else:
            self.f.blocks["key"] = b["key"]["custom"] if result_state in ("keyed", "installed") else b["key"]["official"]
        self.f.blocks["hook"] = b["hook"]["loader" if loader else "official"]
        want = "loader" if loader else "official"
        if want in b.get("ldr", {}):  # a G80 profile has no stock 'ldr' fingerprint
            self.f.blocks["ldr"] = b["ldr"][want]
        else:
            self.f.blocks.pop("ldr", None)
        if loader and "test_payload" in self.prof:
            e = self.prof["test_payload"]["expect"]
            self.f.loader_status = (e["open_rc"], e["bytes_read"], h(e["ret"]), e["min_tries"], h(e["cell"]))


class ScriptRunner:
    """Runs an existing project script in a subprocess (through run_script.py, unchanged). Output goes to the
    log and the screen. In dry-run it only prints the command."""

    def __init__(self, ui, dry_run: bool = False):
        self.ui = ui
        self.dry_run = dry_run
        self.history: list[list[str]] = []

    def command(self, name: str, args: list[str]) -> list[str]:
        return [sys.executable, str(Path(__file__).with_name("run_script.py")), str(paths.script(name))] + args

    def run(self, name: str, args: list[str], env_extra: Optional[dict] = None) -> int:
        cmd = self.command(name, args)
        self.history.append(cmd)
        shown = " ".join(cmd[2:])
        if self.dry_run:
            self.ui.say(f"  [dry-run] would run: {shown}")
            return 0
        self.ui.log("run: " + " ".join(cmd))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.update(env_extra or {})
        proc = subprocess.Popen(cmd, cwd=str(paths.repo_root()), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
        for line in proc.stdout:                       # shown as it comes (the calibration copy takes minutes)
            self.ui.raw("    | " + line.rstrip("\n"))
        rc = proc.wait()
        self.ui.log(f"exit code {rc}")
        return rc
