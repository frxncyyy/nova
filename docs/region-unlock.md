# Removing the regional video restrictions (region unlock)

[Home](../README.md) · [First-time installation](installation-first-time.md) · [Using NOVA](using-nova.md) · [Features](features.md) · [Webcam](webcam.md) · [Troubleshooting](troubleshooting.md)

Panasonic ships the same hardware and firmware across regions (GX80, GX85, GX7 Mark II), then locks frame rates, menu
languages, and normal access to the USB service interface according to the camera's initial-settings area flag.
Cancelling that lock through Panasonic's built-in service key sequence lifts those restrictions without modifying
firmware.

**I strongly recommend doing this before installing NOVA**, especially if you plan to use **NOVA Webcam**:

- **Plug-and-play USB (`04da:2370`):** on a stock retail camera, Panasonic hides the USB service interface unless you
  hold **PLAYBACK + AF/AE LOCK + RIGHT** every time you switch the camera on. After the region unlock, `04da:2370` is
  available on every normal power-on – which makes first-time installation, any future troubleshooting, and **NOVA
  Webcam** much simpler (no button combo every time).
- **1080p 30 fps webcam & 30p/60p video on PAL bodies:** European / PAL bodies (GX80 `EG`, `EB`, `EF`, `EC`, `EP`,
  `GC`, `GK`, `GN`, etc.) gain **30p and 60p** recording modes (`4K 30p`, `FHD 60p`, etc.) in place of 25p/50p. That
  also lets [NOVA Webcam](webcam.md) run at a full **30 fps** instead of 25 fps.
- **All built-in menu languages:** region-locked bodies (such as the Japanese GX7 Mark II, which normally offers
  Japanese only) gain the full built-in language list in *Setup → Language*.

If you prefer not to do the region unlock, NOVA still works fine – you will simply need to start the camera in
**temporary service mode** (mode dial on **P**, hold **PLAYBACK + AF/AE LOCK + RIGHT** while switching on) whenever
you connect it to the NOVA Installer or NOVA Webcam.

---

## Other details to know

- **29:59 recording limit:** on European bodies with the hardware region latch, cancelling the initial-settings lock
  alone does **not** remove the 29 min 59 s recording cap. Use NOVA's **Video → Remove 29:59 limit** option for that.
- **Shutdown screen and Setup menu:** after unlocking, the camera briefly flashes a yellow exclamation mark (**!**) on
  the screen when powered off instead of the `LUMIX` logo, and an extra **ROM BACKUP** entry appears at the bottom of
  the *Setup* menu. Both are completely normal signs of the unlocked state.

---

## Step-by-step procedure

Before you start: insert a charged battery and an SD card, and switch the camera **OFF**.

### 1. Enter temporary service mode

1. Turn the mode dial to **P**.
2. Press and hold all three buttons at the same time:
   - **PLAYBACK**
   - **AF/AE LOCK**
   - **RIGHT** (on the D-pad)
3. While holding all three buttons down, switch the camera **ON**.
4. Release the buttons once the camera finishes starting up.

### 2. Save the unlocked state

1. Press **PLAYBACK** to enter Playback mode.
2. Press and hold both buttons at the same time:
   - **AF/AE LOCK**
   - **UP** (on the D-pad)
3. While holding both buttons down, switch the camera **OFF**.
4. A yellow exclamation mark (**!**) flashes briefly on the screen before power-off. That confirms the regional lock
   has been cancelled.

### 3. Verify

1. Switch the camera **ON** normally.
2. Open *Motion Picture → Rec Quality*: PAL cameras now list **30p / 60p** modes (for example `4K 30p`, `FHD 60p`).
3. On Japanese bodies, open *Setup → Language* to select another language.

---

## Safety notes

- **Do not hold Fn1 + Fn2 at power-on.** That enters Panasonic's factory adjustment sequencer, which writes calibration
  EEPROM and is meant for factory jigs only.
- **Leave `Setup → ROM BACKUP` alone** unless you only want a read-only settings dump (`DSC→SD`). Never run
  `SDALL→DSC`, `ADJFLAG`, or `WBADJ`.
- **NOVA compatibility:** NOVA and the NOVA Installer work with or without the region unlock.

---

## Reverting to the factory region lock

If you ever want to restore the original region lock and the normal `LUMIX` shutdown logo:

1. Switch the camera **ON** with the mode dial on **P**.
2. Hold **MENU/SET + RIGHT** (on the D-pad) while switching the camera **OFF**.
3. The **INITIAL SETTINGS** area-selection screen appears.
4. Press **DISP** once to disable【Strict】mode.
5. Pick your original area code (for example `EG` for Europe)
6. Press **RIGHT** on the D-pad twice to confirm.

> **Note:** selecting an area in *INITIAL SETTINGS* resets camera settings to factory defaults and re-enables the
> regional restrictions (including hiding `04da:2370` on normal boots).
