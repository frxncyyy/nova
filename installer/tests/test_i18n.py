"""The language layer: the table itself, the two UI boundaries that apply it, and the native app's resources.

These tests need no camera and no card. They are here because a translation fails silently by design (a missing
entry simply shows English), so the only way to notice a forgotten screen is to look for it.
"""
from __future__ import annotations

import ast
import io
import os
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from helpers import INSTALLER

from gx80inst import i18n
from gx80inst.engine import EngineUI
from gx80inst.i18n_zh import TEXTS
from gx80inst.ui import UI

PKG = INSTALLER / "gx80inst"
APP = INSTALLER.parent / "app"          # the Avalonia app; helpers.REPO is the installer's own data root


# ---------------------------------------------------------------------------- the source, read for what it shows
_UI_METHODS = {"say", "title", "warn", "box", "ask_yes", "require_yes", "require_word", "ask_text", "pause", "wait",
               "wait_update", "ask_file", "screen", "select", "working", "choose", "raw"}
_PROSE_KEYS = ("text", "headline", "button", "secondary", "checkbox", "msg", "prompt", "what", "actions")


def _fold(node):
    """A string literal, or a `+` of literals, as one string; None for anything computed at run time."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(node.left), _fold(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _strings_in(node):
    """Every literal in `node`, when it is a literal or a list/tuple of literals."""
    one = _fold(node)
    if one is not None:
        return [one]
    if isinstance(node, (ast.List, ast.Tuple)):
        out = []
        for element in node.elts:
            out.extend(_strings_in(element))
        return out
    return []


def shown_strings() -> dict:
    """{text shown to the user: "file:line"} for every sentence this package can put on screen.

    Screens built as `dict(...)` and passed on as `**screen` are included, which is why every `dict()` call with a
    `headline` counts, not only the direct `ui.screen()` calls."""
    found = {}
    for f in sorted(PKG.glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _UI_METHODS:
                args = list(n.args) + [k.value for k in n.keywords if k.arg in _PROSE_KEYS]
                for a in args:
                    for s in _strings_in(a):
                        if len(s) > 2 and any(c.isalpha() for c in s):
                            found.setdefault(s, f"{f.name}:{n.lineno}")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "dict":
                if not any(k.arg == "headline" for k in n.keywords):
                    continue
                for k in n.keywords:
                    if k.arg in _PROSE_KEYS:
                        for s in _strings_in(k.value):
                            found.setdefault(s, f"{f.name}:{n.lineno}")
    return found


def screen_headlines() -> dict:
    """{headline: "file:line"} of every guided screen: the one line that must never stay English."""
    found = {}
    for f in sorted(PKG.glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("screen", "select"):
                for k in n.keywords:
                    if k.arg == "headline":
                        for s in _strings_in(k.value):
                            found.setdefault(s, f"{f.name}:{n.lineno}")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "dict":
                for k in n.keywords:
                    if k.arg == "headline":
                        for s in _strings_in(k.value):
                            found.setdefault(s, f"{f.name}:{n.lineno}")
    return found


class LangBase(unittest.TestCase):
    def setUp(self):
        self._saved = i18n.language()
        self.addCleanup(i18n.set_language, self._saved)


# ---------------------------------------------------------------------------- the table
class TestTable(LangBase):
    def test_chinese_is_offered_and_english_is_the_default(self):
        self.assertIn("zh", i18n.LANGUAGES)
        self.assertEqual(i18n.DEFAULT, "en")
        self.assertEqual(i18n.detect("en"), "en")

    def test_known_text_is_translated(self):
        i18n.set_language("zh")
        self.assertEqual(i18n.t("Cancel"), "取消")
        self.assertEqual(i18n.t("Remove NOVA"), "卸载 NOVA")

    def test_unknown_text_is_shown_as_it_is(self):
        """File names, model names, versions: never translated, never lost."""
        i18n.set_language("zh")
        for s in ("GX80_V13.bin", "DMC-GX7MK2", "SHA-256 6148ec81", ""):
            self.assertEqual(i18n.t(s), s)

    def test_english_shows_the_source(self):
        i18n.set_language("en")
        self.assertEqual(i18n.t("Cancel"), "Cancel")

    def test_no_entry_is_empty_or_a_copy_of_its_key(self):
        self.assertEqual(i18n.missing("zh"), [])

    def test_joined_sentences_are_translated_part_by_part(self):
        i18n.set_language("zh")
        got = i18n.tjoin(" ", ["Switch the camera off.", "Switch the camera on."])
        self.assertEqual(got, "关闭相机。 打开相机。")

    def test_language_codes_are_understood_in_their_usual_spellings(self):
        for code in ("zh", "zh-CN", "zh_CN", "zh_CN.UTF-8", "ZH", "Chinese"):
            self.assertEqual(i18n.detect(code), "zh", code)
        for code in ("en", "en-GB", "en_US.UTF-8"):
            self.assertEqual(i18n.detect(code), "en", code)
        self.assertEqual(i18n.detect("ja-JP"), "en")     # not shipped: English

    def test_the_result_is_always_a_language_we_ship(self):
        """Whatever the machine is set to, detect() must name a table that exists."""
        for code in (None, "", "ja-JP", "de", "xx-YY"):
            self.assertIn(i18n.detect(code), i18n.LANGUAGES, code)

    def test_nova_lang_selects_the_language_without_a_flag(self):
        saved = os.environ.get("NOVA_LANG")
        self.addCleanup(lambda: os.environ.pop("NOVA_LANG", None) if saved is None
                        else os.environ.__setitem__("NOVA_LANG", saved))
        os.environ["NOVA_LANG"] = "zh_CN.UTF-8"
        self.assertEqual(i18n.detect(), "zh")
        self.assertEqual(i18n.detect("en"), "en")        # the flag wins over the environment


# ---------------------------------------------------------------------------- the console UI
class TestConsoleUI(LangBase):
    def test_what_is_shown_is_translated_and_what_is_logged_is_not(self):
        i18n.set_language("zh")
        log = INSTALLER.parent / "tmp" / "dist_work" / "tests" / "i18n" / "ui.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists():
            log.unlink()
        out = io.StringIO()
        ui = UI(log, input_fn=lambda prompt: "", out=out)
        ui.say("Cancel")
        ui.close()
        self.assertIn("取消", out.getvalue())
        self.assertIn("Cancel", log.read_text(encoding="utf-8"))     # support reads the log: it stays English
        self.assertNotIn("取消", log.read_text(encoding="utf-8"))

    def test_warning_keeps_its_prefix(self):
        i18n.set_language("zh")
        out = io.StringIO()
        UI(None, out=out).warn("calibration backup skipped (--skip-backup)")
        self.assertIn("警告：", out.getvalue())
        self.assertIn("已跳过", out.getvalue())

    def test_a_chinese_paragraph_is_wrapped_by_character(self):
        i18n.set_language("zh")
        out = io.StringIO()
        ui = UI(None, out=out)
        ui.say(TEXTS["The firmware is installed. One check did not pass yet: the camera could not read a small "
                       "test file from the SD card. This is safe to repair: the installer writes that file again, "
                       "makes sure it really is on the card, and then the camera is restarted to check."])
        lines = [line for line in out.getvalue().splitlines() if line.strip()]
        self.assertGreater(len(lines), 2, "one very long line would run off the terminal")
        self.assertTrue(all(len(line) <= 40 for line in lines), [len(line) for line in lines])


# ---------------------------------------------------------------------------- the protocol the native app reads
class TestEngineUI(LangBase):
    def ui(self):
        wire = io.StringIO()
        ui = EngineUI(None, out=wire)
        self.addCleanup(ui.out.close)
        return ui, wire

    def test_a_problem_line_is_flagged_so_the_app_can_colour_it(self):
        """The app used to recognise a problem by its English prefix; a translated line has no prefix any more."""
        i18n.set_language("zh")
        ui, wire = self.ui()
        ui.say("STOP: the battery is not full. Charge it completely, then start again. Nothing was changed.")
        self.assertIn('"level": "problem"', wire.getvalue())
        self.assertIn("停止", wire.getvalue())
        self.assertTrue(ui.last_problem.startswith("停止"))

    def test_a_warning_is_sent_as_a_warning(self):
        i18n.set_language("zh")
        ui, wire = self.ui()
        ui.warn("calibration backup skipped (--skip-backup)")
        self.assertIn('"level": "warn"', wire.getvalue())
        self.assertIn("警告：", wire.getvalue())

    def test_screens_working_phases_and_facts_are_all_translated(self):
        i18n.set_language("zh")
        ui, wire = self.ui()
        ui.working("Checking your camera…", "Reading its model, firmware and battery. Nothing is changed.")
        ui.phases(["Connect", "Back up", "Finish"], 1)
        ui.facts([("Camera", "DMC-GX80"), ("Battery", "full")])
        ui.title("Step 1 of 9: connect and check the camera")
        out = wire.getvalue()
        self.assertIn("正在检查相机", out)
        self.assertIn("连接", out)
        self.assertIn("电池", out)
        self.assertIn('"title": "connect and check the camera"', out)   # the counter is ours, the title is prose

    def test_the_step_counter_still_reaches_the_app(self):
        i18n.set_language("zh")
        ui, wire = self.ui()
        ui.title("Step 3 of 7: save a copy of the camera's calibration (nothing is changed)")
        m = re.search(r'"t": "step", "n": (\d+), "total": (\d+)', wire.getvalue())
        self.assertIsNotNone(m, wire.getvalue())
        self.assertEqual((m.group(1), m.group(2)), ("3", "7"))


# ---------------------------------------------------------------------------- is anything forgotten?
class TestCoverage(unittest.TestCase):
    def test_every_screen_headline_has_a_translation(self):
        missing = {h: w for h, w in screen_headlines().items() if h not in TEXTS}
        self.assertEqual(missing, {}, "screens whose headline would stay English: "
                                      + ", ".join(f"{h!r} ({w})" for h, w in sorted(missing.items())))

    def test_most_of_what_is_shown_has_a_translation(self):
        """Not everything: progress lines with a file name in them are built at run time and stay English on
        purpose. The guided screens, the questions and the result screens are what this counts."""
        shown = shown_strings()
        covered = [s for s in shown if s in TEXTS]
        self.assertGreaterEqual(len(covered) / max(1, len(shown)), 0.85,
                                f"{len(shown) - len(covered)} of {len(shown)} shown sentences have no Chinese text")


# ---------------------------------------------------------------------------- the native app's own words
class TestAppResources(unittest.TestCase):
    """The Avalonia app cannot be built here, so its table is checked as text: every key the window and the view
    model ask for is in it, nothing in it is unused, and every entry has Chinese. A missing key shows an empty
    label rather than an error, which is exactly the kind of thing nobody notices."""

    TABLE = ("private static readonly (string Key, string En, string Zh)[] Table =")

    def source(self) -> str:
        p = APP / "Strings.cs"
        self.assertTrue(p.is_file(), "app/Strings.cs is missing")
        return p.read_text(encoding="utf-8")

    def entries(self) -> dict:
        """{key: the entry's source text}, one per line that starts an entry."""
        body = self.source().split(self.TABLE, 1)[1].split("};", 1)[0]
        out = {}
        for chunk in re.split(r'\n\s*\("', body)[1:]:
            out[chunk.split('"', 1)[0]] = chunk
        return out

    def bound_keys(self) -> set:
        xaml = (APP / "MainWindow.axaml").read_text(encoding="utf-8")
        return set(re.findall(r"\{DynamicResource (S\.[A-Za-z0-9_]+)\}", xaml))

    def code_keys(self) -> set:
        """Any literal in the app's C# that looks like a key. Some are picked by a conditional
        (`Strings.Get(_demo ? "VM.DemoDone" : "VM.AllDone")`), so the call itself is not a reliable anchor."""
        used = set()
        for p in APP.rglob("*.cs"):
            if p.name == "Strings.cs":
                continue
            used |= set(re.findall(r'"((?:S|VM)\.[A-Za-z0-9_]+)"', p.read_text(encoding="utf-8")))
        return used

    def view_model_keys(self) -> set:
        cs = (APP / "ViewModels" / "MainViewModel.cs").read_text(encoding="utf-8")
        return set(re.findall(r'"((?:S|VM)\.[A-Za-z0-9_]+)"', cs))

    def test_the_window_binds_only_keys_that_exist(self):
        used = self.bound_keys()
        self.assertGreater(len(used), 20, "the window's texts are no longer bound to the table")
        self.assertEqual(sorted(used - set(self.entries())), [], "bound by MainWindow.axaml but not in Strings.cs")

    def test_the_code_uses_only_keys_that_exist(self):
        self.assertEqual(sorted(self.code_keys() - set(self.entries())), [])

    def test_no_entry_is_left_over(self):
        used = self.bound_keys() | self.code_keys()
        self.assertEqual(sorted(set(self.entries()) - used), [], "in Strings.cs but nothing asks for it")

    def test_every_entry_has_chinese_text(self):
        for key, chunk in self.entries().items():
            self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in chunk), f"{key} has no Chinese text")
            self.assertNotRegex(chunk, r',\s*""', f"{key} has an empty string")
