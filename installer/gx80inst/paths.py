"""Where things are. The installer lives in <repo>/dist/installer; the project scripts in <repo>/."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

INSTALLER_DIR = Path(__file__).resolve().parent.parent
DIST_DIR = INSTALLER_DIR.parent


def repo_root() -> Path:
    """Where the project files (scripts, key, loader, firmware packages) are. Development checkout: the repository
    root two levels up. Downloaded installer: the `project` folder inside the app's engine folder."""
    env = os.environ.get("GX80_REPO")
    if env:
        return Path(env).resolve()
    bundled = INSTALLER_DIR / "project"
    return bundled if bundled.is_dir() else DIST_DIR.parent


def data_dir() -> Optional[Path]:
    """Per-user writable folder, set by the app (GX80_DATADIR) when it is installed somewhere that may be read-only
    (Program Files, an .app bundle). Logs, calibration copies, saved progress and the packages built from Panasonic's
    file go here. None in a development checkout, where the project folders are used as before."""
    env = os.environ.get("GX80_DATADIR")
    return Path(env) if env else None


def packages_root() -> Path:
    """Where the project firmware packages (built from Panasonic's file) are stored."""
    d = data_dir()
    return d / "packages" if d else repo_root()


def targets_file() -> Path:
    env = os.environ.get("GX80_TARGETS")
    return Path(env) if env else INSTALLER_DIR / "data" / "targets.json"


def work_dir() -> Path:
    """Large temporary files (rebuild self-test). Never /tmp: <repo>/tmp/dist_work by default."""
    env = os.environ.get("GX80_WORKDIR")
    if env:
        return Path(env)
    d = data_dir()
    return d / "work" if d else repo_root() / "tmp" / "dist_work"


def log_dir() -> Path:
    env = os.environ.get("GX80_LOGDIR")
    if env:
        return Path(env)
    d = data_dir()
    return d / "logs" if d else INSTALLER_DIR / "logs"


def backup_dir() -> Path:
    env = os.environ.get("GX80_BACKUPDIR")
    if env:
        return Path(env)
    d = data_dir()
    return d / "backups" if d else INSTALLER_DIR / "backups"


# Existing project scripts that the installer wraps (never modified by the installer).
SCRIPTS = {
    "probe": "gx80_usb_probe.py",        # LibUSB transport, 0x5c block read, 0x38 word read
    "ramread": "gx80_ram_patch.py",      # read(usb, linked_addr, n)
    "pubkey": "gx80_pubkey_patch.py",    # --inspect / --apply / --restore (RAM only)
    "backup": "gx80_backup_area.py",     # read-only area backup (opcode 0x38)
    "sign": "gx80_sign.py",              # offline signing / verification with the project key
}
# Offline package rebuild (decrypt, patch, re-encrypt, CRC) is done in-process and cross-platform by
# gx80inst.rebuild + gx80inst.aes5, so gx80_rebuild.py and the Linux AES-5 binary are no longer wrapped.


def script(name: str) -> Path:
    return repo_root() / SCRIPTS[name]


def _nova_zip_firmwares(zip_path: Path) -> list:
    """The camera firmware labels a NOVA release zip is built for, from its manifest. [] if it cannot be read."""
    import json
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            fw = json.loads(z.read("NOVA-MANIFEST.json").decode("utf-8")).get("firmware", "1.2")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return []
    return [str(x) for x in fw] if isinstance(fw, list) else [str(fw)]


def bundled_nova(label: str = None):
    """The NOVA release shipped with the installer (data/nova/NOVA-<version>.zip; GX80_NOVA_ZIP overrides). The final
    card step installs it when no --nova is given. One release serves firmware 1.2 and 1.3 (GX80 card dispatcher);
    the G80 has its own release. When `label` is given (the camera's firmware label), only a release whose manifest
    lists that firmware is returned, so a GX80 zip is never offered to a G80 or the other way round."""
    env = os.environ.get("GX80_NOVA_ZIP")
    if env:
        return Path(env) if Path(env).is_file() else None
    d = INSTALLER_DIR / "data" / "nova"
    zips = sorted(d.glob("NOVA-*.zip")) if d.is_dir() else []
    if label is not None:
        zips = [z for z in zips if label in _nova_zip_firmwares(z)]
    if not zips:
        return None
    return zips[-1] if len(zips) == 1 else max(zips, key=lambda p: p.stat().st_mtime)
