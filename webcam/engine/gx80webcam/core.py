# SPDX-License-Identifier: GPL-2.0-only
"""Non-GUI core of GX80 Webcam: engine thread, outputs, preview conversion. Testable headless.

Data path (worker threads, never the Tk thread):
    gx80cam source --(Frame jpeg)--> Engine worker --latest frame--> OutputPump thread --> outputs
                                           \\--> latest JPEG kept for the GUI preview (decoded by the GUI at ~12 fps)
The pump only ever holds the newest frame, so a slow output (e.g. JPEG->YUYV at 1080p) drops frames instead of
slowing the USB reader.
"""
from __future__ import annotations

import io
import queue
import sys
import threading
import time
from dataclasses import dataclass

from . import checks, helptext, paths

gx80cam = paths.import_engine()


# ------------------------------------------------------------------------------------------- resolutions
def resolutions() -> list[str]:
    """Menu entries, in the engine's order (gx80cam.USB_SIZES)."""
    return list(gx80cam.USB_SIZES)


def default_resolution() -> str:
    return gx80cam.USB_SIZE_DEFAULT


def parse_res(res: str) -> tuple[int, int]:
    w, h = res.lower().split("x")
    return int(w), int(h)


def engine_args(res: str, test: bool = False, fps: float = 30, hud: bool = True):
    """gx80cam options object for the given resolution (test=True: synthetic TestSource of that size).
    hud=True: the camera HUD follows NOVA's experimental menu option (Off by default); False: never."""
    if test:
        w, h = parse_res(res)
        argv = ["--source", "test", "--width", str(w), "--height", str(h), "--fps", str(fps)]
    else:
        argv = ["--source", "usb", "--start", "mjpeg", "--res", res, "--stop-on-exit", "--hud", "camera" if hud else "off"]
    return gx80cam.build_parser().parse_args(argv)


# ------------------------------------------------------------------------------------------- sources
def _close_libusb(u) -> None:
    """Release a LibUsb left behind by a UsbSource whose __init__ failed (gx80cam does not clean up then)."""
    if u is None:
        return
    try:
        if getattr(u, "h", None) and not hasattr(u, "iface"):     # opened but claim failed: close handle only
            u.L.libusb_close(u.h)
            u.h = None
        u.close()
    except Exception:
        pass


def open_source(args):
    """Like gx80cam.make_source, but a failing USB start does not leak the open libusb handle (which would make
    the next Start fail with 'claim_interface'), so that a second Start works in the same process."""
    if args.source != "usb":
        return gx80cam.make_source(args)
    paths.install_usbshim()
    src = gx80cam.UsbSource.__new__(gx80cam.UsbSource)
    try:
        src.__init__(args)
    except BaseException:
        _close_libusb(getattr(src, "u", None))
        raise
    return src


class Interrupted(Exception):
    pass


def make_interruptible(src, stop: threading.Event) -> None:
    """gx80cam's Ring.frames() loops internally while no new frame arrives, so a stop request could wait forever.
    Wrap the ring's header read (called on every poll) to raise once when stop is set; close() then works normally."""
    ring = getattr(src, "ring", None)
    if ring is None:
        return
    orig = ring.hdr
    state = {"armed": True}

    def hdr():
        if state["armed"] and stop.is_set():
            state["armed"] = False
            raise Interrupted()
        return orig()
    ring.hdr = hdr


# ------------------------------------------------------------------------------------------- outputs
class Output:
    name = "output"
    label = ""

    def write(self, fr):
        raise NotImplementedError

    def close(self):
        pass


class V4L2Output(Output):
    name = "v4l2"

    def __init__(self, dev: str, w: int, h: int):
        self.sink = gx80cam.V4L2Sink(dev, w, h, mjpeg=False)
        self.label = "virtual webcam %s" % dev

    def write(self, fr):
        self.sink.write(fr)

    def close(self):
        self.sink.close()


_SIMPLEJPEG = None


def _get_simplejpeg():
    global _SIMPLEJPEG
    if _SIMPLEJPEG is None:
        try:
            import simplejpeg
            _SIMPLEJPEG = simplejpeg
        except ImportError:
            _SIMPLEJPEG = False
    return _SIMPLEJPEG or None


def jpeg_to_rgb(data: bytes, w: int, h: int):
    """JPEG -> h x w x 3 uint8 numpy array (for pyvirtualcam)."""
    sj = _get_simplejpeg()
    if sj is not None:
        arr = sj.decode_jpeg(data, colorspace="RGB", fastdct=True, fastupsample=True)
        if arr.shape[1] == w and arr.shape[0] == h:
            return arr
    import numpy as np
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.draft("RGB", (w, h))
    im = im.convert("RGB")
    if im.size != (w, h):
        im = im.resize((w, h), Image.BILINEAR)
    return np.asarray(im)


class VirtualCamOutput(Output):
    """pyvirtualcam -> OBS Virtual Camera (Windows, macOS with OBS 30+ and pyvirtualcam >= 0.14)."""
    name = "pyvirtualcam"

    def __init__(self, w: int, h: int, fps: float = 30, backend: str | None = None, module=None):
        pvc = module or checks.pyvirtualcam_module()
        if pvc is None:
            raise RuntimeError("pyvirtualcam is not installed")
        if backend is None and sys.platform in ("win32", "darwin"):
            backend = "obs"
        self.w, self.h = w, h
        self.cam = pvc.Camera(width=w, height=h, fps=fps, fmt=pvc.PixelFormat.RGB, backend=backend)
        self.label = "camera '%s'" % getattr(self.cam, "device", "OBS Virtual Camera")

    def write(self, fr):
        if fr.fmt != "jpeg":
            raise ValueError("unexpected frame format %s" % fr.fmt)
        self.cam.send(jpeg_to_rgb(fr.data, self.w, self.h))

    def close(self):
        self.cam.close()


class HttpOutput(Output):
    name = "http"

    def __init__(self, port: int = helptext.STREAM_PORT, tries: int = 10):
        last = None
        for p in range(port, port + tries):
            try:
                self.sink = gx80cam.HttpMjpegSink(p, helptext.STREAM_HOST)
                self.port = self.sink.srv.server_address[1]
                self.url = helptext.stream_url(self.port)
                self.label = "stream %s, OBS Browser source with sound %sobs" % (self.url, self.url)
                return
            except OSError as e:
                last = e
        raise OSError("no free port in %d..%d: %s" % (port, port + tries - 1, last))

    def write(self, fr):
        self.sink.write(fr)

    def close(self):
        self.sink.close()
        self.sink.srv.server_close()


@dataclass
class OutputPlan:
    """Which outputs to open once the first frame's size is known."""
    primary: str | None              # 'v4l2' | 'pyvirtualcam' | None
    device: str | None = None        # v4l2 device
    http: bool = True
    http_port: int = helptext.STREAM_PORT
    why_no_primary: str = ""         # shown to the user when primary is None


def plan_outputs(platform: str | None = None, loopback=None, pvc=None, want_virtual: bool = True) -> OutputPlan:
    osn = helptext.os_name(platform)
    if not want_virtual:
        return OutputPlan(None, why_no_primary="virtual camera switched off")
    if osn == "linux":
        lb = loopback if loopback is not None else checks.find_loopback()
        if lb.device and lb.writable:
            return OutputPlan("v4l2", lb.device)
        if lb.device:
            return OutputPlan(None, why_no_primary="no write permission for %s (add yourself to the 'video' group: "
                                                   "sudo usermod -aG video $USER, then log in again)" % lb.device)
        return OutputPlan(None, why_no_primary="v4l2loopback not set up (see Set up)")
    mod = pvc if pvc is not None else checks.pyvirtualcam_module()
    if mod is not None:
        return OutputPlan("pyvirtualcam")
    return OutputPlan(None, why_no_primary="pyvirtualcam not installed: use the OBS route (see Set up)")


def open_outputs(plan: OutputPlan, w: int, h: int, fps: float = 30, factories=None):
    """-> (list of outputs, list of warning strings). A failing output is skipped with a warning."""
    f = {"v4l2": lambda: V4L2Output(plan.device, w, h),
         "pyvirtualcam": lambda: VirtualCamOutput(w, h, fps),
         "http": lambda: HttpOutput(plan.http_port)}
    f.update(factories or {})
    outs, warns = [], []
    if plan.primary:
        try:
            outs.append(f[plan.primary]())
        except Exception as e:
            warns.append(primary_failure_text(plan.primary, e))
    elif plan.why_no_primary:
        warns.append("No virtual camera: " + plan.why_no_primary)
    if plan.http:
        try:
            outs.append(f["http"]())
        except Exception as e:
            warns.append("Stream server not started: %s" % e)
    return outs, warns


def primary_failure_text(kind: str, e: Exception) -> str:
    if kind == "pyvirtualcam":
        return ("OBS Virtual Camera not available (%s). Install OBS Studio, start and stop its virtual camera once, "
                "and make sure OBS is not running its virtual camera now. See Set up." % e)
    if kind == "v4l2":
        return ("Cannot use the virtual webcam (%s). If an app is using it at another size, close that app and "
                "press Start again." % e)
    return "%s failed: %s" % (kind, e)


class OutputPump:
    """Own thread; writes the newest frame to all outputs, dropping older ones if the outputs are slow."""

    def __init__(self, outputs, on_warn=None):
        self.outputs = list(outputs)
        self.on_warn = on_warn or (lambda s: None)
        self.cond = threading.Condition()
        self.frame, self.done = None, False
        self.written = self.dropped = 0
        self.t = threading.Thread(target=self._run, name="gx80-output", daemon=True)
        self.t.start()

    def put(self, fr):
        with self.cond:
            if self.frame is not None:
                self.dropped += 1
            self.frame = fr
            self.cond.notify()

    def _run(self):
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.frame is not None or self.done)
                if self.done:
                    return
                fr, self.frame = self.frame, None
            for o in list(self.outputs):
                try:
                    o.write(fr)
                except Exception as e:
                    self.outputs.remove(o)
                    self.on_warn("%s stopped: %s" % (o.label or o.name, e))
                    try:
                        o.close()
                    except Exception:
                        pass
            self.written += 1

    def close(self, timeout: float = 3.0):
        with self.cond:
            self.done = True
            self.cond.notify()
        self.t.join(timeout)
        for o in self.outputs:
            try:
                o.close()
            except Exception:
                pass
        self.outputs = []


# ------------------------------------------------------------------------------------------- engine
class Engine:
    """Runs one capture session in a worker thread. Events go to `events` (a queue.Queue) as (kind, payload):
        ('status', str)  ('started', {'outputs': [...], 'url': str|None})  ('warn', str)
        ('error', helptext.Problem)  ('stopped', None)
    """

    def __init__(self, res: str, test: bool = False, plan: OutputPlan | None = None, events=None,
                 opener=None, factories=None, fps: float = 30, hud: bool = True):
        self.res, self.test, self.fps, self.hud = res, test, fps, hud
        self.plan = plan if plan is not None else plan_outputs()
        self.events = events if events is not None else queue.Queue()
        self.opener = opener or open_source
        self.factories = factories
        self.stop_evt = threading.Event()
        self.frame_evt = threading.Event()
        self.lock = threading.Lock()
        self.latest = None                    # newest Frame (for the preview)
        self.frames, self.fps_now, self.size, self.url = 0, 0.0, None, None
        self.out_written = 0
        self.thread = None
        self.src = None

    # -- control (any thread)
    def start(self):
        self.thread = threading.Thread(target=self._run, name="gx80-engine", daemon=True)
        self.thread.start()

    def stop(self, timeout: float = 5.0) -> bool:
        """Ask the worker to stop and wait; returns True when it has finished (camera stream stopped)."""
        self.stop_evt.set()
        if self.thread is not None:
            self.thread.join(timeout)
            return not self.thread.is_alive()
        return True

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def snapshot(self):
        with self.lock:
            return self.latest, self.frames, self.fps_now, self.size

    # -- worker
    def _emit(self, kind, payload=None):
        self.events.put((kind, payload))

    def _run(self):
        args = engine_args(self.res, self.test, self.fps, self.hud)
        self._emit("status", "Starting the camera stream (%s)..." % self.res)
        try:
            src = self.opener(args)
        except (SystemExit, Exception) as e:
            self._emit("error", self._explain(e, False))
            self._emit("stopped")
            return
        self.src = src
        if getattr(src, "note", ""):           # e.g. HD fell back to 640x480, or HDMI in use (gx80cam.UsbSource)
            self._emit("warn", src.note)
        make_interruptible(src, self.stop_evt)
        pump = None
        t_win, n_win = time.time(), 0
        try:
            for fr in src:
                if self.stop_evt.is_set():
                    break
                if pump is None:
                    w, h = fr.w, fr.h
                    if fr.fmt == "jpeg" and not w:
                        w, h = gx80cam.jpeg_dims(fr.data) or parse_res(self.res)
                    outs, warns = open_outputs(self.plan, w, h, self.fps, self.factories)
                    for s in warns:
                        self._emit("warn", s)
                    self.url = next((o.url for o in outs if isinstance(o, HttpOutput)), None)
                    pump = OutputPump(outs, on_warn=lambda s: self._emit("warn", s))
                    self._emit("started", {"outputs": [o.label or o.name for o in outs], "url": self.url})
                pump.put(fr)
                n_win += 1
                now = time.time()
                with self.lock:
                    self.latest = fr
                    self.frames += 1
                    self.size = (fr.w, fr.h)
                    if now - t_win >= 1.0:
                        self.fps_now = n_win / (now - t_win)
                        t_win, n_win = now, 0
                self.frame_evt.set()
        except Interrupted:
            pass
        except (SystemExit, Exception) as e:
            if not self.stop_evt.is_set():
                self._emit("error", self._explain(e, True))
        finally:
            self.frame_evt.set()
            try:
                src.close()                    # stops the camera-side stream (--stop-on-exit)
            except Exception as e:
                self._emit("warn", "Stopping the camera stream failed: %s" % e)
            if pump is not None:
                self.out_written = pump.written
                pump.close()
            self._emit("stopped")

    def _explain(self, e, during):
        usb_state = checks.usb_status()[0] if not self.test else "unknown"
        return helptext.explain(e, self.res, None, usb_state=usb_state, during_stream=during)   # b25: 1080p only, no retry offer


# ------------------------------------------------------------------------------------------- preview
def preview_image(fr_or_jpeg, max_w: int = 480, max_h: int = 360):
    """Frame (jpeg/yuyv) or JPEG bytes -> small PIL RGB image fitting max_w x max_h (aspect kept). JPEG is
    decoded at reduced scale (draft), so this is cheap even for 1920x1080."""
    from PIL import Image
    if isinstance(fr_or_jpeg, (bytes, bytearray)):
        fmt, data, w, h = "jpeg", bytes(fr_or_jpeg), 0, 0
    else:
        fmt, data, w, h = fr_or_jpeg.fmt, fr_or_jpeg.data, fr_or_jpeg.w, fr_or_jpeg.h
    if fmt == "jpeg":
        im = Image.open(io.BytesIO(data))
        im.draft("RGB", (max_w, max_h))
        im = im.convert("RGB")
    elif fmt == "yuyv":
        im = Image.open(io.BytesIO(gx80cam.yuyv_to_jpeg(data, w, h, 80))).convert("RGB")
    else:
        raise ValueError("no preview for format %s" % fmt)
    im.thumbnail((max_w, max_h), Image.BILINEAR)
    return im
