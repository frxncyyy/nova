# NOVA — engineering notes

NOVA is a RAM-only mod for the Lumix GX80 / GX85 / GX7 Mark II (firmware 1.2 and 1.3): the camera loads
`GX80LDR.BIN` from the SD card to `0x800000`, NOVA runs its own task and menu, and **never writes flash or
EEPROM** — remove the card and the camera is stock. Development overview: [DEVELOPERS.md](../DEVELOPERS.md).

## How it runs

```
loader v6 → nova_entry() (src/fw.c): firmware check (fwid.h) · safe start (DISP. held) · crash-loop breaker
  · clear BSS / copy .data · create nova_task() (priority 150, 32 KiB stack)
nova_task(): wait UI app 1 + live-view memory mode 0x18 + postboot1 + stable 0.6 s
  · load settings (NOVA.SAV, legacy NOVA.CFG/NOVA.NEW migration) · install key hook · apply features
  · start-up indicator · main loop: menu, timers, HUD, autosave, webcam
```

- Wrong firmware → inert (`NB_WRONGFW`): no hook, patch, file or drawing.
- Crash-loop breaker: `a:\NOVA.RUN` (`starting` / `ready` / `skipped`); a start that never wrote `ready` makes
  the next start skip NOVA once, the one after runs normally and says so in the chip.
- All patches are original-byte checked and stay inside one cache line; caches of all four cores are invalidated.
- `CARD=1` builds a 568-byte dispatcher (`src/fwdisp.c`) that chooses `NOVA12.BIN` or `NOVA13.BIN`.

### Hook sites (installed only when a feature needs them)

| Site | Purpose |
|---|---|
| `0x1651da` key scan | key hook (always) |
| pb1 `0x966d08` UI present | HUD compositor / menu holds the present, copies NOVA's menu frame |
| `0xe6842` image-engine push | Live LUT, instant tone/saturation, WB shift |
| `0x268668` lens drive | focus nudge / rack / stacking |
| `0x182408` touch (task 14) | touch control |
| `0xa355c` UI message loop | UI-task calls (zebra, bracketing EC, Cinelike fallback, theme2 typeface) |
| `0x217e3a` Fn executor | Fn button opens NOVA |
| pb1 `0xa2ff2c`, `0xa324d8` | Cinelike D / V names and icons (`pstyle.c`) |
| `0xbe240` | 29:59 limit removal |
| `0x2809fc`, `0x32b4b4`, `0x2d7404`, `0x36bc7a`, `0x36bc7e` | open gate (2-byte patches each) |
| `0x126694`, `0x24a324` (+ `0xe3762` size) | stills grain (Rough stage) |
| `0x28498e` | Synchro Scan |
| `0x280a00` + data `0x01d792b0`, `0x6ba306..0x6ba420`, `0x6b5a28..0x6ba8d8` | 4K 24p |
| data `0x01f56a5e` bit 4 | EC in M |
| data `0x0200d140` | USB webcam frame callback |
| pb1 `0x95d144`, `0x93d5c4` + layout words | theme2 typeface / S9 layout |
| data | photo-style rows/families, palette/image tables, quality id, encoder tables, peaking colours, ALC, power-save flag |

### Feature summary

| Area | Mechanism / caveat |
|---|---|
| Own menu | CPU-drawn band by band into OSD buffers; while open the display funnel is frozen (`disp.c`) and the present is held/copied |
| Films / Live LUT | Camera's single 9³ YCbCr hardware LUT, edited in the image-engine hook (mode 7, flags 0x07); `T = LiveLUT(film(x))`, V-Log base composes `LUT(lift(x))`; integer maths in `lutc.c` |
| Grain | Camera Rough stage (stills, JPEG only) + Lumix G9 fine grain (`g9grain.c`, 3×3 kernel, BSS 8.5 KiB, default Lumix) |
| Video | Open gate, 4K 24p (crop / full width), 4K bitrate (entry words w5/w15/w17 + rate records), hidden quality, 29:59 limit |
| G9 ports | AE min shutter / ISO limits, exposure offset per metering mode, night mode, AF point scope, NOVA Fn, folder/file + camset save/check |
| S9 menu | Shows all 145 native items (158 placements): 84 committed in NOVA's pop-up via level-2 commit in the UI task, 61 handed to firmware screens and back |
| Theme | `theme2.c` journalled palette/style words, `THEME2UI.BIN` images, `THEMEDCW.BIN` font, 5 levels |
| HUD | Status chip, info bar, frame guides, outside-frame darkening, safe area, recording frame, start-up indicator; composited only into areas the firmware leaves empty |
| i18n | `tr()` keyed by FNV-1a of the English string; `NOVALANG.BIN` holds one block per language, loaded into RAM above the image |

## Card files (users, s2+)

| File | Purpose |
|---|---|
| `GX80LDR.BIN` | NOVA payload (or `CARD=1` dual-firmware dispatcher) |
| `NOVALUTS.BIN` | films + LUT pack (required for films / Live LUT) |
| `NOVALANG.BIN` | translations (optional; English without it) |
| `THEME2UI.BIN`, `THEMEDCW.BIN` | camera-menu theme (optional) |
| `LUTS\*.CUB`, `LUTnn.GX3`, `LOOKnn.GXL` | user LUTs / looks (optional) |
| `NOVA.SAV` | settings: fixed 12288-byte file with two 6144-byte records overwritten in place |
| `NOVA.RUN` | crash-loop marker: fixed 16-byte record in a 32-byte file |
| `NOVACSnn.BIN` | saved camera settings |

Legacy `NOVA.CFG` / `NOVA.NEW` are read once while `NOVA.SAV` does not exist; the next save creates `NOVA.SAV`.

## Settings file (v4, since v1.0.3)

`a:\NOVA.SAV`, fixed 12288 B: record A at offset 0, record B at 6144; each = 49-byte header
`# NOVA v4 gen=<8 hex> len=<8 hex> crc=<8 hex>\n` + human-readable body (`# NOVA ver2\n` ... `end\n`, CRC-32 over
the body) + zero padding to 6144, last 4 bytes = packed camera save time (0 = unknown, outside the CRC). Save overwrites the **non-current** record in place (`p_file_update`: open existing
read/write, seek, write; never deletes/truncates/resizes), then verifies it in 128-byte chunks; load picks the
higher valid generation and falls back to the other record (one bad → "Backup used"; both bad → defaults with
"NOVA.CFG damaged", container kept). Reset writes a newer-generation default record, does not delete the file;
a busy card defers via `reset_pend`. Full analysis: [SETTINGS-DURABILITY.md](SETTINGS-DURABILITY.md).

Autosave gates (unchanged): 2 s debounce; only with menus closed, not recording, not within 4 s of a shutter
press, only on the shooting screen, never in a skipped or safe start. Unknown keys are ignored, out-of-range
values fall back to that key's default.

## Memory

| Region | Use |
|---|---|
| `0x7dd300..0x800000` | NOLOAD `FAR`: theme2 pool (120 KiB) + LUT work tables |
| `0x800000..` | SD-boot payload (`GX80LDR_nova.BIN`), or SD monitor during PC-loaded development |
| `0x80c000..` | `NOVA.BIN` (PC-loaded development build) |
| `0x90a800` | warm-restart journal: `_end` must stay below (link fails if it crosses) |
| `0x910000` | hard image limit |
| `0x0c400000` | R1 arena: USB webcam 144 KiB JPEG ring (mode 0x18 only) |
| pool 3 | 4 extra film-label slots leased only while the menu is open |

Current `main` release: `NOVA.BIN` 642,392 B, `_end 0x90a800` (0 B headroom); payload `GX80LDR_nova.BIN`
643,720 B, `_end 0x8fec00`. New/changed configuration functions use clang `__attribute__((minsize))` (per-function
`-Os`) to stay inside the limit. `zh-cn` has its own numbers in `zh-cn`'s developer docs.

## Build and tests

```sh
cd developer && FLAVOUR=release sh build.sh   # out/NOVA.BIN + out/GX80LDR_nova.BIN
FW=13 FLAVOUR=release sh build.sh             # out/v13/ (needs the firmware workspace)
CARD=1 FLAVOUR=release sh build.sh            # out/card/: dispatcher + NOVA12.BIN + NOVA13.BIN
```

See [DEVELOPERS.md](../DEVELOPERS.md) for the simulator, test list and firmware workspace, and
[TESTPLAN.md](../TESTPLAN.md) for on-camera checks. Host test `developer/host/simtest.c` (`!sav`, `!cfg`...)
covers the settings container without a camera.

## Licences of bundled data

- Film LUTs: Film-Luts (MIT, Yahia 2024, derived from Pat David HaldCLUTs CC BY-SA); t3mujinpack (MIT, © 2017
  João Almeida; Kodak Gold 200 / UltraMax 400 / CineStill 800T / 50D — unmodified styles in
  `gen/films_src/t3mujinpack/`, MIT notice must stay). Other stocks are NOVA recipe LUTs ("recipe").
- Look recipes: caduceus-ep7 (Apache-2.0), mfilm-canon-film-simulation.
- Fonts: Barlow (OFL), Noto Sans (OFL), Material Symbols (Apache-2.0); S9 pictograms decoded from the camera's
  own firmware at build time, tab icons redrawn.
- Film/brand names identify the approximated stock; NOVA is not affiliated with or endorsed by their owners.
