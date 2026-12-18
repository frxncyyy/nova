# G80 postboot RAM dump — findings (2026-12-11)

Captured the G80 live postboot RAM over the service USB interface (`04da:2370`, read-only `0x5c` block read,
`installer/project/g80_ram_dump.py`), phys `0x920000..0x1520000` (12 MB), 0 failed blocks. File (gitignored):
`firmware/preserved/g80_postboot_ram.bin`, base `0x920000` (file offset = phys − 0x920000). Camera was in service
mode, idle.

## Live RAM vs the decrypted firmware components

| region | phys span | live vs static `*.plaintext.bin` | meaning |
|---|---|---|---|
| postboot1 | `0x920000..0xd20000` | **38.9%** match | `0x920000` holds compressed `"LOAD"` blobs, not running code |
| postboot2 | `0xd20000..0x1360000` | **99.8%** match | firmware component is placed **verbatim**; real runtime image |
| postboot5 | `0x1360000..0x1520000` | **19.0%** match | compressed `"LOAD"` blob, like postboot1 |

Both postboot1 and postboot5 start with the `"LOAD"` magic (`4c4f4144`) and ~7.0-bit entropy in both the static
file and the live RAM → they are **compressed container blobs**. postboot2 is not compressed: a ~5 MB contiguous
run of genuine ARM code sits at `0xd60000..0x1030000` (84–89% of words carry the ARM AL condition `0xE`, entropy
~5.8–6.2).

## Why this explains the unresolved postboot addresses

Unresolved postboot entries in `g80_gap.tsv` (136 total): postboot1 **100**, postboot2 **32**, postboot5 **4**.

- **postboot2 (32)** — the live dump matches the static image and is real ARM, so these are workable **offline**
  from the dump + the existing Ghidra exports (`g80_postboot2_{f2,bsim}.tsv`). Mostly `addr:ref` (23) + `addr:call`
  (9); the ref/data ones need bracket/interp resolution, not just function bsim.
- **postboot1 (100) + postboot5 (4)** — the `0x920000` service-mode-idle content is the **compressed loader blob**,
  not the postboot1 code that is actually executing during normal operation. The earlier Ghidra pass analysed the
  static component (wrong bytes for this region), which is why none resolved. Correct fix: a **normal-mode RAM dump**
  of `0x920000..0xd20000` taken while the camera runs normally (region-unlocked, `04da:2370` exposed on normal boot),
  so the running — decompressed — postboot1 is captured. Same read-only tool, no flash, no brick risk.

## Nuance on "service mode wipes RAM"

Partly true: postboot2 (main code) persists into service-mode idle; the postboot1 early-boot loader region at
`0x920000` does **not** hold its running form in idle. So the service-mode dump is authoritative for postboot2 but
not for postboot1/5.
