# Lumix Service Tools — Android companion for NOVA

A no-root Android companion app for the first step of the NOVA install on the
**DMC-GX80 / GX85 / GX7 Mark II** (MC262, firmware 1.2 and 1.3).

It talks to the service interface `04da:2370` over USB-OTG (standard
`UsbManager` host API — no root, no SDK-specific features, works on a plain
Android phone) and performs, in order:

1. **Facts** — read the firmware version word (`0x800A0002`, expect `0x0130`),
   the bank-area identity string (`0x5EA0`, 24 words, area `0x20`), and the
   battery halfword (advisory only).
2. **Guard** — read the 1 KiB key block at `0x8065B800` and classify it by SHA-256:
   - `2399a154…` → official Panasonic key block (stock) → patch is allowed
   - `272288e2…` → NOVA key already present → skip the patch
   - anything else → **stop**, nothing is written
3. **Calibration backup** — copy the 48 KiB of settings RAM at `0x8049000`
   (240 KiB of flash would not be recoverable by any tool today; this is the
   only volatile body data we take care of). Saved to
   `gx85_calib_latest.bin` (plus a timestamped copy), with incremental flush
   and resume if a long read is interrupted.
4. **Volatile pubkey patch** — write the 64-byte project P-256 public key
   (32 halfwords at `0x8065B9D2`) into **RAM**, verifying every write by ack and
   by a final key-block re-read. Nothing is written to flash by this app.

After the patch, the user confirms **PLAYBACK → Yes** on the camera and *the
camera's own updater flashes the signed package from the SD card* — the app
never participates in the flash.

## Hardware findings (all observed on a HONOR MBH-N49 OTG → DMC-GX85, Android 17)

These were hard-won on real hardware. They are encoded in the code and documented
here so nobody has to rediscover them:

- **The 0x40 class-specific control setup is required before every bulk
  transfer.** `UsbDeviceConnection` does not issue it (libusb does it implicitly).
  The setup carries no data; it just brings the pipe up. Skipping it makes the
  first bulk OUT fail with ret=-1.
- **The 1 KiB block read via op `0x5c` cannot be delivered atomically from
  Android.** Android rejects the 1030-byte IN transfer (observed: ret=-1 at
  1/1030), leaving the dispatcher mid-exchange and silent for the rest of the
  session. The workaround is 512 × 2-byte halfword reads via op `0x9b` — ~30 s
  per KiB, byte-identical output — used for the key-block guard and the 48 KiB
  calibration backup.
- **Writes are ack-verified and never blind-retried.** Each halfword write must
  come back with `0x08 00 ff 01` (op `0x01`); the word index only advances on a
  verified ack. A stall mid-patch is recovered by recycling the USB session and
  re-reading the word before deciding (landed / not / neither → stop).
- **The dispatcher wedges after ~10–15 minutes of continuous reads.** The app
  recovers by recycling the session and, for the backup, resuming at the first
  KiB not already on disk.
- **The camera's update dialog is opened by the SD card, not by this app — and
  suspends the USB service while open.** The patch must be applied on a normal
  boot with USB alive, then the user presses PLAYBACK → Yes. Volatile patch +
  camera-initiated flash is NOVA's own verified flow.

## Detection

The app never trusts VID/PID. Every Panasonic service port enumerates as
`04da:2370`, so the only safe identification is reading the bytes each firmware
is known to contain at known addresses:

- the version word at `0x800A0002` (`0x0130` = v1.3, `0x0120` = v1.2)
- an identity probe of the bank area

A camera that answers with neither is reported as UNKNOWN and nothing is written.

## Build and install

Requires JDK 17 and the Android SDK (compileSdk 34, platform 34+):

```bash
./gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Min SDK 21, target 34. Single APK, no dependencies beyond `androidx.core`.

## Usage

### On screen
Plug the camera in via USB-OTG and grant USB permission. Banner shows the detection result.

| button | effect |
|---|---|
| DETECT | read version + identity; remember the session for STATUS/RUN |
| STATUS | read-only facts: version, identity, battery (advisory), key-block state |
| RUN | facts → guard → backup → RAM pubkey patch (NOVA install step 1) |
| BACKUP CALIB | read-only: facts → guard → calibration backup only |

If a previous `gx85_calib_latest.bin` exists, RUN becomes patch-only (facts →
guard → patch), skipping the re-read of 48 KiB.

### External driver (adb / scripts)

The activity also handles `<receiver>` broadcasts without touching the screen:

```bash
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd detect
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd status
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd run
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd backup
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd patch
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd state
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd probe
adb shell am broadcast -a com.lumix.servicetools.CMD --es cmd loader
```

`state` dumps the camera-state words the stock updater gates on (read-only).
`probe` dumps program-RAM residency. `loader` reads the 5-word loader status
(`0x3F100`) and the 24-byte payload head (`0x800000`) written by the NOVA
SD-boot hook — expect `GXLD` magic when the hook is live.

## Safety and what it does not do

- **Volatile RAM only.** The pubkey patch writes into RAM. Powering the camera
  off (or booting in the stock loader) restores stock completely.
- **No flash writes.** The app never participates in the flash. The camera's own
  updater performs the SD-package flash after the user confirms.
- **Guards before any write.** The firmware version must be 1.3 and the identity
  must be GX80/GX85/GX7MK2, and the key block must classify as OFFICIAL. On
  anything else the app stops with nothing written.
- **The calibration backup is taken before the patch** so the 48 KiB of settings
  RAM has a known-good copy. It is the only part of the device whose data we do
  not fully own; keep it safe.

## Known limits

- **Halfword reads are slow** (~30 s per KiB). The 48 KiB backup is ~20–25 min.
- **The Android USB host API cannot do write queries atomically.** The
  halfword-write + ack check is the deliberate, hardware-proven substitute.
- **Battery halfword is advisory only.** It is read by NOVA through the block
  op; via halfwords it is unreliable on this device.
- **`gx85PatchOnly()` assumes an existing `gx85_calib_latest.bin`** — it
  deliberately does not re-read 48 KiB. If you have no backup, use RUN.
- **Not a flash tool.** If the camera has been flashed outside this flow you
  have left NOVA's supported path; the app will still work but the guards may
  fail.

## License

Contributed to the NOVA repository. Copyright and licensing are inherited from
the NOVA repository (see [`LICENSE`](../LICENSE)): MIT with the Commons Clause
(not for sale). The app deliberately carries no NOVA release binaries, no
firmware, and no third-party camera code.
