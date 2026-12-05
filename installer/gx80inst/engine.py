"""The installer engine for the native app: the same guided installation as `wizard`, but every screen and question
goes over a pipe as JSON lines, so a native front end (the Avalonia app) can show it.

Protocol: UTF-8, one JSON object per line.

engine -> app (stdout)
  {"t":"hello","version":"..","protocol":1}
  {"t":"say","text":"..","level":"info|warn|problem"}   a message (may contain newlines). "problem" = the reason the
                          installation cannot go on; the app shows it as a red banner and as the result if it fails
  {"t":"raw","text":".."}                               tool output (details pane only)
  {"t":"title","text":".."}                             a section heading
  {"t":"step","n":3,"total":9,"title":".."}             progress through the installation ("total" may be 0 = unknown)
  {"t":"box","lines":[".."]}                            a message to be shown prominently (warnings, disclaimers)
  {"t":"progress","done":N,"total":M}                   determinate progress of a long step (none sent = busy)
  {"t":"phases","names":[..],"index":i}                 the big stages shown to the user and which one is current
  {"t":"working","headline":"..","body":".."}           the engine is busy; say what it is doing in plain words
  {"t":"facts","items":[["Camera","DMC-GX80"],..]}      what was found on the camera (shown as a summary strip)
  {"t":"prompt","id":"p3","kind":K,"text":"..", ...}    the engine waits for {"t":"reply"} with the same id
        kind "continue"  Continue / Cancel                    reply value: true
        kind "yesno"     Yes / No ("default": bool)           reply value: true | false
        kind "wait"      "Done, continue" after a physical action   reply value: ""
        kind "update"    the camera is rewriting its firmware: "finished by itself" / "something else happened"
                          reply value: "" (finished) or the text the user reports
        kind "word"      type exactly "word" to confirm ("what": what it starts)   reply value: the text typed
        kind "text"      a free answer                        reply value: the text
        kind "file"      choose a file ("hint": expected name, "url": where to get it)  reply value: the path, or "" if none
        kind "choice"    pick one of "options"                reply value: the index (0-based), or -1 for none
        kind "select"    a drop-down list with nothing preselected: "headline", "body", "options":[..], "icon",
                          "button" (disabled until an entry is chosen), "secondary" (e.g. "Refresh the list")
                          reply value: the index of the chosen entry, or "refresh" for the secondary button
        kind "screen"    a guided screen: "icon", "headline", "body", "actions":[..] (numbered), "button",
                          "secondary" (label or null), "style" normal|warn|danger (colours; danger = red button),
                          "checkbox" (label or null: the primary button stays disabled until it is ticked),
                          "lock" (true: the app must not be closed while this is shown)
                          reply value: "primary" | "secondary"
  {"t":"done","code":0,"result":"..","next":[".."],"help":[".."],"log":"path"}   the engine exits right after
app -> engine (stdin)
  {"t":"reply","id":"p3","value":..}
  {"t":"cancel"}            stop at the next safe point (never in the middle of a firmware update)
Closing stdin counts as cancel.
"""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
import traceback
from pathlib import Path

from . import EXIT_ABORTED, EXIT_OK, EXIT_START, InstallerError, __version__, i18n
from .ui import UI

PROTOCOL = 1
_STEP = re.compile(r"^Step (\d+)(?: of (\d+))?: (.*)$")
_CANCEL = object()
_PROBLEM_PREFIXES = ("STOP", "ERROR", "PROBLEM", "UNEXPECTED")


class EngineUI(UI):
    """A UI whose output and questions are JSON lines. Used from the installation thread; answers arrive from the
    reader thread through a queue."""

    def __init__(self, log_path, out=None):
        super().__init__(log_path, out=open(os.devnull, "w"))
        self._wire = out or sys.__stdout__
        self._wlock = threading.Lock()
        self._replies: "queue.Queue" = queue.Queue()
        self._pending = None            # id of the prompt being asked
        self._seq = 0
        self.cancelled = False
        self.result = ""
        self.next_steps: list = []
        self.last_problem = ""          # the last STOP / ERROR / PROBLEM line: the reason shown if the run fails
        self._progress = None           # (path, total) while a long step writes a file
        self._stop_progress = threading.Event()

    # ------------------------------------------------------------------ wire
    def send(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        with self._wlock:
            try:
                self._wire.write(line + "\n")
                self._wire.flush()
            except (OSError, ValueError):
                self.cancelled = True        # the app is gone

    def deliver(self, msg: dict) -> None:
        """Called by the reader thread for every line received from the app."""
        t = msg.get("t")
        if t == "reply":
            if msg.get("id") == self._pending:
                self._replies.put(msg.get("value"))
        elif t == "cancel":
            self.cancel()

    def cancel(self) -> None:
        self.cancelled = True
        if self._pending is not None:
            self._replies.put(_CANCEL)

    # ------------------------------------------------------------------ output
    def _emit(self, text: str, level: str) -> None:
        self.send({"t": "say", "text": text, "level": level})

    def say(self, msg: str = "") -> None:
        self.log(msg)
        raw = str(msg)
        if raw.lstrip().startswith(_PROBLEM_PREFIXES):
            self.last_problem = self._text(raw).strip()
            self._emit(self._text(raw), "problem")
        else:
            self._emit(self._text(raw), "warn" if raw.startswith("WARNING") else "info")

    def raw(self, msg: str) -> None:
        self.log(msg)
        self.send({"t": "raw", "text": str(msg)})

    def title(self, msg: str) -> None:
        self.log(msg)
        m = _STEP.match(msg)
        if m:                                    # "Step 3 of 9: <title>": the counter is ours, the title is prose
            self.send({"t": "step", "n": int(m.group(1)), "total": int(m.group(2) or 0),
                       "title": self._text(m.group(3))})
        else:
            self.send({"t": "title", "text": self._text(msg)})

    def warn(self, msg: str) -> None:
        self.log("WARNING: " + str(msg))
        self._emit(i18n.t("WARNING: ") + self._text(msg), "warn")

    def box(self, lines) -> None:
        for line in lines:
            self.log(line)
        self.send({"t": "box", "lines": [self._text(x) for x in lines]})

    def progress_file(self, path, total: int) -> None:
        self._progress = (Path(path), int(total))

    # ------------------------------------------------------------------ prompts
    def _ask_app(self, kind: str, text: str, **extra):
        if self.cancelled:
            raise InstallerError("Stopped at your request. Nothing more was done.", EXIT_ABORTED)
        self._seq += 1
        pid = f"p{self._seq}"
        self._pending = pid
        text = self._text(text)
        self.log(f"? [{kind}] {text}")
        self.send(dict({"t": "prompt", "id": pid, "kind": kind, "text": text}, **extra))
        value = self._replies.get()
        self._pending = None
        if value is _CANCEL:
            raise InstallerError("Stopped at your request. Nothing more was done.", EXIT_ABORTED)
        self.log(f"> {value!r}")
        return value

    def ask_yes(self, prompt: str, default: bool = False) -> bool:
        return bool(self._ask_app("yesno", prompt, default=default))

    def require_yes(self, prompt: str) -> None:
        if not self._ask_app("continue", prompt):
            raise InstallerError("Stopped at your request. Nothing more was done.", EXIT_ABORTED)

    def require_word(self, word: str, what: str) -> None:
        ans = str(self._ask_app("word", i18n.t("Type %s to %s.") % (word, i18n.t(what)),
                                word=word, what=i18n.t(what))).strip()
        if ans != word:
            raise InstallerError(f"Stopped: you did not type {word}. Nothing was written for this step.",
                                 EXIT_ABORTED)

    def ask_text(self, prompt: str) -> str:
        return str(self._ask_app("text", prompt) or "").strip()

    def pause(self, prompt: str = "Press Enter when done.") -> None:
        self._ask_app("wait", prompt)

    def wait(self, msg: str) -> str:
        return str(self._ask_app("wait", msg) or "")

    def wait_update(self, msg: str) -> str:
        return str(self._ask_app("update", msg) or "")

    def ask_file(self, prompt: str, hint: str = "", url: str = "") -> str:
        return str(self._ask_app("file", prompt, hint=hint, url=url) or "")

    # ------------------------------------------------------------------ guided screens (only this UI has them: the
    # installation falls back to its text prompts when `screen` is missing)
    def screen(self, key: str, headline: str, text: str = "", actions=(), icon: str = "info", button: str = "Continue",
               secondary=None, style: str = "normal", checkbox=None, lock: bool = False) -> str:
        v = self._ask_app("screen", headline, key=key, headline=self._text(headline), body=self._text(text),
                          actions=[self._text(a) for a in actions], icon=icon, button=self._text(button),
                          secondary=self._text(secondary) if secondary else None, style=style,
                          checkbox=self._text(checkbox) if checkbox else None, lock=lock)
        return "primary" if v in ("primary", True) else "secondary"

    def select(self, key: str, headline: str, options, text: str = "", icon: str = "info", button: str = "Continue",
               secondary=None):
        """Pick one entry of a drop-down list (nothing is preselected). Returns its index, or None for the secondary
        button (refresh)."""
        v = self._ask_app("select", headline, key=key, headline=self._text(headline), body=self._text(text),
                          options=[self._text(o) for o in options], icon=icon, button=self._text(button),
                          secondary=self._text(secondary) if secondary else None)
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    def working(self, headline: str, text: str = "") -> None:
        self.log(f"... {headline} {text}")
        self._progress = None
        self.send({"t": "working", "headline": self._text(headline), "body": self._text(text)})

    def phases(self, names, index: int) -> None:
        self.send({"t": "phases", "names": [self._text(n) for n in names], "index": int(index)})

    def facts(self, items) -> None:
        self.send({"t": "facts", "items": [[self._text(a), self._text(b)] for a, b in items]})

    def choose(self, prompt: str, options) -> int:
        try:
            return int(self._ask_app("choice", prompt, options=[str(o) for o in options]))
        except (TypeError, ValueError):
            return -1

    # ------------------------------------------------------------------ progress of a file being written
    def start_progress_watch(self) -> None:
        def watch():
            last = None
            while not self._stop_progress.wait(0.7):
                p = self._progress
                if not p:
                    continue
                try:
                    done = p[0].stat().st_size
                except OSError:
                    done = 0
                cur = (done, p[1])
                if cur != last:
                    self.send({"t": "progress", "done": min(done, p[1]), "total": p[1]})
                    last = cur
                if done >= p[1]:
                    self._progress = None
        threading.Thread(target=watch, daemon=True).start()


def run_engine(t, a, fn, help_screen) -> int:
    """Run `fn(t, ui, a)` (the installation) with EngineUI; a reader thread feeds the app's answers."""
    from .ui import default_log_path
    from . import paths
    # The protocol is UTF-8 whatever the console's encoding is (Windows defaults to a legacy code page, which would
    # garble "…" and accented file names), with plain "\n" line ends.
    for stream in (sys.stdin, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    wire = open(sys.__stdout__.fileno(), "w", encoding="utf-8", newline="\n", buffering=1, closefd=False)
    sys.stdout = sys.stderr            # anything printed by the project's USB code must not corrupt the protocol
    log_dir = Path(a.log_dir) if getattr(a, "log_dir", None) else paths.log_dir()
    ui = EngineUI(default_log_path(log_dir, "engine"), out=wire)
    ui.send({"t": "hello", "version": __version__, "protocol": PROTOCOL})
    ui.start_progress_watch()

    def reader():
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                ui.deliver(json.loads(line))
            except ValueError:
                ui.log("ignored malformed line from the app: " + line[:200])
        ui.cancel()                                  # stdin closed: the app is gone

    threading.Thread(target=reader, daemon=True).start()
    code = EXIT_OK
    try:
        code = fn(t, ui, a)
    except InstallerError as e:
        ui.say(f"ERROR: {i18n.t(str(e))}")
        code = e.code
    except Exception as e:                           # unexpected: keep the traceback in the log
        ui.log(traceback.format_exc())
        ui.say(f"UNEXPECTED ERROR: {e!r}. Please send the log file.")
        code = EXIT_START
    ui._stop_progress.set()
    if code == EXIT_OK:
        result = ui.result or "DONE."
    else:                                            # the precise reason beats "see the messages above"
        result = ui.last_problem or ui.result or "NOT DONE: see the details."
    help_lines = [] if code == EXIT_OK else list(help_screen.get(code, help_screen[EXIT_START]))
    ui.send({"t": "done", "code": code, "result": ui._text(result),
             "next": [ui._text(x) for x in (getattr(ui, "next_steps", []) or [])],
             "help": [ui._text(x) for x in help_lines], "log": str(ui.log_path)})
    ui.close()
    return code
