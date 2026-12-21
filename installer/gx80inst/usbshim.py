"""Help the project's ctypes/libusb code find libusb-1.0 on Windows and macOS without modifying it.

gx80_usb_probe.LibUSB loads `ctypes.util.find_library("usb-1.0") or "libusb-1.0.so.0"`. On Linux the system
library is found. On Windows/macOS the app ships the library (taken from the `libusb-package` wheel)
inside the Python package. Prefer a working system library, then try the bundled copy.
"""
from __future__ import annotations

import ctypes.util
import os
from pathlib import Path

_installed = False


def bundled_library() -> str | None:
    env = os.environ.get("GX80_LIBUSB")
    if env and Path(env).exists():
        return env
    # the app ships the library next to the engine: <engine>/libusb/libusb-1.0.{dll,dylib,so*}
    here = Path(__file__).resolve().parent.parent / "libusb"
    if here.is_dir():
        for pattern in ("libusb-1.0.dll", "libusb-1.0*.dylib", "libusb-1.0.so*"):
            found = sorted(here.glob(pattern))
            if found:
                return str(found[0])
    try:
        import libusb_package  # type: ignore
        p = libusb_package.get_library_path()
        return str(p) if p else None
    except Exception:
        return None


def _usable(path: str | None) -> bool:
    """Load the library and query its version without initializing USB or enumerating devices."""
    if not path:
        return False
    try:
        # The loader also accepts a bare SONAME returned by find_library on Linux.
        lib = ctypes.CDLL(path)
        version = lib.libusb_get_version
        version.argtypes = ()
        version.restype = ctypes.c_void_p
        return bool(version())
    except (OSError, AttributeError):
        return False


def install() -> None:
    global _installed
    if _installed:
        return
    original = ctypes.util.find_library

    def find_library(name):
        try:
            found = original(name)
        except Exception:      # e.g. Windows without PATH in the environment (seen under Wine)
            found = None
        # Both the preflight check and the transport use this lookup.
        if name not in ("usb-1.0", "libusb-1.0") or _usable(found):
            return found
        fallback = bundled_library()
        return fallback if fallback != found and _usable(fallback) else None

    ctypes.util.find_library = find_library
    _installed = True


def libusb_available() -> str | None:
    install()
    return ctypes.util.find_library("usb-1.0")
