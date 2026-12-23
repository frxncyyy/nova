# NOVA — hardware tests (RAM only, over USB)

Safety: NOVA only changes RAM; removing the card (or renaming `GX80LDR.BIN`) always gives a stock camera. Note
the last step before continuing; on a fault remove the battery. Builds: `out/NOVA.BIN` (PC-loaded),
`out/GX80LDR_nova.BIN` (SD payload, copy as `GX80LDR.BIN`), `out/v13/` (`FW=13`), `out/card/` (dispatcher +
`NOVA12.BIN` + `NOVA13.BIN`).

## Current release checklist (main v1.0.5 / zh-cn v1.0.6)

Work through in order, safest first.

| # | Step | Expected | If not |
|---|---|---|---|
| 1 | Cold start, then 5 power cycles | chip "NOVA ●●● starting" → "✓ NOVA ready"; About shows the build; no skip | `NOVA.RUN` content; card dispatcher |
| 2 | **Settings save**: change Frame guide / Accent colour, close menu, wait 3 s, power off/on | values kept; `NOVA.SAV` is 12288 bytes; no `NOVA.NEW` created; settings page shows save date/time (no `gen`) | note `cfg_stats` / card state |
| 3 | **Settings migration**: card with old `NOVA.CFG` / `NOVA.NEW`, no `NOVA.SAV` | old values loaded; first save creates `NOVA.SAV`; old files untouched | copy the files off for inspection |
| 4 | **Reset**: Tools > Reset NOVA settings (asks first), close, power-cycle | defaults applied; `NOVA.SAV` still 12288 bytes; another save then power-cycle keeps new values | note whether card was busy |
| 5 | **Power cut while saving**: change a setting, wait for autosave, cut power during/just after the write; repeat several times | at worst the last change is lost; never both settings/all settings; "Backup used" only if the newest record was torn | copy `NOVA.SAV` off; report bytes |
| 6 | Long duration: leave camera off for hours, power on and check settings; repeat 20 power cycles + playback + recording | settings always load; no "NOVA.CFG damaged" | copy `NOVA.SAV` off; report |
| 7 | Safe start (hold DISP. while live view appears) and crash-loop breaker (write `starting` into `NOVA.RUN`) | safe start: no NOVA, `NOVA.RUN` unchanged; skipped start says so on the next start; settings intact | note the step |
| 8 | Card re-insertion while NOVA runs; card with `LUTS\*.CUB`, `LOOK01.GXL` | NOVA keeps running; LUT listing works | — |
| 9 | Languages: `NOVALANG.BIN` on card; switch language / Auto | labels in the chosen language, accent glyphs correct; no overlap | note missing glyphs |
| 10 | Video: open gate, 4K 24p (crop / full width), hidden quality, 4K bitrate; record 10 s each | file plays / record survives; refused options show a note | battery out; leave feature off |
| 11 | S9 menu (main only): short MENU opens it, hold MENU opens NOVA's own menu; change a native setting and check the camera menu | values change and stay; no flash of the camera menu | note `nova_diag` |
| 12 | Tools > USB webcam 5 min; film + Live LUT preview | 1920×1080 ~30 fps; looks match the built-in sheets | note error/status line |
| 13 | **Card LUT favourites**: with 2+ `LUTS\*.GX3` / `*.CUB` LUTs on the card, favourite several, change any option, close the menu so it saves; power-cycle several times and change options again | no crash / reboot; `NOVA.SAV` body stays ~1 KB (one `lfavn.<n>=<name>` per favourite), never grows across saves | copy `NOVA.SAV` off; report the body length |
| 14 | **Stills grain after restart**: Grain High (then a film with a default grain, Grain = Film default), wait for the save, power-cycle and take a JPEG without touching Grain or reloading the film; then Grain Off and repeat | first JPEG after restart already has the grain (no film reload / Grain re-touch); Off has none; no error status | note the saved `grain=` value and the status line |

## Firmware v1.3 first session

- Confirm camera Version Disp. says 1.3; wrong build stays inert (`NB_WRONGFW`, no files/drawing).
- Run the checklist above on v1.3 (`NOVA13.BIN` / `FW=13` payload); verify About shows the right build and
  firmware version (`+ loader v6` is literal), settings writers, video tables, and the dual-firmware dispatcher
  (`GX80LDR.BIN` + `NOVA12.BIN` + `NOVA13.BIN`; on v1.3 starts NOVA13, on v1.2 starts NOVA12).

## Notes for developers

Older build-by-build checklists (builds 1–4, phases A–H, S9 details) are in git history (`TESTPLAN.md` before
v1.0.3). When adding a feature, extend the table above with its on-camera checks; keep the settings tests first.
