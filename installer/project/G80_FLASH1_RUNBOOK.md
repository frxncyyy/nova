# G80 flash 1 (`key`) — manual runbook

Flashes official G80 firmware + the 64-byte project public key: the minimal, reversible first flash. After it, the
camera accepts project-signed packages (needed before `loader6`/NOVA). **This writes internal firmware — it is the
genuine brick-risk step. Do not start without a full battery, and never interrupt power during the write.**

Prepared artifact: `firmware/preserved/sdcard/G80__V16.bin` (sha256 `c41c83f11a40f673cc92f69ec4869d20a03e53c6d12b42fcd89f036ce52a7d17`).

## Preconditions (all required)

- G80 **region-unlocked** (so `04da:2370` is live in normal mode, where the update prompt appears). Confirmed on this camera.
- **Full battery.** The installer-equivalent rule: never flash below full; power loss mid-write can permanently brick.
- WinUSB bound to `04da:2370` (already done on this camera).
- SD card formatted **in the camera**.

## Why the ordering matters

The stock updater verifies the package signature with the key in RAM at the moment you choose **Yes**. We write the
**project** key into RAM over USB *after* the update prompt is showing and *before* you confirm, so the unchanged
updater accepts the project-signed package. A battery pull erases the RAM key (reversible until you confirm).

## Steps

1. Copy `G80__V16.bin` (the prepared artifact above) to the **root** of the camera-formatted SD card. Nothing else on the card.
2. Put the card in the camera. Connect USB straight to the computer (not a hub). Confirm the battery is full.
3. Power the camera on normally (region-unlocked → `04da:2370` is up). Press **PLAYBACK**. The camera shows
   **"update firmware?"**. **Do not choose Yes yet.**
4. On the computer, verify the camera is in the expected state (read-only):
   ```
   py -3 installer/project/g80_pubkey_patch.py --inspect --image firmware/preserved/g80_decrypted/program.plaintext.bin
   ```
   Expect `state: official`. If anything else, **stop** — do not proceed.
5. Write the project key into RAM (reversible; guarded):
   ```
   py -3 installer/project/g80_pubkey_patch.py --apply --image firmware/preserved/g80_decrypted/program.plaintext.bin
   ```
   Expect `APPLIED, verified`. If it does not say that, **stop** and pull the battery (restores the official key); do not confirm on the camera.
6. On the camera, choose **Yes**. The progress bar fills and the camera restarts by itself.
   **Do not touch anything, do not remove power, until it has fully restarted.**

## After it restarts

- The camera now trusts the project key (in flash). Flash 1 is done.
- Verify (read-only): rerun the `--inspect` from step 4 against a fresh boot; the key block should now read `custom`
  from flash (no RAM write needed).
- Reversible with the official firmware (the `identical`/Remove-NOVA path) **as long as the camera still boots and
  accepts updates**.

## If the camera does not show the update prompt (step 3)

Harmless — the camera simply did not recognise the file. Try the filename alternates (the camera validates by the UPD
header's `MC361` model, not strictly the name): keep the `.bin` on the card; if still not offered, the normal-update
scanner may want the boot-path name instead — rename a copy to `MC361.upd` or `MC361e.upd` (the §8 boot-update path,
which also skips the version check). A wrong name never harms the camera.

## Risks, plainly

- **Power loss during step 6 = permanent brick.** Full battery, no interruption.
- Small chance of accepted-but-broken (very low for a 64-byte key-only delta). Recovery is Remove-NOVA, only if the
  camera still boots.
- Everything before step 6 is read-only or RAM-only (reversible by a battery pull).

---

# Flash 2 (`loader6`) — after flash 1 succeeds

Flashes official firmware + project key + the SD-loader hook. After this, the camera runs `a:\GX80LDR.BIN` from the
card at boot (that file is the NOVA payload). **Same brick-risk as flash 1: full battery, never interrupt the write.**

Prepared artifact: `firmware/preserved/sdcard-loader6/G80__V16.bin` (sha256 `7e8b37ef00949e8ade983d9608b412704300a9e773c0f8dc5afffe1a11b9f09c`).

Simpler than flash 1 — **no RAM key needed** (the project key is already in flash from flash 1), so no USB step during the flash.

1. Copy the **loader6** `G80__V16.bin` (the artifact above) to the root of a camera-formatted SD card.
2. Card in camera, full battery. Power on, press **PLAYBACK** -> "update firmware?".
3. (Optional read-only check that the camera is keyed: the `--inspect` from flash-1 step 4 should read `custom`.)
4. Choose **Yes**. Wait for the full restart. **Do not interrupt power.**

After it restarts, the camera will try to load `a:\GX80LDR.BIN` at boot. With no (or a bad) `GX80LDR.BIN` on the card,
the loader falls through to normal boot (the blob tail-calls the original function) — so the camera still boots without
NOVA. The NOVA payload itself (`GX80LDR.BIN` built for G80) can then be iterated on the card safely: a bad payload
never bricks, just pull the card.
