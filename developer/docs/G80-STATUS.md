# G80 port: feature status

Last updated: 2026-12-17. Branch `port/signature-resolver`. Published at `github.com/mockery903/nova`.

The one-app installer now installs, boots and removes NOVA end to end on a real G80 (verified 15 Dec): the card-boot
layout fix (stage-1 `GX80LDR.BIN` + `NOVAG80.BIN`), the layout-aware RAM-key apply, and per-model auto-copy of the
NOVA card files. 15 Dec: USB webcam works on a G80 (1920x1080, 30 fps).

17 Dec: **first G85 confirmed.** A tester's DMC-G85 (region PP, 0x122) installed with the installer and runs NOVA 1.0.4
("NOVA ready", menu on held MENU). Panasonic's G80/G81/G85 1.6 files are one file (same SHA-256); the camera only
takes it under its own model's name, which the installer now writes.

**Card mounted again while NOVA runs (G85 tester, 17 Dec; FIXED in 1.0.5-g80, verified on the owner's G80 17 Dec):** after a card swap,
NOVA did not start (no chip, MENU opens Panasonic's menu) until a battery pull or one start with DISP held. Most likely cause, in
the stage 1 (`src/g80_stage1.S`): on every card mount it undid the running NOVA's hooks and copied `NOVAG80.BIN` over
it *before* NOVA's entry could see its own task alive, so NOVA kept running without hooks. The stage 1 now checks the
journal's task first (`s1_alive`, same test as `unhook.h`) and, when NOVA runs, skips the unhook and the load and only
calls NOVA's entry (which puts back the bytes at 0x800000 and returns). Stage 1 grew to 484 bytes (limit 0x200, also
in `mkg80.py`'s `g80_s1orig.c`). The GX80 card dispatcher already had this check (`fwdisp.c`, "load NOTHING").
Verified on the G80 with 1.0.5-g80: normal start, card out and in with the camera on (NOVA keeps running), and card out
and in with the camera off (NOVA starts). In the last case the camera restarts once by itself before NOVA appears; not
yet checked whether stock firmware does the same after a card swap.

Status words:

- **Done**: works on a real G80.
- **Untested**: ported and builds, but not yet tried on a G80. The menu row shows an UNTESTED tag.
- **Soon**: can be ported, but has not been yet. The menu row is greyed out and shows SOON.
- **In progress**: someone is working on it now.
- **Not possible**: does not work on the G80, or is not needed there. The menu row is hidden.

The menu tags come from `developer/src/model_ui.c`. When a feature's status changes, update that table and this file together.

## Summary

| Status | Rows |
|---|---|
| Done | 14 features |
| Untested | 29 menu rows |
| Soon | 7 menu rows |
| Not possible | 1 row, plus 2 behaviours (see below) |

Firmware addresses in the compiled sources: 580 resolved, 131 still unresolved (`developer/tools/port13/g80_gap.tsv`). Most of the unresolved ones belong to the Soon features.

## Done (verified on a G80)

| Feature | Notes |
|---|---|
| Install (key flash, then loader flash) and SD loader | Two-stage flash. NOVA loads from the card at every boot. |
| Films, looks and Live LUT | Films are also in recorded video (verified 14 Dec). The live view during recording may look like the film is off; the file has it. |
| 29:59 recording limit removed | |
| Auto ISO limits (`g9_ae`) | ISO caps at the limit you set (tested at 800). |
| Folder and file name info (`g9_folder`) | |
| Hidden quality (extra Rec Quality modes) | G80 quality ids are the GX80 ids + 5. The names show the measured bitrates. |
| Hidden quality audio repair | Runs in the camera after a recording, or at boot for the last clip. |
| Rough grain | Colour is kept. JPEG only. |
| NOVA status chip | Uses the free-spot search on the G80. |
| Native WB / ISO / aperture / focus overlays | Work alongside NOVA. |
| Synchro Scan | Verified 17 Dec (Creative Video M, 1080 30p, 100 Hz against 50 Hz mains): no banding from 1/30 to 1/800. Two fixes: menu 1/125 reaches the camera as 1/120 (now matched within half a 1/3 step), and a frequency longer than one frame (1080 30p reads the sensor at 60 fps, so below about 60 Hz) now shows "too low for this mode, use … Hz or more" instead of being cut silently. Still off from 1/1000 up: the camera recomputes the line count there (G80 0x29b632). |
| Smooth ISO (Creative Video M) | Verified 18 Dec. Auto (NOVA meters, ISO 200 up to ISO Auto max.) and Manual (your ISO + EC, every click a smooth S-curve). With Synchro Scan the rear wheel is EC (1/3 EV a click, range set in the menu) and the shutter display holds 1/hz. EV and real ISO readout above the meter; the camera's own ISO is your setting, shown dimmed with a hollow SET tag. Recording: the camera's gain is 1 EV lower in record mode at the same ISO; NOVA passes that through in the same frame, so starting and stopping a recording changes nothing (siso28/29). |
| Live LUT long-list scrolling | Taken from upstream PR #33. Model-independent. Not yet tried on the camera. |
| Tone tuner, Colour mixer, WB warmth, WB tint | Verified 14 Dec. |
| Red frame while recording | Verified 14 Dec. |
| Film WB, Apply instantly | Verified 14 Dec. |
| Exposure comp. in M | Verified 14 Dec. |
| WB / style while recording | Verified 14 Dec (NOVA Fn page, last row). Needed the Fn-slot re-apply after recording. |
| L.Monochrome D in Photo Style | Verified 14 Dec. Works only with no film and no V-Log LUT loaded: a loaded film replaces the Photo Style curves (same as on the GX80). |
| Night mode | Verified 14 Dec, after fixing three firmware checks that read the wrong G80 addresses. |
| AF point scope | Verified 14 Dec, after fixing the magnification / position fields (+0x9c). The magnified view looks brighter than live view: probably the camera's own MF-assist behaviour (it does not simulate exposure); to confirm. |
| Operation lock (Lock DISP. / cursor keys / dials) | Verified 14 Dec. There is no on-screen sign that the lock is on; a toast or icon would help. |
| NOVA Fn (Fn1, WB: Daylight, Style: Vivid, Open NOVA) | Verified 14 Dec after two fixes: Fn table address and the G80's moved mode / WB / style fields. |
| USB webcam | Verified 15 Dec: 1920x1080 at 30 fps in the NOVA Webcam app (recording mode, live view, no HDMI cable). E2 USB reads reach 30 MB/s at 256 KiB chunks. Camera microphone (15 Dec): with the virtual HDMI attach the firmware's audio monitor (0xa0678 -> mon_out_rec_start) DMAs 48 kHz s16 stereo into ring 0x150f4500 (0x18000 B, write pointer 0x01d96da0); the PC follows it and serves http://127.0.0.1:8080/audio.wav, and picture + sound together at http://127.0.0.1:8080/obs for an OBS Browser source ("Control audio via OBS", ~0.1 s sound buffer). Verified in OBS 15 Dec. No camera code; no sound while recording. Notes below. |
| Webcam: camera HUD (experimental) | Verified 15 Dec on NOVA 1.0.3: the rear-screen info (mode, settings row, exposure row, Fn tabs, NOVA menu) over the webcam picture in true colours. The G80 draws no HDMI OSD in webcam mode, so the rear-screen OSD is used: 1024x768 surface, stride 4096 (hdr 0x164, UCAM_CAP_OSDSTR), pixels 0xRRGGBBAA (osd_flags bit 3), picture rectangle at LCD object +0x44/+0x4c. The PC overlays the whole 720x480 OSD when the picture is letterboxed (info rows sit in the bars), so the HUD is ~16 % flatter. Nothing is cropped: the camera draws its bottom bar to the LCD edge (OSD rows 424..474). The 1024x768 surface is the EVF size; rows/columns outside 720x480 hold stale EVF screens. With the eye at the EVF the layout is 1024x768 and the PC still shows only 720x480 (not handled). With the NOVA menu open the stream drops to ~11 fps |

## Untested (ported, needs a camera test)

Test each row on the G80. When it works, move it from `UNTESTED[]` in `model_ui.c` to this file's Done table.

| Row | How to test | Result (14 Dec) |
|---|---|---|
| Frame guide, Safe area | Works as designed. A line piece hides where it would cover the camera's own pixels, so with the camera's Guide Line on, whole pieces disappear. Possible improvement: shorter pieces, so the gaps get smaller. | Gaps (14 Dec) |
| Hue per colour | Colour mixer page: set Red hue to the maximum, shoot something red; it should turn orange or magenta | not clear |
| Look colour | Load a film; toggle Look colour on and off: on = the film's colours, off = tone only | **No visible effect** (14 Dec). Suspect: the G80 Photo Style tables hold more styles (Cinelike built in) |
| Texture (video / live) | High ISO (6400), record 2 clips: Texture off and on; compare on a PC (on = more detail and noise) | not yet |
| Auto level control off | Record a clip with loud then quiet sound; on = the quiet part stays quiet (no pumping) | not yet |
| Min. shutter speed, ISO Auto max. (video), Exposure offset adjust | Set a value and check the camera follows it | **Not working** (14 Dec): the patches are written (read live) but the camera does not follow them. Also said "v1.2 only" once (worked after a power cycle). Next: find which G80 code reads the Auto ISO table |
| Synchro Scan | Creative Video mode, flickering light | **Works** (17 Dec) up to 1/800; see above |
| Screenshot | Test builds only; not in the normal build | — |

### USB webcam port notes (15 Dec, now Done)

Every address the 1080p path calls, patches or reads was checked against the G80 disassembly (`fwdis.py` / `fwtwin.py`
/ `litvote.py` in `developer/tools/port13`), not taken from the resolver alone. Three resolver results were wrong and
are fixed in `g80_override.tsv`: the WLV start/stop callbacks (0x1e7281 / 0x1e7283), the condition flags
(0x1d9d03c = base + 0x38) and two bitmasks that were rewritten as addresses. Found by hand: memory-block list
0x3e01ea0, allocator vtable 0x6f9f08, HPD site 0x22ee04 (+ byte 0x1f8113d), output-format selector 0x2a1dfa,
mode-switch follow-up 0x26ffbe. G80 layout differences handled in `usbcam.h` (`UCAM_DSH` etc.): display-object fields
from 0xa0 sit 8 bytes later, the layer record is one word longer (9-word encoder descriptor, buffer object at +0x30),
and the patch sites have G80 original bytes. The PC app needs no change (no model check; the header scan covers
0x822000..).

Checked on top of the addresses: the encoder job callee (0x2e92ea: job 0x30 bytes, 0x24-byte descriptor copy, buffer
object at +0x28), condition 2 (raised and cleared by the same TV-attach code, 0x14f23a = v12 0x12e8c2), and the
second HDMI predicate the state machine uses (0x2a0414 -> 0x233338). That one is NOT G80-only: it is the twin of
v1.2 0x2895d0 -> 0x21de1a, which the GX80 port never forced either (the G80 version adds one tail check).

Camera test 15 Dec: all risks below cleared (stream ran at 1080p30, no freeze).

Risks before the camera test:

- **R1 work area and its uncached alias.** The ring and the 4 MiB output buffer use 0x0c000000.. (written through
  0x1c000000..) as on the GX80. Offline evidence only: the postboot1 memory tables hold the same R1 constants in the
  same order, and both firmwares load the same spread of 0x1c... literals. The block-list guard (now at the G80
  address) stops the stream if the camera claims that memory. If the camera freezes at the first frame, suspect this.
- **Transport.** The PC reads frames with the firmware's CBW E2 command (G80 handler 0x13b42ae, exact twin) and writes
  commands with op 0x9c. 0x9c is proven in normal mode on the G80 (installer RAM-key step); E2 has not been run on a
  G80 yet. Read-only check first: `python webcam/engine/e2bench.py` (camera on, NOVA loaded). Ran 15 Dec: 6.3 MB/s at
  16 KiB chunks, 30.4 MB/s at 256 KiB.
- **Recovery.** A freeze is RAM-only: battery pull. Pull the SD card to boot stock.

## Soon (portable, not ported yet)

| Feature | What is missing | Estimate | Notes |
|---|---|---|---|
| Camera menu theme (**In progress**) | Found by content in live G80 RAM: palette `PAL_SRC` 0x6f6a00 (verified live), descriptor 0x6f6f00 (320 colours; the GX80 has 303, so colour indices need checking), widget tables `WTAB_LO` 0xb1f4ec / `WTAB_HI` 0xb213ac (same 0x1ec0 gap as on the GX80). Still open: `SET2`/`SET3` pointer tables, the renderer RAM `PAL_CUR`/`PAL_LIVE`/`PAL_LIVE_PM` (needs a normal-mode RAM read on the camera), and 13 layout code patches in postboot1. The G80 orders that code differently, so each patch site needs finding by hand (for example, the stock word for v1.2 0xa588c4 is at G80 0xa31092, not the portmap's 0xa3107e). Plus a RAM home for the 120 KiB image pool. | ½–1 day left | Plan: port the colours first, then the layout patches. The pool cannot go in high RAM: that space is live firmware in normal mode. |
| Save / restore camera settings (with Check file, Delete file) | The layout of the settings block the camera saves to flash. Check file and Delete file act on the saved file, so they wait for this | ½–1 day | The block is written to flash, so test carefully. |
| 4K 24p, Open gate, Ultraviolet | The G80 has native 4K 24p, including 24.00p (encoder table in RAM at 0x1d89cfc.., w7 = 4). What is left is full width (no crop) and the 4:3 open gate. Settings fields read live on 14 Dec: Rec Quality S+0x276 (4K 24p = 0x2d, FHD 30p = 0x14, saved copy 0x400fe), Aspect S2+0x3c6 (0x100 = 4:3, 0x300 = 16:9), Rec Format S+0x1f8 (5 = MP4, 0 = AVCHD). Matches on the G80: sensor window movw 0x14321e..0x14323a (byte-identical), 4 timing words. Still missing: the key -> engine mode mapping. The G80 has no (key, mode, mode) table: not in any image, and not in live RAM 0xb60000..0x1200000 (read 14 Dec). Postboot2 loads at 0xd20000 like the GX80, but the G80 replaced the GX80 lookup at pb2 0x2be44 with different code (twin area pb2 0x2b4fc), so this needs decompiling the G80 movie-key path, the timing and LVM rows (the G80 has extra rows, so the indices shift), and 6 code sites that map to unrelated code. The build refuses to patch (commit 6d1b837). | 2–4 days, with several camera tests and some crash risk | Upstream PRs #18, #20 and #29 (GX85 open gate) become usable once these are found. |
| Camera ISO display shows the real ISO (Smooth ISO) | Hook the code that DRAWS the native ISO numerals and give it NOVA's real ISO. Writing the setting byte S_ISO (S+0x1ee) is not an option: the camera adopts it into its exposure (hardware 18 Dec: written 1600 at a set 800, live gain went to 1600 until the camera restored it). Setter 0x2f79b0 writes 0x40076 and S_ISO. S_ISO readers in the image: 0x241dd0, 0x2a4fe4, 0x2decc4, 0x2e2b9c, 0x2f7002, 0x39f680, 0x39fdb2, 0x3b1616, 0x3b175c, 0x3b17c4, 0x243b1c, 0x38d3e2, 0x39d6ac, 0x3b1650, 0x3b193e, 0x3b195a, 0x3dd1e2, 0x3eacf0. 0x3eacf0 sits in 0x3eab9e (a switch on an item id, callers 0x3d85bc..0x3dc7b4): looks like Quick-menu code, not the live view. The draw path is not found yet. Interim: the camera's ISO is dimmed with a hollow SET tag (mock-up C, 18 Dec). | 2–4 h of disassembly, 2–3 camera tests | Backlog (user, 18 Dec). |
| 4K bitrate (experimental) | Encoder tables | — | Low priority. The same experiment left a GX80 in a lasting failure state. |

## Not possible

| Item | Why |
|---|---|
| Cinelike D / V in Photo Style (row hidden) | The G80 already has Cinelike D / V built in, and NOVA's rewrite would hit G80 firmware data. |
| Lumix grain type | On the G80, grain never passes through the blend call that Lumix grain replaces, so the G80 offers Rough grain only. A new hook point might work (2–4 h, uncertain). |
| Playing Hidden quality clips back in the camera | Tested: LPCM audio fails the camera's playback check, and ALL-I clips without audio pass the check but crash the decoder. The clips play on a computer. Not tried yet: patching the check for long-GOP Hidden clips only. |

## Upstream pull requests reviewed (2026-12-14)

| PR | Use for the G80 |
|---|---|
| #33 Favourites + Live LUT scroll fix | Scroll fix taken. Its camera-style crash fix was already here. Favourites: optional feature, not taken. |
| #29 UI and features (C-Log 1, Sim ND, LUT categories…) | Large and GX85 v1.3-specific in places. Not taken yet. |
| #18, #20 Open gate on the GX85 | Reference for porting Open gate after the G80 sensor tables are found. |
| #11, #8, #7, #12, #16 | Installer, languages, docs. Not about the G80. |

## Beta install (path B: G80 in the installer app)

Goal: a beta tester installs without the command line, and no copyright-sensitive file is shared. Two tiers of
shareability: (1) the NOVA payload is the team's own code, freely shared; (2) Panasonic's official G80 firmware the
tester downloads themselves. The G80 AES content key (MC361) is not part of this repository: the installer reads it
from a local file, `g80_aes5.key` (32 hex characters), in `installer/project/keys/` or `~/.nova/` (targets.json `aes5`).
It is recoverable read-only from any G80 over USB.

| Phase | What | State |
|---|---|---|
| 1. Per-model key from a local file | A firmware profile with an `aes5` block builds packages with a content key. The G80 key comes from a local `g80_aes5.key`. Every later camera (TZ90/GX7/GF7) reuses this seam. | Done |
| 2. G80 firmware profile in targets.json | The G80 (MC361, v1.6) profile: version word, identity, packages (`key`, `loader6`), routes, settings/battery/block addresses. Block SHAs captured from live reads. | Done |
| 3. G80 install flow | The G80 writes the project pubkey into RAM at the update prompt in normal mode. The RAM-key apply locates the official key at either boot-layout offset (0x1ce/0x2ce). | Done, verified on a G80 (15 Dec) |
| 4. Uninstall / recovery | Back-to-Panasonic path (restore package). | Done, verified on a G80: a full install → boot → remove → stock cycle ran 15 Dec. Pull the card to disable instantly (no flash). |

G80 key: the MC361 content key is not in this repository (local file `g80_aes5.key`). The 32-hex strings in
targets.json are firmware SHA-256 hashes, not keys. See `installer/project/keys/README.md`.
