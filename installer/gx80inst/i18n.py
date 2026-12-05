"""The language of the installer's own words.

Every sentence the installer shows is an English literal inside this package. A translation is a table from that
English text to the same text in another language (`i18n_zh.py`), applied at the last moment and only at the UI
boundary (`ui.UI` and `engine.EngineUI`). Three things follow from that, and all three are deliberate:

* the flow code keeps reading as English, and a missing entry is not an error: the English text is shown instead.
  A half-finished translation is therefore always usable, and adding a screen never breaks an existing one;
* the log file stays English. `UI.log()` is given the text as it was *before* translation, because support reads
  logs and a log whose lines change with the user's language is not greppable;
* nothing that is put together at run time is translated -- file names, versions, card paths, "DMC-GX80". The
  sentences that carry such a value are templates with `%s`/`%d`, translated as a whole and then filled in:
  `t("Update %d of %d") % (i, n)`. Sentences assembled from several parts use `tjoin()`.

Language codes are the two-letter form of ISO 639-1 ("en", "zh"). Only the languages in `LANGUAGES` are offered;
anything else falls back to English.
"""
from __future__ import annotations

import os
from typing import Iterable, Optional

DEFAULT = "en"
#: code -> name as the user should see it, in that language.
LANGUAGES = {"en": "English", "zh": "中文（简体）"}

_lang = DEFAULT
_tables: dict = {}


def _normalize(code) -> Optional[str]:
    """'zh-CN', 'zh_CN.UTF-8', 'Chinese' -> 'zh'; anything we do not ship -> None."""
    if not code:
        return None
    c = str(code).strip().lower().replace("_", "-").split(".")[0]
    for known in LANGUAGES:
        if c == known or c.startswith(known + "-"):
            return known
    if c.startswith("chinese") or c in ("zh", "zho", "chi"):
        return "zh" if "zh" in LANGUAGES else None
    return None


def _platform_language() -> Optional[str]:
    """The language the operating system is set to, when the environment does not say.

    Windows does not put the user's UI language into the environment, so it is asked directly: the low ten bits of
    `GetUserDefaultUILanguage()` are the primary language id, and 4 is Chinese."""
    if os.name == "nt":
        try:
            import ctypes
            langid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
        except Exception:
            return None
        return "zh" if (langid & 0x3FF) == 0x04 else "en"
    return None


def detect(explicit: Optional[str] = None) -> str:
    """The language to use: `explicit` (--lang) wins, then NOVA_LANG, then the usual locale variables, then the
    system itself. Always one of `LANGUAGES`."""
    for c in (explicit, os.environ.get("NOVA_LANG"), os.environ.get("LANGUAGE"), os.environ.get("LC_ALL"),
              os.environ.get("LC_MESSAGES"), os.environ.get("LANG")):
        n = _normalize(c)
        if n:
            return n
    return _platform_language() or DEFAULT


def set_language(code) -> str:
    """Switch the language of everything shown from now on. Returns the language that is now in use."""
    global _lang
    _lang = _normalize(code) or DEFAULT
    return _lang


def language() -> str:
    return _lang


def _table(lang: str) -> dict:
    if lang not in _tables:
        if lang == "zh":
            from .i18n_zh import TEXTS
            _tables[lang] = TEXTS
        else:
            _tables[lang] = {}
    return _tables[lang]


def t(text: str) -> str:
    """The same text in the current language, or `text` itself when there is no entry (including in English)."""
    if _lang == DEFAULT or not text:
        return text
    return _table(_lang).get(text, text)


def tjoin(sep: str, parts: Iterable[str]) -> str:
    """Translate each part, then join. For sentences the flow builds out of several literals (the disclaimers),
    where translating the joined result would need the whole paragraph as a key."""
    return sep.join(t(p) for p in parts)


def missing(lang: str = "zh") -> list:
    """Entries the table has but that are identical to their key: almost always a copy-paste slip."""
    table = _table(lang)
    return sorted(k for k, v in table.items() if not v.strip() or v == k)
