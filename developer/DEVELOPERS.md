# NOVA for developers

NOVA is a RAM-only runtime mod for the Lumix GX80 / GX85 / GX7 Mark II: loaded from the SD card into RAM, with
its own menu, filters, LUTs, video options and HUD. It **never writes flash or EEPROM**; remove the card and the
camera is stock. Project rules: check original bytes before every patch, refuse rather than guess, keep the user
able to get a stock camera.

**Installer:** see [INSTALLER.md](INSTALLER.md). Installer paths (`app/`, `installer/`, `tools/release/`) are
frozen on `main` and `zh-cn`; installer work happens on the `installer` branch ([BRANCHES.md](BRANCHES.md)).

## Contents

1. [Repository map](#1-repository-map)
2. [Requirements](#2-requirements)
3. [Building NOVA](#3-building-nova)
4. [The PC simulator](#4-the-pc-simulator)
5. [Architecture](#5-architecture)
6. [Tests](#6-tests)
7. [Card data files](#7-card-data-files)
8. [Adding or improving a language](#8-adding-or-improving-a-language)
9. [Making a release](#9-making-a-release)
10. [Firmware versions and the v1.3 address map](#10-firmware-versions-and-the-v13-address-map)
11. [Publishing the website](#11-publishing-the-website)
12. [Licences of bundled data](#12-licences-of-bundled-data)
13. [What is not in this repository](#13-what-is-not-in-this-repository)

## 1. Repository map

```
developer/
  build.sh              builds NOVA (FLAVOUR=release|test, FW=13, CARD=1, KEEP=1, S9=0)
  nova.ld               NOVA.BIN at 0x80c000 (PC-loaded development build)
  nova_payload.ld       GX80LDR_nova.BIN at 0x800000 (SD-boot payload users copy as GX80LDR.BIN)
  fwdisp.ld             tiny card dispatcher (src/fwdisp.c)
  sdk/gx80.h            firmware entry points / kernel API (v1.2 addresses)
  src/                  NOVA itself (C + tramp.S); generated files are committed
  gen/                  generators: fonts/icons, looks, films, LUT pack, strings, S9 data
  lang/                 translations (<code>.txt) -> NOVALANG.BIN
  host/                 PC simulator (sim.c + mocks), screenshot scripts, simtest.c settings host test
  test/                 emulator and host tests
  tools/                cube2gx3.py, mklook.py, port13/ (v1.3 port tools)
  emu.py                big Unicorn scenario test against the real firmware image
  TESTPLAN.md           on-camera test checklist (safest first)
  docs/DESIGN.md        menu design notes
  docs/ENGINEERING-NOTES.md   current engineering notes (hooks, memory, card layout, licences)
  docs/SETTINGS-DURABILITY.md settings storage design and analysis
installer/              installer engine (frozen here; see INSTALLER.md)
app/                    native installer app (Avalonia; frozen here)
tools/release/          release packaging (frozen here)
tools/webcam/           gx80cam.py PC side of USB webcam
docs/                   user guide and images
site/                   static project website (GitHub Pages)
```

Commands run **from `developer/`**.

## 2. Requirements

| For | You need |
|---|---|
| building NOVA | `clang`, `ld.lld`, `llvm-objcopy`, `llvm-nm` (LLVM 15+, target `armv7a-none-eabi`), `sh` |
| PC simulator | a C compiler (`cc`), Python 3 + Pillow for screenshot scripts |
| generators | Python 3 + Pillow + numpy; Noto Sans / Material Symbols fonts for `gen/mkassets.py` |
| emulator tests | Python 3 + unicorn 2.x, capstone, numpy, Pillow, and a firmware workspace (§6.1) |
| release tools | Python 3.8+, standard library only |

## 3. Building NOVA

```sh
cd developer
./build.sh
```

| Output (`developer/out/`, ignored) | What |
|---|---|
| `GX80LDR_nova.BIN` | **SD-boot payload** – users copy it to the card as `GX80LDR.BIN` |
| `NOVA.BIN` | development build loaded from PC through the SD monitor (0x80c000) |
| `nova.sym`, `nova_payload.sym` | symbol tables |
| `test/…` | same with `-DNOVA_TEST` (emulator entry points, screenshot tool in the menu) |

`_end` **must stay below `0x910000`** (main release `NOVA.BIN` ends exactly at `0x90a800`, zero headroom).

| Variable | Effect |
|---|---|
| `FLAVOUR=release` / `FLAVOUR=test` | build only one flavour |
| `FW=13` | build for firmware v1.3 into `out/v13/` (§10) |
| `CARD=1` | also build dual-firmware card: `out/card/{GX80LDR.BIN,NOVA12.BIN,NOVA13.BIN}` |
| `KEEP=1` | keep `.elf` files |
| `S9=0` | build without the S9-style menu (`zh-cn` default) |
| `SDK=…` | another SDK header directory (default `sdk`) |

Generated sources (`assets.c`, `looks.c`, `filmdb.c`, `lutgroups.h`, `vlogluts.h`, `s9names.inc`,
`natmenu_table.inc`, ...) are committed, so the generators' inputs are not needed to build.

## 4. The PC simulator

`host/sim.c` runs NOVA's real menu code on the PC with camera calls stubbed (`host/nm_mock.c`); writes PPM
screenshots. Build (from `developer/`):

```sh
cc -O2 -w -DCUBE_HOST -o host/sim host/sim.c host/nm_mock.c src/gfx.c src/menu.c src/pages.c src/feat.c \
   src/looks.c src/assets.c src/lut3d.c src/cube.c src/opengate.c src/ui.c src/can.c src/filmdb.c src/lutc.c \
   src/g9menu.c src/s9menu.c src/i18n.c
```

Run: `host/sim <outdir> "<script>"`, e.g. `host/sim out/sim "T1 M1 !video"`. Common tokens: `U D L R S B`
(directions, SET, back), `H`/`O` half-press / short MENU, `P` DISP. peek, `T<n>` tab, `M1`/`M0` touch/key mode,
`t<x>,<y>`, `d<x0>,<y0>,<x1>,<y1>[,<ms>]`, `h<x>,<y>,<ms>`, `!name` / `@name` save screenshot, `#1` show touch
targets; full list at the top of `host/sim.c`.

`host/simtest.c` is the camera-less host test for the settings container and config: build with `src/feat.c`
and the stubs (see its header comment) and run commands such as `!sav`, `!cfg`, `!migr`.

Screenshot scripts: `host/readme_shots.py` (documentation images), `host/langshots.py it de`, `host/bootshots.py`,
`host/s9shots.py`. Film/LUT previews need `out/NOVALUTS.BIN`, translations need `out/NOVALANG.BIN`.

## 5. Architecture

### 5.1 Start-up: loader → payload → task

```
camera power-on
  └─ firmware (prepared once: signed firmware + SD loader v6)
       └─ every card mount: loads a:\GX80LDR.BIN to 0x800000, checks 'GXLD', jumps to +8
            └─ nova_entry() (src/fw.c): firmware check · safe start · crash-loop breaker (NOVA.RUN)
                 · clear BSS, copy .data, create NOVA's task (priority 150, 32 KiB stack)
            └─ nova_task(): wait UI app 1 + live-view mode 0x18 + postboot1 + stable 0.6 s
                 · load settings (NOVA.SAV / legacy migration), install key hook, apply features
                 · start-up indicator, then loop: menu, timers, HUD, autosave, webcam
```

With `CARD=1` the card's `GX80LDR.BIN` is a 568-byte dispatcher (`src/fwdisp.c`) choosing `NOVA12.BIN` or
`NOVA13.BIN`. Patches stay inside one cache line, check original bytes first, and invalidate all four cores'
I-caches. Hooks are installed only when a feature needs them; hook sites are in
[docs/ENGINEERING-NOTES.md](docs/ENGINEERING-NOTES.md).

### 5.2 Modules

| Area | Files |
|---|---|
| platform, hooks, task, entry | `fw.c`, `tramp.S`, `plat.h`, `fwid.h`, `boot.h` |
| display ownership | `disp.c` |
| HUD compositor | `hud.c`, `ovl.c` |
| renderer / design system | `gfx.c`, `ui.c`, `assets.c` |
| own menu | `menu.c` (engine), `pages.c` (content), `can.c`, `filmdb.c` |
| S9-style menu + native bridge | `s9menu.c`, `natmenu.c`, `natmenu_table.inc`, `s9place.inc`, `s9names.inc` |
| features | `feat.c` (looks, Live LUT, video options, autosave), `expo.c`, `opengate.c`, `usbcam.c` |
| colour | `looks.c`, `pstyle.c`, `lut3d.c`, `lutc.c`, `cube.c`, `vlogluts.h`, `lmonod.inc`, `monograin.c` |
| grain | `grain.c` (Rough stage), `g9grain.c` (fine grain) |
| handling tools | `g9_ae.c`, `g9_night.c`, `g9_afscope.c`, `g9_fnx.c`, `g9_camset.c`, `g9_folder.c`, `g9_rating.c`, `g9menu.c` |
| camera-menu theme | `theme2.c`, `theme2_layout.inc` |
| translations | `i18n.c` |

### 5.3 Display ownership and HUD

NOVA draws its menu with the CPU into OSD buffers, band by band (138 KiB band buffer). While open it **owns the
screen**: the firmware's buffer-swap funnel is frozen and its visibility applier is forced (`disp.c`); close
hands back on one complete firmware frame. Every render is gated against the firmware's present path. With the
menu closed, overlays (status chip, guides, darkening, safe area, recording frame, start-up indicator) are HUD
elements composited by a `present` hook only where the firmware leaves screen areas empty (`hud.c`, `ovl.c`);
NOVA never overwrites firmware pixels.

### 5.4 Native menu bridge (S9-style menu)

`s9menu.c` shows all 145 native settings (158 placements). 84 are committed in NOVA's pop-up through the
firmware's level-2 commit in the UI task (`natmenu.c`); 61 hand over to firmware screens and return to the same
row. Only invariant bytes of page tables are compared before a commit; failures log codes E10–E24 in `nm_diag`.
My Menu persists in `NOVA.SAV` (`s9.*` lines).

### 5.5 Film and LUT pipeline

The camera has one hardware 3D LUT (9×9×9, YCbCr) in its colour stage; NOVA edits the register image in the
image-engine hook before every push (mode 7, flags 0x07 absolute). At load time it composes
`T = LiveLUT(film(x))` (camera-style base) or `T = LiveLUT(lift(x))` (V-Log L base: V-Log L record on style rows
+ lift). Strength/opacity blends toward identity first. Integer routines in `lutc.c`, tested against a float
reference (`test/lut/compose_check.py`). Films come from `NOVALUTS.BIN` (326 tables); `.cube` files in
`a:\LUTS\` are converted on camera (2..65 nodes).

Film WB (`wb_scale3`, `film_wb_of`): before the LUT, NOVA optionally scales the camera's linear RGB white-balance
gains in the register image (`+0x10`, `+0x2e`, `+0x44`, `+0x4c..+0x52`, Bayer order B, Gb, Gr, R); per-stock
`Film WB` (default on) plus manual `WB warmth` / `WB tint` (-12..+12) saved in `NOVA.SAV`.

### 5.6 Video

- **Open gate** (`opengate.c`): all-or-nothing original-byte-checked patches; default capture window 4128×3096;
  needs Rec Quality 4K 24p + Aspect 4:3, refused while recording, without MP4 or with 4K Photo.
- **4K 24p** (`expo.c`): 24.00p crop, 23.98p / 24.00p full width, plus in-camera playback fix for 24.00p files.
- **4K bitrate**: raises entry words w5/w15 and cap word w17 (target capped at w17 × 48 Mbps) and scales per-mode
  rate records; "Camera" restores the stock bytes.

### 5.7 Translations (i18n)

Every text primitive goes through `tr()` (`i18n.c`); the key is the FNV-1a hash of the English text, so a changed
English string falls back to English instead of a stale translation. `NOVALANG.BIN` holds one block per
language, loaded into free RAM above NOVA's image. Latin-1 / Latin Extended-A / Romanian use built-in fonts
(accents composed); Cyrillic/Greek glyphs come with the language block.

### 5.8 Settings and autosave

`NOVA.SAV` is one fixed 12288-byte container: two 6144-byte records (offset 0 / 6144), each a 49-byte header
`# NOVA v4 gen=xxxxxxxx len=xxxxxxxx crc=xxxxxxxx\n` + human-readable body (`# NOVA ver2\n` ... `end\n`, CRC-32
over body) + zero padding, last 4 bytes = packed camera save time (0 = unknown, outside the CRC). Written 2 s after the last change settles, only with menus closed, not recording,
not within 4 s of a shutter press, on the shooting screen, never in a skipped or safe start. A save overwrites
the non-current record in place (no delete/truncate/resize) and verifies it; load takes the higher valid
generation and falls back to the other record if torn (container kept if both bad). Old `NOVA.CFG` / `NOVA.NEW`
(v2/v3) are read once while `NOVA.SAV` is absent; the next save creates it. Reset writes a newer-generation default
record without deleting the file. Details: [docs/SETTINGS-DURABILITY.md](docs/SETTINGS-DURABILITY.md).

### 5.9 Memory

NOVA's image and BSS live between 0x80c000 (payload 0x800000) and 0x910000; `_end` must stay below the
warm-restart journal at 0x90a800. A NOLOAD `FAR` region 0x7dd300..0x800000 holds the theme image pool and LUT
work tables. Four extra film-label slots are leased from a firmware pool only while the menu is open; the
webcam ring lives in the R1 arena. Current sizes: [docs/ENGINEERING-NOTES.md](docs/ENGINEERING-NOTES.md).

## 6. Tests

### 6.1 The firmware workspace (bring your own)

The emulator tests run against Panasonic firmware and one camera's RAM dumps, which are **not in this
repository**. Provide a workspace with `decrypted_v12/`, `decrypted_v12loader/`, `decrypted_v13/` (port13 only),
`dumps/` (live RAM dumps, MP4 headers), `tmp/dayVLOG/out/`, `tmp/eveMENU/`, `.venv/` optional. Set
`GX80_ROOT=<workspace>` or symlink these folders into the repository root (git-ignored).

### 6.2 Test list

| Command (from `developer/`) | What | Needs |
|---|---|---|
| `python3 test/lut/compose_check.py` | LUT composition maths vs float reference | numpy, `out/NOVALUTS.BIN` |
| `python3 test/lut/vlog_check.py` | V-Log base composition | numpy |
| `cd ../tools/release && python3 -m unittest` | release archive / card helper | – |
| `cd ../installer/tests && python3 -m unittest discover -s . -t .` | installer engine tests (simulated camera) | workspace for some |
| `sh test/hud/build.sh && python3 test/hud/emu_hud.py` | HUD compositor alone | workspace |
| `python3 test/boot/emu_boot.py [--bin]` | SD boot, crash-loop breaker, safe start, autosave, indicator, languages | workspace |
| `python3 test/natm/test_natcommit.py`, `test_s9handover.py` | native commit / hand-over | workspace |
| `python3 test/video/emu_video.py` | open gate, 4K 24p, bitrate | workspace |
| `sh test/disp/build.sh && python3 test/disp/emu_disp.py new 300 160 11` | display-ownership race | workspace |
| `python3 test/fw/emu_fwcheck.py` | firmware check / dispatcher | workspace with v1.3 |
| `python3 emu.py [outdir]` (`--payload`, `--s9`, `--g9p`, ...) | full scenario test | workspace |
| host `host/simtest.c` (`!sav`, `!cfg`, `!cfg2`, `!migr`, `!audit`) | settings container + config without a camera | host C compiler |

Before any change goes to a camera, use [TESTPLAN.md](TESTPLAN.md).

## 7. Card data files

| File | Made by | Notes |
|---|---|---|
| `GX80LDR.BIN` | `./build.sh` (`out/GX80LDR_nova.BIN`) | or dispatcher from `CARD=1` |
| `NOVALANG.BIN` | `python3 gen/mklang.py` | from `lang/*.txt`; self-contained |
| `NOVALUTS.BIN` | `python3 gen/mkluts.py` | needs Film-Luts clone, V-Log LUT, test photos; shipped in releases |
| `THEME2UI.BIN`, `THEMEDCW.BIN` | – | theme images/typeface; shipped in releases |

Other generators (outputs committed): `gen/mkassets.py` (fonts/icons), `gen/mklooks.py`, `gen/mkfilms.py`,
`gen/mkvlog.py`, `gen/mks9data.py`, `gen/mks9picto.py`, `gen/s9icons.py`, `gen/mkstrings.py` (refreshes
`lang/en.txt`), `gen/t3mujin.py`.

## 8. Adding or improving a language

1. Copy `lang/it.txt` to `lang/<code>.txt` (see `LANGS[]` in `src/i18n.c`), set `@code`, `@name`, `@status`.
2. Translate: each English line is followed by `= translation`; keep camera terms, keep it short.
3. `python3 gen/mklang.py` → `out/NOVALANG.BIN`; check `python3 host/langshots.py <code>`.
4. Missing glyphs: `python3 gen/mkassets.py`.

After changing UI strings in `src/`, run `python3 gen/mkstrings.py` to refresh `lang/en.txt`. Full rules:
[lang/README.txt](lang/README.txt).

## 9. Making a release

Checklist: [tools/release/RELEASING.md](../tools/release/RELEASING.md). In short:

```sh
cd developer && ./build.sh && python3 gen/mklang.py
cd ../tools/release
python3 make_release.py ../../developer/out <data folder> \
    --version X.Y.Z --api-level 1 --build-date YYYY-MM-DDTHH:MM:SSZ --out out
python3 nova_card.py verify out/NOVA-X.Y.Z.zip
```

The archive is reproducible (fixed timestamps). Then build installers (`build_installers.py`) and webcam packages
(`build_webcam.py`), update `tools/release/CHANGELOG.md`, tag `vX.Y.Z`.

## 10. Firmware versions and the v1.3 address map

NOVA is built per firmware version from the same sources. `FW=13` runs `tools/port13/mkv13.py` (inventory,
relocate by segment shift / function-hash match / literal pairs, refuse rather than guess; `V13_REWRITE.tsv`),
re-takes original-byte checks from the v1.3 image, and builds into `out/v13/`. `CARD=1` builds the dispatcher +
`NOVA12.BIN` + `NOVA13.BIN`. Each binary refuses to install on firmware it was not built for (`src/fwid.h`).
Needs `decrypted_v12/` and `decrypted_v13/` in the workspace; details: [tools/port13/README.md](tools/port13/README.md).

## 11. Publishing the website

`site/` is plain HTML/CSS/JS; preview with `python3 -m http.server -d site 8000`. Publish via GitHub Pages
(workflow `.github/workflows/pages.yml`, or deploy `site/` to `gh-pages`). Notes: Pages on private repos needs a
paid plan; published site is public even when the repo is private.

## 12. Licences of bundled data

- **Film LUTs**: Film-Luts (MIT, Yahia 2024, derived from Pat David HaldCLUTs CC BY-SA); t3mujinpack (MIT,
  © 2017 João Almeida; Golden 200 / Max 400 / Tungsten 800 / Daylight 50; keep `LICENSE.txt` / `SOURCES.txt` in
  `gen/films_src/t3mujinpack/`); other stocks are NOVA recipe LUTs ("recipe").
- **Look recipes**: caduceus-ep7 (Apache-2.0), mfilm-canon-film-simulation.
- **Fonts**: Barlow / Barlow Condensed (OFL), Noto Sans (OFL), Material Symbols (Apache-2.0). S9 pictograms are
  the camera's own glyphs decoded at build time; tab icons redrawn.
- Names identify approximated stocks; NOVA is not affiliated with or endorsed by Kodak, Fujifilm, CineStill or
  other trademark owners.

## 13. What is not in this repository

| Not included | Why |
|---|---|
| Firmware images, decrypted firmware, RAM dumps | Panasonic's code / camera memory: bring your own |
| Signed firmware packages | never distributed; installer builds them from Panasonic's file |
| SD loader sources | compiled loader blob is in `installer/`; sources not published |
| Project signing key (`installer/project/keys/...`) | included on purpose: one shared key for open-source installs |
| Research notes (`map/*.md`) and PC USB dev tools (`live/...`) | internal reverse-engineering tools |
| Build outputs (`out/`), emulator logs, snapshots | generated |
