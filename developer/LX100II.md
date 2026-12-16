# NOVA on the Lumix LX100 II (DC-LX100M2), firmware 1.1: developer notes

Status: **experimental**. Written for and tested on **one camera**, firmware **1.1** only. There is no installer for this
camera in the repository (see [Loading](#loading)). The GX80 build does not change: its release binaries are
byte-for-byte the same with and without these files.

The LX100 II runs the menu of NOVA itself: `menu.c`, `ui.c`, `can.c`, `gfx.c`, `lutc.c`, `lut3d.c`, `cube.c`,
`filmdb.c`, `looks.c`, `assets.c` and `i18n.c` are compiled from the same sources. What replaces `fw.c`, `feat.c` and
`pages.c`:

| File | Contents |
|---|---|
| `src/lx100ii_hw.c` | task, hooks, installation, every write into the camera |
| `src/lx100ii_ui.c` | pages, rendering, scaling to the 864x480 monitor and the 1280x720 viewfinder, frame guides |
| `src/lx100ii_films.c` | films, Live LUT, tone tuner, colour mixer, grain, texture (from `feat.c`) |
| `src/lx100ii_cfg.c` | NOVA.CFG (from `feat.c`) |
| `src/lx100ii_hud.c` | on-screen chip (from `feat.c` and `ovl.c`) |
| `lx100ii.ld`, `build_lx100ii.sh` | memory map, build |
| `host/sim_lx.c`, `host/guides_lx.c` | PC simulator, guides check |
| `lx100ii_loader/` | generators of the SD loader and of the second stage loader, and their tests |
| `test/lx100ii/` | static check of the binary, tests in Unicorn |

## Build

```sh
./build_lx100ii.sh        # clang, ld.lld, llvm-objcopy, llvm-nm; Python 3 with capstone and unicorn
```

It writes `out/lx100ii/NOVA2_MENU.BIN`, runs `test/lx100ii/check_image.py` (no constant address outside the list, no
GX80 module linked, size) and builds `host/sim_lx.exe`. So far built on Windows only (Git Bash, LLVM).

## Loading

Three stages:

1. a small stub in the camera's firmware copies `a:\NOVA.BIN` into an unused area of RAM, checks its sum and calls it
   (`gen_stub_runner2_pb1.py`);
2. `NOVA.BIN` is `NOVA_STAGE2.BIN` (`gen_payload_stage2.py`): it checks `a:\NOVA2.BIN`, copies it to 0x8463E000, reads it
   back from DRAM and calls it;
3. `NOVA2.BIN` is `NOVA2_MENU.BIN`: the menu.

Without the card, or with an invalid file, the stub hands over to the original function and the camera starts as usual.

Putting the stub into the camera needs a modified firmware update package, as on the GX80. **The tool that builds this
package is not here**: it would have to be added to the installer, with the same safety rules. NOVA itself never writes flash
or EEPROM on this camera: hooks and settings go to RAM, after a check of the original bytes; files go to the card
(`NOVA.CFG`, `NOVA.NEW`).

Way out: card removed, or AF/AE LOCK held for 3 s (kill switch until the next start).

## Tests

The tests need your own copy of the firmware and RAM dumps; they are never in the repository. `LX100II_ROOT` is the
folder that holds them:

| File | Contents |
|---|---|
| `lx100ii_plain/program.bin`, `postboot1.bin` | decrypted components of firmware 1.1 |
| `ram_85000000.bin` | RAM dump at 0x85000000 |
| `osd0.bin` | capture of the live view OSD buffer |
| `nova-release-1.0.0/NOVALANG.BIN`, `NOVALUTS.BIN` | NOVA 1.0.0 release |

```sh
(cd lx100ii_loader && for g in stub_runner2_pb1 payload_hello payload_persist payload_toggle payload_stage2; do python gen_$g.py; done)
(cd lx100ii_loader && python test_payload_stage2_unicorn.py)
python test/lx100ii/test_menu_unicorn.py                  # long: the whole menu
python test/lx100ii/test_keys_unicorn.py
```

## What works

Film shelf and film details, Live LUT (pack, `.GX3`, `.cube`), tone tuner, colour mixer, strength, texture, grain on JPEGs,
29:59 limit, Synchro Scan, automatic audio level off, minimum auto ISO (photo), exposure offset, AF scope, night mode, NOVA Fn
(27 functions), frame guides, start-up indicator (lamp and chip), Operation lock, peek, languages, touch, viewfinder, saved
settings, shutter count.

## What is missing

- Tools: save / restore camera settings, USB webcam and its camera HUD.
- Video: hidden quality, 4K bitrate, 4K 24p, open gate, ultraviolet.
- Interface: S9 menu (3 rows), camera menu theme.
- Cinelike D / V inside Photo Style: the camera has no curves for them; the Cinelike films of the shelf do the job.
- Already in the camera's own menus, so not repeated: exposure compensation in M, minimum shutter speed, maximum auto ISO
  (photo and video), L.Monochrome D.

## Differences from the GX80

- Trash replaces Fn2 (Back), Q.MENU replaces PLAY (film details). Small fonts are one step larger and greys lighter.
- Minimum auto ISO starts at 200: this camera raises 100 to 160 by itself.
- The original auto ISO table is restored during a recording.
- While the camera has not read its faces yet, the exposure offset of the last known metering mode is kept.
- Clock and battery are not shown: no proven source.
- A failed write of NOVA.CFG is tried again after 60 s.

## Not proven on the camera

- a recording longer than 30 minutes (the limit is lifted in the emulator with the real code);
- "Reset NOVA settings" without a card (emulator only);
- film grain during a burst, Fn6 to Fn10 (touch), the function "Hold", the lock of the dials.
