# Releasing NOVA (maintainer checklist)

Version numbers follow semantic versioning: `MAJOR.MINOR.PATCH`, with pre-releases like `0.9.0-dev`
or `1.0.0-rc.1`. Raise `--api-level` whenever the payload needs a newer loader on the camera
(the integer `loader_api_level` in `NOVA-MANIFEST.json`), and mention it in the changelog.

## 1. Build
- [ ] Clean build of the payload and data files (`mod/out/<build>/GX80LDR_nova.BIN`,
      `mod/out/card_<build>/NOVALUTS.BIN`, `THEME2UI.BIN`, `THEMEDCW.BIN`, optional `NOVALANG.BIN`).
- [ ] Test the build on a real camera: cold start, hold-MENU NOVA menu, S9 menu, a LUT from `LUTS\`,
      4K 24.00p and open-gate recording on a V60 card, webcam mode, DISP-at-power-on skip,
      start with the card removed (stock).
- [ ] Update with an existing `NOVA.CFG` from the previous release: settings still load.

## 2. Tests
- [ ] `cd dist && python -m unittest -v` passes.

## 3. Package
- [ ] Update `CHANGELOG.md` (move items from Unreleased, set the date, api level).
- [ ] Build the archive (fixed build date makes it reproducible):
      ```
      cd dist
      python make_release.py ../mod/out/<build> ../mod/out/card_<build> \
          --version X.Y.Z --api-level N --build-date YYYY-MM-DDTHH:MM:SSZ --out out
      ```
      Add `--include-luts` to ship sample LUTs, `--extra FILE` for per-language files.
- [ ] Note the printed SHA-256 (also in `out/NOVA-X.Y.Z.zip.sha256`).
- [ ] Rebuild once more with the same arguments and confirm the identical SHA-256.
- [ ] `python nova_card.py verify out/NOVA-X.Y.Z.zip`
- [ ] `python nova_card.py install out/NOVA-X.Y.Z.zip <real card>`, then `status`, then boot the camera.
- [ ] Unpack the zip by hand onto a second card and boot it (the manual path must work too).

## 4. Tag
- [ ] Commit the changelog; tag `vX.Y.Z` (signed tag if possible) on the commit the build came from.
- [ ] Record the tag, the build command and the SHA-256 in the release notes.

## 5. Publish
- [ ] Upload the zip with `python tools/release/publish_github.py X.Y.Z` (creates or updates the release for tag
      `vX.Y.Z` and fails unless `NOVA-X.Y.Z.zip` and its `.sha256` are really on the page). **A release without the
      zip has no NOVA in it**: the zips are not in git, so source users get the installer but nothing for the card.
      Also attach `nova_card.py` and `README.md` if wanted.
- [ ] Put the SHA-256 in the release notes and the changelog, so users can compare it.
- [ ] Build and publish the installers that carry this release: [developer/INSTALLER.md §15](../../developer/INSTALLER.md#15-releasing-the-installers) (four archives + `SHA256SUMS`).
- [ ] Announce; link `docs/installation-first-time.md` for new users.
