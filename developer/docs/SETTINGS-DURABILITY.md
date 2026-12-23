# Settings durability: why NOVA's settings can look wiped after a power-off or crash

Status: **v1.0.3 (`main`) / nova-WD-zh v1.0.4 (`zh-cn`) uses the single-container `NOVA.SAV` design below; same in v1.0.5 / nova-WD-zh v1.0.6.**
The earlier two-file rotating-slot proposal (v3 `NOVA.CFG` / `NOVA.NEW`) is superseded: every save still
deleted and re-created a file, so a power cut could invalidate both directory entries.

## 1. Where the settings live

| Store | Path | Written by | Crash-safe |
|---|---|---|---|
| NOVA's own settings | `a:\NOVA.SAV` (v4; legacy `NOVA.CFG` / `NOVA.NEW` read once until the first save) | `feat.c` autosave | **yes** — two fixed records overwritten in place |
| Camera settings backup | `a:\NOVACSnn.BIN` | `g9_camset.c` (`g9cs_save`) | **no** — single file, truncate-write |
| Camera's own settings | camera flash, at power-off | camera firmware | outside NOVA |
| Installer progress | `<data>/state/progress.json` | installer | yes (`os.replace`) |

## 2. Why the old design failed

- The filesystem has **no flush/fsync and no rename**; `fs_open(path,1,1)` truncates in place and
  `write_verified()` only reads back through the same cache.
- A save wrote `NOVA.NEW`, then `NOVA.CFG`, then deleted `NOVA.NEW`. A power cut after deleting the shadow could
  leave both copies invalid → defaults.
- `cfg_valid()` checked only the prefix and trailing `end\n`, with no content checksum.
- Changes are only written after a 2 s debounce and when safe gates pass (menu closed, not recording, not within
  4 s of a shutter press, shooting screen, not skipped/safe start). Powering off earlier loses the last change
  only — the old file is still there.
- A crash that happens before `NOVA.RUN` becomes `ready` costs exactly one skipped start (by design); the file is
  untouched and the next start restores everything.

## 3. Implemented: single-container `NOVA.SAV` (v4)

`a:\NOVA.SAV` is **one fixed 12288-byte file**, created once and never deleted, truncated or resized:

```
offset 0      record A (6144 bytes): 49-byte header + body + zero padding + last 4 bytes save time
offset 6144   record B (6144 bytes): 49-byte header + body + zero padding + last 4 bytes save time
header: "# NOVA v4 gen=xxxxxxxx len=xxxxxxxx crc=xxxxxxxx\n"
body:   human-readable text ("# NOVA ver2\n" ... "end\n"); len = body length; crc = CRC-32 over body
tail:   last 4 bytes: camera clock of the save, packed year-2000(7) mon(4) day(5) hour(5) min(6) sec/2(5),
        0 = unknown (old records); outside the CRC and display-only
```

- **Save** (`cfg_write_now`): builds a record with `cfg_gen + 1`, overwrites the **non-current** record in place
  (`p_file_update`: open existing read/write, seek to offset, write 6144 bytes; no create/truncate/remove), then
  reads it back in 128-byte chunks (`cfg_verify`). Only after verification is the new generation marked current.
  If the container is absent (first start or migration), it is created once with both records seeded equal.
- **Load** (`feat_load`): reads both headers, validates header / length / `\nend\n` / CRC of the higher generation
  first; an invalid record falls back to the other (`cfg_bad_mask`, note "Backup used"). Only if both are invalid
  is `cfg_load_result = -1` ("NOVA.CFG damaged") and the defaults are used; the file is kept. If `NOVA.SAV` does
  not exist, legacy `NOVA.CFG` / `NOVA.NEW` (v3 FNV sum or v2 `end\n`) are read once and never rewritten.
- **Reset** (`reset_files`): writes a default record with `cfg_gen + 1` into record A and verifies it, keeping the
  old record as a valid older copy until the next save. Busy card (`nova_fs_ok() == 0`) → `reset_pend` retries
  from `feat_autosave_tick`.
- **`NOVA.RUN`**: 16-byte fixed record at offset 0 of a 32-byte file via `p_file_update`.
- **Size**: new/changed configuration functions carry `__attribute__((minsize))`; `main` release still ends at
  `_end 0x90a800` (zero headroom).
- **Tests**: host `developer/host/simtest.c` `!sav` — first save creates 12288 B with two identical records;
  alternating saves keep size, increase generation; torn newest record falls back; both torn → defaults then
  recovery; legacy v3 migration; reset writes newer default without deleting the file (`sav: 0 failed`).

## 4. Open items (not regressions)

- Write gates are unchanged: P0-b (allow autosave with a menu open) needs device measurements of
  `nova_step_max[1]` and `cfg_stats[3]`.
- `NOVACSnn.BIN` still has no shadow copy.
- Power-cut injection tests in `emu_boot.py` / `emu_cfgrt.py` remain to be added; real-camera power-cycle testing
  is still required.
