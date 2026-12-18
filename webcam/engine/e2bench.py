"""e2bench.py -- read-only USB transport check (CBW E2 bulk read) with the app's bundled libusb, for Windows/macOS.

Runs `gx80cam.py --source usb --bench BYTES` after installing the libusb shim the app uses (plain gx80cam.py looks for
the Linux library name). Reads BYTES from 0x800000 at several chunk sizes and prints MB/s; writes nothing.

    python webcam/engine/e2bench.py [BYTES]      (default 0x100000)
"""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gx80webcam import usbshim  # noqa: E402

usbshim.install()
sys.argv = ["gx80cam", "--source", "usb", "--bench", sys.argv[1] if len(sys.argv) > 1 else "0x100000"]
runpy.run_path(os.path.join(HERE, "gx80cam.py"), run_name="__main__")
