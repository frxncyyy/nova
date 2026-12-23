# Using NOVA

[Home](../README.md) · [First-time installation](installation-first-time.md) · **Using NOVA** · [Features](features.md) · [Webcam](webcam.md) · [Languages](languages.md) · [Troubleshooting](troubleshooting.md)

This guide assumes your camera has already been prepared once (see the
[first-time installation](installation-first-time.md)). Everything below is just files on the SD card.

---

## What you need

- A GX80 / GX85 / GX7 Mark II that has been **prepared for NOVA** (once).
- The **NOVA release** for your camera ([Download](../README.md#download)).
- An **SD card**. Any card is fine for photos and normal video; for the higher bitrates use a **V60 or faster** card.
- A computer with an SD card reader.
- *Optional:* Python 3.8 or newer, for the `nova_card.py` helper that checks every file for you.

## Installing NOVA on the card

A NOVA release is one archive, `NOVA-<version>.zip` (for example `NOVA-1.0.0.zip`). Installing and updating work the
same way.

### The easy way: unpack by hand

1. Put the SD card in your computer.
2. Unpack **everything** in the archive to the **top level of the card** – not into a folder. Afterwards the card
   looks like this:

   ```
   DCIM\               your photos and videos (made by the camera)
   GX80LDR.BIN         NOVA loader (picks firmware 1.2 or 1.3)
   NOVA12.BIN          NOVA for firmware 1.2
   NOVA13.BIN          NOVA for firmware 1.3
   NOVALUTS.BIN        films and built-in LUTs
   NOVALANG.BIN        translations
   THEME2UI.BIN        menu theme
   THEMEDCW.BIN        menu theme
   NOVA-MANIFEST.json  list of files and checksums
   README.txt          short instructions
   LUTS\               your own LUTs (optional, you create this folder)
   NOVA.SAV            your settings (NOVA creates it; old NOVA.CFG/NOVA.NEW are read once when upgrading)
   ```

3. Eject the card safely, put it in the camera and switch on.

### The careful way: `nova_card.py`

`nova_card.py` (in `tools/release/`) uses only standard Python. It checks the archive, backs up what is on the card,
copies the new files and reads every file back.

```
python nova_card.py verify  NOVA-1.0.0.zip
python nova_card.py install NOVA-1.0.0.zip E:\              (Windows: the card's drive letter)
python nova_card.py install NOVA-1.0.0.zip /Volumes/LUMIX   (macOS)
python nova_card.py install NOVA-1.0.0.zip /media/you/LUMIX (Linux)
```

| Command | What it does |
|---|---|
| `verify <zip>` | checks every file in the archive |
| `install <zip> <card>` | checks, backs up to `NOVA-backup/<date-time>/`, copies, reads back. Never touches `NOVA.SAV`, an old `NOVA.CFG` or `LUTS` |
| `status <card>` | shows the installed version and whether every file is intact |
| `remove <card>` | moves NOVA's files to `NOVA-removed/<date-time>/`; photos, videos and `LUTS` stay (`--keep-settings` keeps `NOVA.CFG`) |

For safety it only writes to a folder that contains `DCIM` (a camera card). On a brand-new card, take one photo
first. `--dry-run` shows what would happen; `--force` skips the card check.

## First start

1. Put the card in and switch on. The camera starts as usual.
2. A small chip shows **"NOVA ●●○ starting"** and then **"✓ NOVA ready"** for about two seconds, then fades away.
   (You can change this in *Interface > Start-up indicator*: Off, LED, Screen, LED + Screen.)

<p>
  <img src="images/screens/startup-starting.png" alt="Live view with the NOVA starting chip" width="45%">
  <img src="images/screens/startup-sequence.png" alt="The four stages of the start-up chip" width="30%">
</p>

## Opening the menus

| You want to… | Do this |
|---|---|
| open **NOVA's menu** | **hold MENU/SET** (or DISP. / Fn1: *Interface > Open NOVA with*) |
| open the **film shelf** directly | **hold** the key set in *Interface > Open Film with* |
| open **Live LUT** directly | **hold** the key set in *Interface > Open LUT with* |
| open the **S9-style menu** | short **MENU/SET** press, when *Interface > Menu style* = *Lumix S9* |
| open the **camera's normal menu** | short **MENU/SET** press, when *Menu style* = *NOVA* (the default) |
| peek at the picture while adjusting | **DISP.** inside NOVA's menu |
| close | half-press the shutter, or the **×** in the corner |

**Touch:** tap a row, drag to scroll, swipe in from the left edge to go back. Numbers open a sheet with large
− / + buttons and a slider (hold − or + to repeat).

<p>
  <img src="images/screens/home.png" alt="NOVA home screen" width="45%">
  <img src="images/screens/adjust-sheet.png" alt="Adjust sheet with large buttons" width="45%">
</p>

### NOVA's menu at a glance

| Tile | What is inside |
|---|---|
| **Film** (left) | the film shelf, fine-tune, grain, tone tuner, colour mixer |
| **Live LUT** | Real-Time LUTs: built-in and your own `.cube` files |
| **Video** | 29:59 limit, hidden qualities, 4K bitrate, open gate, 4K 24p, Synchro Scan, audio |
| **Exposure & Focus** | EC in M, Auto ISO limits, minimum shutter speed, exposure offset, AF point scope |
| **Overlays** | frame guides, darkening outside the frame, safe area |
| **Interface** | language, menu style, start-up indicator, touch, night mode, NOVA Fn, apply at start-up, camera menu theme |
| **Tools** | NOVA settings, reset, USB webcam, save / check camera settings |
| **About** | NOVA version, firmware, shutter count |

### Favourites

Keep the films and LUTs you use most at the top:

- **Films** – press **Fn1** on the shelf or on the detail page, or the **Fav** button on the detail page. The film
  appears on the **FAV** tab in front of *Colour, Slide, B&W, Cine…*; with nothing loaded yet, NOVA opens that tab
  first.
- **LUTs** – press **Fn1** on a row, or the **Favourite** button under the colour chart. The LUT appears in the
  **FAVOURITES** group at the top of the list, and stays in its own group as well.

Press the same key or button again to remove it.

### The S9-style menu

Switch it on in *Interface > Menu style > Lumix S9*. Then a short MENU press opens one menu for **all camera
settings** (tabs Photo, Video, Custom, Setup, Playback), a **NOVA** tab and **My Menu**. Settings that need the
camera's own screen (for example Photo Style) open that screen and come back to the same row.

<p>
  <img src="images/screens/s9-photo.png" alt="S9-style menu, Photo tab" width="45%">
  <img src="images/screens/s9-mymenu.png" alt="My Menu" width="45%">
</p>

## Settings

NOVA **saves your settings automatically** to `NOVA.SAV` on the card, a couple of seconds after a change, once the
menu is closed. You never need to save by hand. `NOVA.SAV` is one fixed-size file with two complete copies inside;
each save overwrites the older copy in place, so the file is never deleted or resized.

- **Keep settings when updating:** do nothing; releases never contain `NOVA.SAV`.
- **Same settings on another card:** copy `NOVA.SAV` over.
- **Reset everything:** *Tools > Reset NOVA settings* (it asks first), or delete `NOVA.SAV` on the computer.
- Files named `NOVA.RUN` and `NOVACS01.BIN`, `NOVACS02.BIN`, … also belong to NOVA. Leave them.
- From an older NOVA there may still be `NOVA.CFG` and `NOVA.NEW`: NOVA reads them once when `NOVA.SAV` does not
  exist yet and creates `NOVA.SAV` on the next save. They are then ignored and can be deleted.

Video modes (open gate, 4K 24p, hidden quality, 4K bitrate) are re-applied at start-up only if the camera is set up
for them; otherwise they stay off and NOVA shows a note.

## Updating

> [!WARNING]
> **This build is an upgrade only.** Install NOVA with the **original installer** first, then replace the files on the
> card with this release. **It has not been tested on a camera running firmware 1.2 — install it at your own risk!!!**

1. Download the new `NOVA-<version>.zip`.
2. **Drag its files onto the SD card** and let the computer replace the old ones (or run
   `nova_card.py install`).
3. Done. Your settings and your `LUTS` folder are kept. You never need the installer again for updates (it carries
   the NOVA release that was current when it was built, so a newer release is simply copied to the card).

## Turning NOVA off

- **For one start:** hold **DISP.** while switching on. Next time NOVA is back.
- **Completely:** take the card out, delete or rename `GX80LDR.BIN`, or run `python nova_card.py remove <card>`.
- **For good, with Panasonic's firmware back:** open the installer and choose **Remove NOVA**
  ([how](installation-first-time.md#removing-nova)).

NOVA itself never stores anything in the camera, so switching it off needs nothing more. Only the one-time
preparation changed the camera's firmware, and *Remove NOVA* undoes that.

## If a start goes wrong

If a start with NOVA does not finish (the camera froze, the battery was pulled), the **next start skips NOVA** so the
camera starts normally. The start after that tries NOVA again and says so in the chip. See
[Troubleshooting](troubleshooting.md).
