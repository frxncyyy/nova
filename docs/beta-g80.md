# Trying NOVA on the G80 / G85 (beta)

This is a free community project. It is not from Panasonic, and Panasonic does not support it. It changes the
camera's own software. There is a real risk: if the camera loses power while it is updating itself, it can stop
working for good, with no known way to fix it. Only try this if you are comfortable with that.

Right now this is a small test with a few G80 owners. The G85 and G81 are the same camera inside but are not
confirmed yet: tell us how it goes. It is not open to everyone yet.

## Before you start, you need

1. **Panasonic's own update file for your camera.** You download this yourself from Panasonic's website
   (search for "DMC-G80 firmware", "DMC-G85 firmware" or "DMC-G81 firmware"; version 1.6) and unpack it to get
   `G80__V16.bin`, `G85__V16.bin` or `G81__V16.bin`. The three are the same file with a different name, so any of
   them works, and the app writes it to the card under your camera's own name. You do not rename anything. We never
   give you Panasonic's file — you get it straight from them.
2. **The NOVA release for the G80**, `NOVA-1.0.6-g80.zip` (or newer), from the
   [Releases page](https://github.com/mockery903/nova/releases). Put it in the app's `data/nova/` folder
   (`installer/data/nova/` in the source). Without it the camera gets ready for NOVA but starts with Panasonic's
   software. Do not build NOVA yourself: only the released files are tested on a camera.
3. **A full battery**, the camera's USB cable plugged **straight into the computer** (not through a hub or dock),
   and a memory card you have formatted in the camera.
4. **The G80 key file**, `g80_aes5.key`, in `installer/project/keys/` or `~/.nova/`. It is not part of this
   repository; see `installer/project/keys/README.md`.

## Installing

The installer app does all of this for you. Start it and follow the screens:

1. Start the app. It looks at your camera and tells you what it found. It does not change anything yet.
2. It asks for the Panasonic file you downloaded. If you pick the wrong one, it tells you plainly and lets you try
   again.
3. It gets the update ready on your computer, then guides you through two updates on the camera, one screen at a
   time. **Never unplug or switch off the camera while it is updating.**
4. When it finishes, it copies NOVA onto the memory card. The camera starts up with NOVA.

**Already did the camera updates but it still starts like a normal camera?** Then the NOVA files are missing from
the card. Unpack `NOVA-1.0.5-g80.zip` and copy every file except `README.txt` and `NOVA-MANIFEST.json` to the top
level of the card (next to the `DCIM` folder). Then switch the camera on.

## Going back to normal

Start the app and choose **"Remove NOVA"**. It checks the camera, asks for the same Panasonic file, and guides you
through one update on the camera. When it finishes, the camera starts with Panasonic's own software again, exactly as
it came. You can install NOVA again any time.

(Install and removal have both been run end to end on a real G80. Disabling NOVA without any flash is even simpler:
take the memory card out, and the camera starts with Panasonic's software.)

## What works so far (G80)

Confirmed on a real G80:

- **Install, start and remove** NOVA with the app; disable any time by taking the card out
- **Films, looks and Live LUT** (also in recorded video)
- **Tone, colour mixer, white balance** tweaks, and changing them **while recording**
- **Auto ISO limits**, extra recording-quality modes, folder/file naming
- **Night mode, AF point scope, operation lock, NOVA Fn button, recording frame**
- **Rough grain** (JPEG), **L.Monochrome D**
- The **29:59 recording limit** is removed

Not ready yet (greyed out or tagged UNTESTED in the menu): the camera menu theme, save/restore camera settings,
USB webcam, and 4K 24p open gate. Some rows are **ported but not yet camera-tested** — they carry an UNTESTED tag;
please report what you find.

Not available on the G80 (the camera already has them, or they cannot be done): Cinelike D/V photo style, the Lumix
grain type (the G80 does Rough grain only), and playing the extra-quality clips back in the camera (they play on a
computer).

Full technical detail, kept by the developers: [../developer/docs/G80-STATUS.md](../developer/docs/G80-STATUS.md).
