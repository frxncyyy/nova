"""Console output, prompts and the log file. Everything shown or answered is also written to the log.

The log always gets the text as it was written in the source (English), never the translation: support reads logs
and a log that changes with the user's language cannot be searched. See `i18n.py`."""
from __future__ import annotations

import datetime as _dt
import os
import platform
import sys
import textwrap
from pathlib import Path
from typing import Callable, Optional

from . import EXIT_ABORTED, InstallerError, __version__, i18n


def _is_cjk(text: str) -> bool:
    return any("\u2e80" <= c <= "\u9fff" or "\uff00" <= c <= "\uffef" or "\u3000" <= c <= "\u303f"
               for c in text)


#: Punctuation that may not start a line in Chinese. It is glued to the character before it, so no break can fall
#: between them.
_NO_BREAK_BEFORE = "，。、；：？！）〕〉》」』】”’%,.;:?!"
#: Punctuation that may not end a line; the character after it is glued on instead.
_NO_BREAK_AFTER = "（〔〈《「『【“‘"


def _tokens(text: str) -> list:
    """Break opportunities for a line that is mostly Chinese: every Chinese character can end a line, while a run of
    Latin letters, digits and punctuation (a file name, "GX7 Mark II") must stay in one piece, and Chinese punctuation
    must not be pushed to the start of the next line."""
    raw, word = [], ""
    for ch in text:
        if _is_cjk(ch) or ch == " ":
            if word:
                raw.append(word)
                word = ""
            raw.append(ch)
        else:
            word += ch
    if word:
        raw.append(word)
    out = []
    for tok in raw:
        if tok in _NO_BREAK_BEFORE and out:
            out[-1] += tok
        elif out and out[-1] and out[-1][-1] in _NO_BREAK_AFTER:
            out[-1] += tok
        else:
            out.append(tok)
    return out


class UI:
    def __init__(self, log_path: Optional[Path] = None, input_fn: Callable[[str], str] = input,
                 out=None, width: int = 78):
        self.input_fn = input_fn
        self.out = out or sys.stdout
        self.width = width
        self.log_path = log_path
        self._log = None
        if log_path is not None:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log = open(log_path, "a", encoding="utf-8")
            self.log(f"gx80 installer {__version__} | python {sys.version.split()[0]} | "
                     f"{platform.system()} {platform.release()} {platform.machine()} | argv {sys.argv[1:]}")

    # ------------------------------------------------------------------ language
    def _text(self, msg) -> str:
        """Every sentence the user reads passes through here, and nowhere else: translated once, at the last
        moment, and only for the screen (the log keeps the English original)."""
        return i18n.t(str(msg))

    def _wrap(self, para: str) -> list:
        """Break a paragraph to `width` columns. Chinese has no spaces to break at and every character is two columns
        wide, so such a paragraph is broken per character at half the width -- but never inside a Latin word, which
        would leave half a file name at the end of a line."""
        if not para:
            return [""]
        indent = " " * (len(para) - len(para.lstrip()))
        if not _is_cjk(para):
            return textwrap.wrap(para, self.width, break_long_words=False, break_on_hyphens=False,
                                 subsequent_indent=indent)
        width = max(8, self.width // 2)
        lines, current, pending_space = [], indent, False
        for tok in _tokens(para.strip()):
            if tok == " ":
                pending_space = True
                continue
            room = width - len(current)
            if current.strip() and len(tok) + (1 if pending_space else 0) > room:
                lines.append(current.rstrip())
                current, pending_space = indent + tok, False
            else:
                current += (" " if pending_space else "") + tok
                pending_space = False
        if current.strip():
            lines.append(current.rstrip())
        return lines or [""]

    # ------------------------------------------------------------------ log
    def log(self, msg: str) -> None:
        if self._log:
            ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for line in str(msg).splitlines() or [""]:
                self._log.write(f"{ts} {line}\n")
            self._log.flush()

    def close(self) -> None:
        if self._log:
            self._log.close()
            self._log = None

    # ------------------------------------------------------------------ output
    def _print(self, text: str) -> None:
        for para in text.split("\n"):
            for line in self._wrap(para):
                print(line, file=self.out)
        self.out.flush()

    def say(self, msg: str = "") -> None:
        self.log(msg)
        self._print(self._text(msg))

    def raw(self, msg: str) -> None:
        """Print without wrapping (tool output)."""
        print(self._text(msg), file=self.out)
        self.out.flush()
        self.log(msg)

    def title(self, msg: str) -> None:
        self.say("")
        self.say(msg)
        shown = self._text(msg)
        self.say("-" * min(len(shown) * 2 if _is_cjk(shown) else len(shown), self.width))

    def warn(self, msg: str) -> None:
        # The prefix is part of what is translated, so the English original is what reaches the log.
        self.log("WARNING: " + str(msg))
        self._print(i18n.t("WARNING: ") + self._text(msg))

    def box(self, lines: list[str]) -> None:
        bar = "=" * self.width
        self.say(bar)
        for line in lines:
            self.say(line)
        self.say(bar)

    # ------------------------------------------------------------------ input
    def _ask(self, prompt: str) -> str:
        try:
            ans = self.input_fn(self._text(prompt) + " ")
        except EOFError:
            ans = ""
        self.log(f"> {prompt} -> {ans!r}")
        return ans.strip()

    def ask_yes(self, prompt: str, default: bool = False) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        # Translate before the hint is appended: the table holds the question, not the question plus "[y/N]".
        ans = self._ask(f"{self._text(prompt)} {hint}").lower()
        if not ans:
            return default
        return ans in ("y", "yes")

    def require_yes(self, prompt: str) -> None:
        if not self.ask_yes(prompt):
            raise InstallerError("Stopped at your request. Nothing more was done.", EXIT_ABORTED)

    def require_word(self, word: str, what: str) -> None:
        """Explicit confirmation for a step that writes to the camera: the user must type `word`."""
        ans = self._ask(i18n.t("Type %s and press Enter to %s (anything else stops):") % (word, i18n.t(what)))
        if ans != word:
            raise InstallerError(f"Stopped: you did not type {word}. Nothing was written for this step.",
                                 EXIT_ABORTED)

    def ask_text(self, prompt: str) -> str:
        return self._ask(prompt)

    def pause(self, prompt: str = "Press Enter when done.") -> None:
        self._ask(prompt)

    # ------------------------------------------------------------------ hooks a graphical front end overrides
    def wait(self, msg: str) -> str:
        """Wait for the user to do something physical (cable, card, battery). Returns the text typed, if any."""
        return self.ask_text(i18n.tjoin(" ", [msg, "Then press Enter."]))

    def wait_update(self, msg: str) -> str:
        """Wait while the camera rewrites its firmware. Returns "" when it finished normally, otherwise what the
        user reports."""
        return self.ask_text(i18n.tjoin(" ", [msg, "Then press Enter."]))

    def ask_file(self, prompt: str, hint: str = "", url: str = "") -> str:
        """Ask for the path of a file (the official Panasonic firmware). Returns "" when none is given."""
        return self.ask_text(prompt)

    def progress_file(self, path, total: int) -> None:
        """A long step is writing `path`, which will be `total` bytes long (progress display only)."""


def default_log_path(log_dir: Path, stage: str) -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return log_dir / f"gx80-install-{stamp}-{stage}-{os.getpid()}.log"
