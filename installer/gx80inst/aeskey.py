"""Per-model AES-5 content key resolution.

The GX80 family (MC262) key is public upstream and ships built in (rebuild.KEY). Every other model (G80/MC361,
TZ90, GX7, GF7) has a copyright-sensitive key that is NEVER committed and NEVER bundled in a release: the installer
reads it from a local file the person supplies. A firmware profile opts in to this with an ``aes5`` block:

    "aes5": {
        "model": "MC361",            # UPD model code (package offset 0x0c; rebuild record parser)
        "key_file": "g80_aes5.key",  # file name the installer looks for locally (never in git)
        "search": ["installer/project/keys/g80_aes5.key", "~/.nova/g80_aes5.key"]
    }

The key file holds the 16-byte content key as 32 hex characters (whitespace/newline ignored). A profile with no
``aes5`` block uses the built-in GX80 key, exactly as before.

Nothing here reaches the network or the camera. The key, once read, stays in memory for the one build and is never
written anywhere.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from . import InstallerError, EXIT_START, EXIT_VERIFY, paths
from . import rebuild as rebuildmod


def _builtin_key(prof: dict) -> Optional[bytes]:
    """The built-in content key for this profile's model, or None if the model has no built-in key."""
    from ._modelkeys import BUILTIN_KEYS
    model = prof["aes5"]["model"].encode("ascii") if "aes5" in prof else rebuildmod.MODEL
    return BUILTIN_KEYS.get(model)


def profile_uses_builtin_key(prof: dict) -> bool:
    """True when the model's key ships with the installer (no local key file needed). GX80 family and any other
    model whose key is in _modelkeys.BUILTIN_KEYS."""
    return _builtin_key(prof) is not None


def _candidates(prof: dict) -> list[Path]:
    a = prof["aes5"]
    out: list[Path] = []
    for s in a.get("search", []):
        p = Path(s).expanduser()
        out.append(p if p.is_absolute() else paths.repo_root() / p)
    # always also look next to the project keys, by the bare file name
    out.append(paths.repo_root() / "installer" / "project" / "keys" / a["key_file"])
    # de-duplicate, keep order
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def key_file_for(prof: dict) -> Optional[Path]:
    """The local key file for this profile, or None if it uses the built-in key. Does not read it."""
    if profile_uses_builtin_key(prof):
        return None
    for p in _candidates(prof):
        if p.is_file():
            return p
    return None


def missing_key_text(prof: dict) -> str:
    a = prof["aes5"]
    where = "\n  ".join(str(p) for p in _candidates(prof))
    return (f"Your unlock code for the {prof['label']} was not found. This code is not part of NOVA and is never "
            f"in the download — the project sends it to each tester personally. Save the little file we sent you, "
            f"named '{a['key_file']}', in one of these places and start again:\n  " + where)


def _parse_key(raw: bytes, prof: dict) -> bytes:
    txt = "".join(raw.decode("ascii", "replace").split())
    try:
        key = bytes.fromhex(txt)
    except ValueError:
        raise InstallerError(f"Your unlock code file for the {prof['label']} does not look right. It should be one "
                             f"line of letters and numbers, exactly as we sent it.", EXIT_VERIFY) from None
    if len(key) != 16:
        raise InstallerError(f"Your unlock code file for the {prof['label']} is the wrong length. Please use the "
                             f"file exactly as we sent it, without changing it.", EXIT_VERIFY)
    return key


def resolve(prof: dict) -> tuple[bytes, bytes]:
    """Return (aes_key, model_code) for this profile. GX80 family -> the built-in key. Others -> the local key file.

    Raises InstallerError(EXIT_START) with a where-to-put-it message if a required key file is absent.
    """
    model = prof["aes5"]["model"].encode("ascii") if "aes5" in prof else rebuildmod.MODEL
    builtin = _builtin_key(prof)
    if builtin is not None:
        return builtin, model
    kf = key_file_for(prof)
    if kf is None:
        raise InstallerError(missing_key_text(prof), EXIT_START)
    return _parse_key(kf.read_bytes(), prof), model


def validate_against(prof: dict, official_firmware: bytes) -> bytes:
    """Confirm the resolved key actually decrypts this official file: parse its records with the profile model and
    decrypt the 'program' component, which must begin with a sane ARM image (not high-entropy). Returns the key.

    This catches a wrong key before any package is built, with a clear message instead of a silent bad package.
    """
    key, model = resolve(prof)
    try:
        recs = rebuildmod.records(official_firmware, expected_model=model)
    except Exception as e:  # noqa: BLE001 - surfaced as a friendly installer error
        raise InstallerError(f"The Panasonic file you picked does not look like the update file for the "
                             f"{prof['label']}. Please download the one for your camera and try again.",
                             EXIT_VERIFY) from None
    pr = next((r for r in recs if r["name"] == "program" and r["bytes"]), None)
    if pr is None:
        raise InstallerError(f"The Panasonic file you picked does not look like the update file for the "
                             f"{prof['label']}. Please download the one for your camera and try again.", EXIT_VERIFY)
    plain = rebuildmod._decrypt_cached(
        official_firmware[pr["file_offset"]:pr["file_offset"] + pr["bytes"]], pr["field16"], key)
    # a correct key yields clean ARM: the first 64 bytes are low-entropy (few distinct bytes, many zeros). A wrong
    # key yields ciphertext-like noise. This mirrors the PORTING.md 'decrypts clean' check.
    head = plain[:256]
    if len(set(head)) > 200 or head.count(0) < 8:
        raise InstallerError(
            f"Your unlock code does not match the Panasonic file for the {prof['label']}. Please check you are "
            f"using the unlock code we sent you for this camera, and the Panasonic file for this camera.",
            EXIT_VERIFY)
    return key
