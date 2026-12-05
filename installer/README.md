# NOVA Installer: engine

The Python engine behind the NOVA Installer app (`../app`). Standard library only; each release package bundles its own
Python 3.12 and libusb.

- `gx80inst/` the engine · `data/targets.json` supported firmware versions · `project/` the files it runs (USB tools,
  signing, loader, project key) · `tests/` unit tests · `licenses/`, `udev/`, `libusb-pins.txt`
- Run the guided installation as text: `python3 -m gx80inst wizard` (rehearsal: `install --dry-run`)
- Run the protocol the app speaks, on a simulated camera: `python3 -m gx80inst engine --demo`
- Tests: `cd tests && python3 -m unittest discover -s . -t .`
- Build the packages: `python3 ../tools/release/build_installers.py`

## Language

The installer's own text is English in the source, and a translation is a table from that English to another
language (`gx80inst/i18n_zh.py` for Chinese), applied in the UI layer only: `gx80inst/i18n.py`. A sentence with no
entry is shown in English, so a half-finished translation is always usable, and the log file always stays English
because support reads it.

- `--lang en|zh` (before the subcommand), or `NOVA_LANG=zh`. Without either, the language follows the system: on
  Windows the user's UI language, elsewhere `LANG`/`LC_ALL`. The app passes `NOVA_LANG` down to the engine, so both
  are always in the same language.
- To add a language: copy `i18n_zh.py`, translate the values (never the keys), add the code to `i18n.LANGUAGES` and
  the import in `i18n._table`. `python3 -m unittest tests.test_i18n` lists the sentences that are still English, and
  fails when a screen's headline has no translation.

Everything is explained in [../developer/INSTALLER.md](../developer/INSTALLER.md); the user guide is
[../docs/installation-first-time.md](../docs/installation-first-time.md).
