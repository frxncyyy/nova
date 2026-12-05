"""Supported-target data (data/targets.json) and the read-only decision: is this camera a supported target,
and in which installation state is it?  No camera access here: the decision works on CameraFacts."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import EXIT_OK, EXIT_REFUSED, EXIT_VERIFY, InstallerError

HEX64 = set("0123456789abcdef")
# The body's platform code, as stored at settings-area offset 0x9F30: "GX80_" (international) or "GX7M2"
# (Japanese GX7 Mark II). Panasonic names the update file <code>V<version>.bin: GX80_V13.bin, GX7M2V13.bin.
PLATFORM_CODE_RE = re.compile(r"^[A-Z0-9]{3,6}_?$")


def is_platform_code(code) -> bool:
    return isinstance(code, str) and bool(PLATFORM_CODE_RE.match(code))


def h(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _is_sha(s) -> bool:
    return isinstance(s, str) and len(s) == 64 and set(s) <= HEX64


class Targets:
    def __init__(self, data: dict, source: str = "?"):
        self.data = data
        self.source = source
        self.validate()

    @classmethod
    def load(cls, path: Path) -> "Targets":
        try:
            return cls(json.loads(Path(path).read_text(encoding="utf-8")), str(path))
        except (OSError, ValueError) as e:
            raise InstallerError(f"cannot read target data {path}: {e}") from None

    # ---------------------------------------------------------------- validation
    def validate(self) -> None:
        d = self.data
        err = []
        if d.get("format") != 1:
            err.append("format must be 1")
        prefixes = d.get("card_prefix_by_model", {})
        if not isinstance(prefixes, dict):
            err.append("card_prefix_by_model must be an object")
        else:
            for model, code in prefixes.items():
                if model.startswith("_"):
                    continue
                if not isinstance(model, str) or not is_platform_code(code):
                    err.append(f"card_prefix_by_model[{model!r}] is not a platform code like GX80_ or GX7M2")
        if not _is_sha(d.get("project_key", {}).get("public_key_le", "")[:64]) or \
                len(d.get("project_key", {}).get("public_key_le", "")) != 128:
            err.append("project_key.public_key_le must be 128 hex chars")
        seen = set()
        for fw in d.get("firmware", []):
            vid = fw.get("id", "?")
            vw = h(fw["version_word"])
            if vw in seen:
                err.append(f"{vid}: duplicate version word")
            seen.add(vw)
            for name, p in fw.get("packages", {}).items():
                if not _is_sha(p.get("sha256")):
                    err.append(f"{vid}/{name}: bad sha256")
                if p.get("result_state") not in ("stock", "keyed", "installed"):
                    err.append(f"{vid}/{name}: bad result_state")
            op = fw.get("official_package", {})
            onames = op.get("names")
            if onames is not None:
                if (not isinstance(onames, list) or not onames
                        or not all(isinstance(n, str) and n.upper().endswith(".BIN") for n in onames)):
                    err.append(f"{vid}: official_package.names must be a non-empty list of .bin names")
                elif op.get("name") not in onames:
                    err.append(f"{vid}: official_package.name must be one of official_package.names")
            for rname, r in fw.get("routes", {}).items():
                for p in r["packages"]:
                    if p not in fw.get("packages", {}):
                        err.append(f"{vid}: route {rname} names unknown package {p}")
            if fw.get("default_route") not in fw.get("routes", {}):
                err.append(f"{vid}: default_route missing")
            for bname, b in fw.get("blocks", {}).items():
                if bname.startswith("_"):
                    continue
                for k, v in b.items():
                    if k not in ("addr", "len") and not _is_sha(v):
                        err.append(f"{vid}: block {bname}.{k} is not a sha256")
            for a, v in fw.get("samples", {}).items():
                if not a.startswith("_") and not _is_sha(v):
                    err.append(f"{vid}: sample {a} is not a sha256")
        for u in d.get("known_unsupported", []):
            if h(u["version_word"]) in seen:
                err.append(f"version {u['version_word']} is both supported and unsupported")
        if err:
            raise InstallerError("target data is invalid:\n  " + "\n  ".join(err))

    # ---------------------------------------------------------------- lookups
    @property
    def usb(self) -> tuple[int, int]:
        return h(self.data["usb"]["vid"]), h(self.data["usb"]["pid"])

    @property
    def version_word_addr(self) -> int:
        return h(self.data["version_word_addr"])

    @property
    def public_key_le(self) -> str:
        return self.data["project_key"]["public_key_le"]

    @property
    def key_path(self) -> str:
        return self.data["project_key"]["path"]

    def profile(self, version_word: int) -> Optional[dict]:
        for fw in self.data["firmware"]:
            if h(fw["version_word"]) == version_word:
                return fw
        return None

    def profile_by_id(self, fid: str) -> dict:
        for fw in self.data["firmware"]:
            if fw["id"] == fid:
                return fw
        raise InstallerError(f"no firmware profile {fid!r} in {self.source}")

    def card_prefix(self, model: str) -> Optional[str]:
        """The platform code to expect for a model, when the camera's own EEPROM could not be read:
        DMC-GX80 -> GX80_, DMC-GX7MK2 -> GX7M2. None for a model whose code has never been observed (the
        GX85 keeps the tested GX80 name in that case)."""
        code = self.data.get("card_prefix_by_model", {}).get(model)
        return code if is_platform_code(code) else None

    def unsupported(self, version_word: int) -> Optional[dict]:
        for u in self.data.get("known_unsupported", []):
            if h(u["version_word"]) == version_word:
                return u
        return None


# -------------------------------------------------------------------- facts and decision

@dataclass
class CameraFacts:
    """Everything the read-only check collects. Values are raw; None = not read."""
    usb_strings: dict = field(default_factory=dict)
    version_word: Optional[int] = None
    identity: Optional[bytes] = None              # words read from the settings area, little-endian bytes
    platform_code: Optional[str] = None           # "GX80_" / "GX7M2", from settings-area offset 0x9F30
    init_state: Optional[int] = None
    area_code: Optional[int] = None
    region_gate: Optional[int] = None
    pal_latch: Optional[int] = None
    hw_latch: Optional[int] = None
    battery_code: Optional[int] = None
    blocks: dict = field(default_factory=dict)    # name -> sha256 of the RAM block
    samples: dict = field(default_factory=dict)   # hex addr -> sha256
    loader_status: Optional[tuple] = None         # open_rc, bytes_read, ret, tries, cell
    payload_head: Optional[bytes] = None


@dataclass
class Decision:
    supported: bool
    state: str                 # stock | keyed | installed | unknown | n/a
    exit_code: int
    reasons: list = field(default_factory=list)   # why refused / problems (plain language)
    notes: list = field(default_factory=list)     # informational lines
    profile: Optional[dict] = None
    battery_ok: bool = False
    loader_ok: Optional[bool] = None
    region_released: Optional[bool] = None        # initial-settings state 0, as on the owner's camera
    unrestricted: Optional[bool] = None           # state 0 and PAL latch 0 (owner's effective video state)
    area_tested: Optional[bool] = None
    area_name: str = "?"
    model: str = "?"
    platform_code: str = ""                        # SD update file prefix this body expects ("GX7M2")

    def summary(self) -> str:
        return ("SUPPORTED" if self.supported else "NOT SUPPORTED") + f", state: {self.state}"


def parse_identity(raw: bytes) -> tuple[str, str]:
    """Identity block: 'Panasonic' padded to 32 bytes, then the model name (GX80_MOD_STATUS.md step 2, word 0x5EA0)."""
    man = raw[:32].split(b"\0")[0].decode("ascii", "replace")
    model = raw[32:].split(b"\0")[0].decode("ascii", "replace")
    return man, model


def parse_platform_code(raw: bytes) -> Optional[str]:
    """The body's platform code from settings-area offset 0x9F30, NUL padded: the bytes are 'GX80_' on an
    international body and 'GX7M2' on a Japanese GX7 Mark II. None when they are not a plausible code."""
    if not raw:
        return None
    code = raw.split(b"\0")[0].decode("ascii", "replace").strip().upper()
    return code if is_platform_code(code) else None


def area_info(profile: dict, code: int) -> Optional[dict]:
    for k, v in profile["areas"]["known"].items():
        if h(k) == code:
            return dict(v, tested=k in profile["areas"]["tested"] or any(h(x) == code for x in profile["areas"]["tested"]))
    return None


def classify_state(profile: dict, facts: CameraFacts) -> str:
    b = profile["blocks"]
    key, hook, ldr = facts.blocks.get("key"), facts.blocks.get("hook"), facts.blocks.get("ldr")
    if key == b["key"]["official"] and hook == b["hook"]["official"] and ldr == b["ldr"]["official"]:
        return "stock"
    if key == b["key"]["custom"] and hook == b["hook"]["official"] and ldr == b["ldr"]["official"]:
        return "keyed"
    if key == b["key"]["custom"] and hook == b["hook"]["loader"] and ldr == b["ldr"]["loader"]:
        return "installed"
    return "unknown"


def check_loader_status(profile: dict, facts: CameraFacts) -> Optional[bool]:
    """True if the loader ran the project's test payload exactly as after the owner's third flash."""
    if facts.loader_status is None:
        return None
    e = profile["test_payload"]["expect"]
    open_rc, nread, ret, tries, cell = facts.loader_status
    return (open_rc == e["open_rc"] and nread == e["bytes_read"] and ret == h(e["ret"])
            and tries >= e["min_tries"] and cell == h(e["cell"]))


UNKNOWN_VERSION = ("This camera has firmware version word 0x{v:04x}, which the installer does not know. "
                   "Fix: update the camera to Panasonic's official firmware 1.3 the normal way (Panasonic support "
                   "site, MENU > Setup > Version Disp. shows the version), then start the installer again.")


def decide(t: Targets, facts: CameraFacts) -> Decision:
    if facts.version_word is None:
        return Decision(False, "n/a", EXIT_REFUSED, ["The camera's firmware version could not be read."])
    prof = t.profile(facts.version_word)
    if prof is None:
        u = t.unsupported(facts.version_word)
        return Decision(False, "n/a", EXIT_REFUSED, [u["message"] if u else UNKNOWN_VERSION.format(v=facts.version_word)])
    d = Decision(True, "unknown", EXIT_OK, profile=prof)
    d.notes.append(f"firmware {prof['label']} (version word 0x{facts.version_word:04x})")
    model_problem = False

    ident = prof["identity"]
    if facts.identity is None:
        d.reasons.append("The camera model could not be read.")
        model_problem = True
    else:
        man, model = parse_identity(facts.identity)
        d.model = model
        d.notes.append(f"model: {man} {model}")
        # The camera's own EEPROM is authoritative; the model map is only used when it could not be read.
        d.platform_code = facts.platform_code or t.card_prefix(model) or ""
        if man != ident["manufacturer"] or model not in ident["models"]:
            d.reasons.append(f"This camera reports itself as '{man} {model}'. Only the Panasonic DMC-GX80 / "
                             "DMC-GX85 / DMC-GX7MK2 is supported.")
            model_problem = True

    if facts.area_code is None:
        d.reasons.append("The camera's region code could not be read.")
        model_problem = True
    else:
        a = area_info(prof, facts.area_code)
        if a is None:
            d.reasons.append(f"The camera's region code 0x{facts.area_code:03x} is not one the firmware names. "
                             "The installer cannot identify this camera and will not touch it.")
            model_problem = True
        else:
            d.area_name, d.area_tested = a["name"], a["tested"]
            d.notes.append(f"region: {a['name']} (code 0x{facts.area_code:03x}, sold as {a['model']})"
                           + ("" if a["tested"] else " - not tested yet with this installer"))

    if facts.init_state is not None:
        d.region_released = facts.init_state == prof["unrestricted"]["init_state"]
        d.notes.append(f"initial-settings state {facts.init_state} "
                       "(0 = regional rules off, like the developer's camera; 1 = retail; 2 = service mode)")
    if facts.pal_latch is not None and facts.init_state is not None:
        d.unrestricted = d.region_released and facts.pal_latch == prof["unrestricted"]["pal_latch"]
    if facts.hw_latch is not None:
        d.notes.append(f"hardware recording-limit latch: {facts.hw_latch} "
                       "(0 = firmware applies the 29:59 limit, as on the developer's camera; NOVA lifts it)")

    bad = [a for a, want in prof["samples"].items() if not a.startswith("_") and facts.samples.get(a) != want]
    if bad:
        d.reasons.append(f"{len(bad)} parts of the camera's firmware differ from Panasonic's official "
                         f"{prof['label']}. Fix: take the card out, take the battery out for 10 seconds, put it back, "
                         "and try again. If it still happens, this camera has modified firmware that the installer "
                         "does not know.")
    if facts.blocks.get("version") != prof["blocks"]["version"]["official"]:
        d.reasons.append("The firmware version area differs from Panasonic's official firmware.")

    d.state = classify_state(prof, facts)
    if d.state == "unknown":
        d.reasons.append("The camera's firmware has been changed in a way the installer does not know. "
                         "It will not touch it.")
    d.loader_ok = check_loader_status(prof, facts) if d.state == "installed" else None

    bat = prof["battery"]
    if facts.battery_code is not None:
        d.battery_ok = facts.battery_code in bat["ok_codes"]
        d.notes.append(f"battery: {bat['meaning'].get(str(facts.battery_code), 'unknown')}")

    if d.reasons:
        d.supported = False
        d.exit_code = EXIT_REFUSED if model_problem else EXIT_VERIFY
    return d
