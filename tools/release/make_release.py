#!/usr/bin/env python3
"""make_release.py - MAINTAINER tool: package a NOVA build as a release archive.

Usage
  python make_release.py BUILD_DIR [BUILD_DIR ...] --version 0.9.0 [--out DIR]
                         [--api-level N] [--build-date YYYY-MM-DDTHH:MM:SSZ]
                         [--include-luts] [--extra FILE ...]

Each BUILD_DIR is searched (top level only, in the order given) for the files of a
NOVA build.  The result is  <out>/NOVA-<version>.zip  plus  <out>/NOVA-<version>.zip.sha256.

Archive layout = card layout.  Every entry sits exactly where it must sit on the SD card
root, so a user can simply unpack the archive onto the card:

  GX80LDR.BIN          card dispatcher (card layout: CARD=1 build, with NOVA12.BIN + NOVA13.BIN),
                       or the NOVA payload (legacy: built as GX80LDR_nova.BIN, renamed here)
  NOVA12.BIN           NOVA for firmware 1.2 (card layout)
  NOVA13.BIN           NOVA for firmware 1.3 (card layout)
  NOVALUTS.BIN         LUT pack
  THEME2UI.BIN         menu theme data
  THEMEDCW.BIN         menu theme data
  NOVALANG.BIN         translations (optional, only if present in the build)
  LUTS/*.CUB           sample LUTs (only with --include-luts; never overwrite user files)
  NOVA-MANIFEST.json   version, build date, loader API level, size + SHA-256 per file
  README.txt           short plain-text instructions

Determinism: entries are sorted, timestamps and permissions are fixed, the build date
comes from --build-date, else SOURCE_DATE_EPOCH, else the newest input file mtime.
The same inputs therefore always give a zip with the same SHA-256.

Standard library only.  Exit codes: 0 ok, 1 packaging error, 2 usage error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path

MANIFEST_NAME = "NOVA-MANIFEST.json"
README_NAME = "README.txt"
MANIFEST_FORMAT = 1
DEFAULT_API_LEVEL = 1
ZIP_DATE_TIME = (2020, 1, 1, 0, 0, 0)   # fixed timestamp for every zip entry
ZIP_FILE_MODE = 0o100644                 # regular file, rw-r--r--

# Card-dispatcher layout (mod: CARD=1 ./build.sh -> out/card_<build>/): GX80LDR.BIN is the small dispatcher that
# starts NOVA12.BIN on firmware 1.2 and NOVA13.BIN on firmware 1.3. One release then serves both firmware versions.
DISPATCHER_FILES = [
    ("GX80LDR.BIN", ["GX80LDR.BIN"], True),
    ("NOVA12.BIN", ["NOVA12.BIN"], True),
    ("NOVA13.BIN", ["NOVA13.BIN"], True),
]
DISPATCHER_FIRMWARE = ["1.2", "1.3"]
DISPATCHER_MAX = 2048          # the dispatcher must fit 2 KiB (fwdisp.ld)

# (card name, accepted source names in build dir, required?) -- legacy single-payload layout (firmware 1.2 only)
CARD_FILES = [
    ("GX80LDR.BIN", ["GX80LDR_nova.BIN"], True),
    ("NOVALUTS.BIN", ["NOVALUTS.BIN"], True),
    ("THEME2UI.BIN", ["THEME2UI.BIN"], True),
    ("THEMEDCW.BIN", ["THEMEDCW.BIN"], True),
    ("NOVALANG.BIN", ["NOVALANG.BIN"], False),
]

# G80 dispatcher layout: the camera loads the small stage-1 GX80LDR.BIN (from GX80LDR_s1.BIN), which starts the
# separate NOVA payload NOVAG80.BIN. (The GX80's own GX80LDR_nova.BIN bundles payload+loader in one file; the G80
# keeps them apart. Putting the whole payload in GX80LDR.BIN boot-loops the G80.) Overlays are shared (CARD_FILES).
G80_FILES = [
    ("GX80LDR.BIN", ["GX80LDR_s1.BIN"], True),
    ("NOVAG80.BIN", ["NOVAG80.BIN"], True),
]

# Files that NOVA itself creates on the card. They must never be shipped in a release,
# because unpacking the archive would overwrite the user's settings.
USER_STATE_RE = re.compile(r"^(NOVA\.CFG|NOVACS\d\d\.BIN)$", re.IGNORECASE)

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
NAME_83_RE = re.compile(r"^[A-Z0-9_~!#$%&'()@^{}-]{1,8}(\.[A-Z0-9_~!#$%&'()@^{}-]{1,3})?$")


class ReleaseError(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_83(name: str) -> bool:
    return bool(NAME_83_RE.match(name))


def check_version(version: str) -> str:
    if not SEMVER_RE.match(version):
        raise ReleaseError(f"version {version!r} is not a semantic version (e.g. 0.9.0 or 0.9.0-dev)")
    return version


def find_source(build_dirs: list[Path], names: list[str]) -> list[Path]:
    """All top-level files in build_dirs matching one of names, in search order."""
    hits = []
    for d in build_dirs:
        for n in names:
            p = d / n
            if p.is_file():
                hits.append(p)
    return hits


def collect(build_dirs: list[Path], include_luts: bool = False, extras: list[Path] | None = None,
            warn=print) -> dict[str, Path]:
    """Return {card path (posix): source file}."""
    for d in build_dirs:
        if not d.is_dir():
            raise ReleaseError(f"build directory not found: {d}")
    out: dict[str, Path] = {}
    g80 = bool(find_source(build_dirs, ["NOVAG80.BIN"]))
    dispatcher = bool(find_source(build_dirs, ["NOVA12.BIN", "NOVA13.BIN"]))
    if g80:
        table = G80_FILES + CARD_FILES[1:]            # stage-1 + NOVAG80 payload, then the shared overlays
    elif dispatcher:
        table = DISPATCHER_FILES + CARD_FILES[1:]
    else:
        table = CARD_FILES
    for card_name, sources, required in table:
        hits = find_source(build_dirs, sources)
        if not hits:
            if required:
                raise ReleaseError(f"required file missing: {card_name} (looked for {', '.join(sources)} "
                                   f"in {', '.join(str(d) for d in build_dirs)})")
            continue
        chosen = hits[0]
        digests = {sha256_bytes(h.read_bytes()) for h in hits}
        if len(digests) > 1:
            raise ReleaseError(f"{card_name}: different versions found in several build dirs: "
                               f"{', '.join(str(h) for h in hits)} - pass only the right one")
        out[card_name] = chosen
    if (dispatcher or g80) and out["GX80LDR.BIN"].stat().st_size > DISPATCHER_MAX:
        raise ReleaseError(f"GX80LDR.BIN is {out['GX80LDR.BIN'].stat().st_size} bytes: in a dispatcher layout "
                           f"(NOVA12.BIN/NOVA13.BIN or NOVAG80.BIN) it must be the small stage-1 loader (at most "
                           f"{DISPATCHER_MAX} bytes), not a NOVA payload")
    for extra in extras or []:
        if not extra.is_file():
            raise ReleaseError(f"extra file not found: {extra}")
        out[extra.name.upper()] = extra
    if include_luts:
        for d in build_dirs:
            luts = d / "LUTS"
            if luts.is_dir():
                for p in sorted(luts.iterdir()):
                    if p.is_file():
                        out.setdefault("LUTS/" + p.name.upper(), p)
    for card_path in out:
        base = card_path.rsplit("/", 1)[-1]
        if USER_STATE_RE.match(base):
            raise ReleaseError(f"{card_path} is a file NOVA creates itself; it must not be in a release")
        if not is_83(base):
            raise ReleaseError(f"{card_path} is not an 8.3 file name; the camera cannot read it")
        if card_path.startswith("LUTS/") and not base.endswith(".CUB"):
            raise ReleaseError(f"{card_path}: LUT files must use the .CUB extension")
    return out


def default_build_date(sources: list[Path]) -> str:
    sde = os.environ.get("SOURCE_DATE_EPOCH")
    if sde:
        ts = int(sde)
    else:
        ts = int(max(p.stat().st_mtime for p in sources))
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_build_date(s: str) -> str:
    try:
        _dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ReleaseError(f"build date {s!r} must look like 2026-11-20T21:55:00Z") from None
    return s


def readme_text(version: str, build_date: str, api_level: int, firmware: list[str] | None = None) -> str:
    fws = list(firmware) if firmware else list(DISPATCHER_FIRMWARE)
    dispatcher = set(fws) == set(DISPATCHER_FIRMWARE)
    lines = [
        f"NOVA {version}",
        f"Build date: {build_date}    Required loader API level: {api_level}",
        f"For camera firmware: {', '.join(fws)}",
        "",
        "Unofficial community modification. No warranty. Not affiliated with Panasonic.",
        "",
        "WHAT THESE FILES ARE",
        "  They make the camera run NOVA from the SD card. The camera's own firmware is",
        "  not changed. GX80LDR.BIN is the loader the camera starts NOVA from; the camera",
        "  must already be prepared for NOVA (its NOVA firmware installed).",
    ]
    if dispatcher:
        lines.append("  GX80LDR.BIN starts NOVA12.BIN on firmware 1.2 and NOVA13.BIN on firmware 1.3.")
    lines += [
        "",
        "DISABLE",
        "  Once: hold DISP while switching on.",
        "  Completely: remove the card or delete GX80LDR.BIN - the camera starts stock.",
        "  NOVA never writes to the camera's internal memory.",
        "",
        "INSTALL BY HAND (only if you did NOT use the NOVA installer app, which does this",
        "for you)",
        "  1. Copy every file in this archive EXCEPT this README and NOVA-MANIFEST.json to",
        "     the ROOT of the SD card (GX80LDR.BIN next to the DCIM folder, not in a",
        "     subfolder). Replace existing files when asked. Your NOVA.CFG and LUTS folder",
        "     are not part of this archive and stay untouched.",
        "  2. Eject the card safely, put it in the camera, switch on.",
        "  Or use the helper:  python nova_card.py install NOVA-" + version + ".zip <card>",
        "",
        "Every file's SHA-256 is listed in " + MANIFEST_NAME + ".",
        "Full guide: README.md in the NOVA project.",
        "",
    ]
    return "\r\n".join(lines)


def build_manifest(files: dict[str, bytes], version: str, build_date: str, api_level: int,
                   firmware: list[str] | None = None) -> dict:
    m = {
        "name": "NOVA",
        "format": MANIFEST_FORMAT,
        "version": version,
        "build_date": build_date,
        "loader_api_level": int(api_level),
        "files": [
            {"path": p, "size": len(files[p]), "sha256": sha256_bytes(files[p])}
            for p in sorted(files)
        ],
    }
    if firmware:
        m["firmware"] = list(firmware)                # the installer accepts this release only on these firmwares
    elif "NOVA12.BIN" in files and "NOVA13.BIN" in files:
        m["firmware"] = list(DISPATCHER_FIRMWARE)     # one release for both firmware versions (card dispatcher)
    return m


def _zinfo(name: str) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(name, date_time=ZIP_DATE_TIME)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = ZIP_FILE_MODE << 16
    zi.create_system = 3  # unix, fixed so the host OS does not change the bytes
    return zi


def write_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(entries):
            zf.writestr(_zinfo(name), entries[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def make_release(build_dirs: list[Path], version: str, out_dir: Path, api_level: int = DEFAULT_API_LEVEL,
                 build_date: str | None = None, include_luts: bool = False,
                 extras: list[Path] | None = None, firmware: list[str] | None = None) -> tuple[Path, str, dict]:
    check_version(version)
    if int(api_level) < 1:
        raise ReleaseError("--api-level must be a positive integer")
    sources = collect([Path(d) for d in build_dirs], include_luts, extras)
    data = {p: src.read_bytes() for p, src in sources.items()}
    build_date = check_build_date(build_date) if build_date else default_build_date(list(sources.values()))
    fws = firmware if firmware else (list(DISPATCHER_FIRMWARE) if ("NOVA12.BIN" in data and "NOVA13.BIN" in data)
                                     else None)
    data[README_NAME] = readme_text(version, build_date, api_level, fws).encode("utf-8")
    manifest = build_manifest(data, version, build_date, api_level, firmware)
    entries = dict(data)
    entries[MANIFEST_NAME] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    blob = write_zip(entries)
    digest = sha256_bytes(blob)
    out_dir.mkdir(parents=True, exist_ok=True)
    zpath = out_dir / f"NOVA-{version}.zip"
    zpath.write_bytes(blob)
    (out_dir / (zpath.name + ".sha256")).write_text(f"{digest}  {zpath.name}\n", encoding="ascii")
    return zpath, digest, manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Package a NOVA build as a deterministic release zip.")
    ap.add_argument("build_dirs", nargs="+", type=Path, help="build output directories, searched in order")
    ap.add_argument("--version", required=True, help="semantic version, e.g. 0.9.0 or 0.9.0-dev")
    ap.add_argument("--out", type=Path, default=Path("out"), help="output directory (default: ./out)")
    ap.add_argument("--api-level", type=int, default=DEFAULT_API_LEVEL,
                    help=f"loader/API level the payload requires (default {DEFAULT_API_LEVEL})")
    ap.add_argument("--build-date", help="UTC build date YYYY-MM-DDTHH:MM:SSZ (default: SOURCE_DATE_EPOCH "
                                          "or newest input file)")
    ap.add_argument("--include-luts", action="store_true", help="also ship BUILD_DIR/LUTS/*.CUB as samples")
    ap.add_argument("--extra", type=Path, action="append", default=[],
                    help="additional card-root file (e.g. a per-language file); repeatable")
    ap.add_argument("--firmware", action="append", default=[],
                    help="camera firmware label this release is for, e.g. \"G80 1.6\" (repeatable). The installer "
                         "accepts the release only on a matching camera. Default: 1.2/1.3 for a card-dispatcher "
                         "build, else 1.2.")
    a = ap.parse_args(argv)
    try:
        zpath, digest, manifest = make_release(a.build_dirs, a.version, a.out, a.api_level, a.build_date,
                                               a.include_luts, a.extra, a.firmware or None)
    except ReleaseError as e:
        print(f"make_release: ERROR: {e}", file=sys.stderr)
        return 1
    print(f"NOVA {manifest['version']}  build {manifest['build_date']}  loader API level "
          f"{manifest['loader_api_level']}")
    for f in manifest["files"]:
        print(f"  {f['path']:<16} {f['size']:>9}  {f['sha256']}")
    print(f"wrote {zpath}")
    print(f"SHA-256 {digest}  {zpath.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
