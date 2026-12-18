# G80 `key` bootstrap flash — preparation (2026-12-11)

Goal: let the installer perform **flash 1 only** on the G80 (official firmware + the 64-byte project public key),
the minimal, most stock-like, reversible first flash. This records what is pinned, what still needs a live USB read
or RE, and the safety model. **No flash is performed by this document.**

## Pinned (computed offline, authoritative sources noted)

| field | value | source |
|---|---|---|
| model | `MC361` | UPD header `bytes[12:28]` |
| official firmware | `G80__V16.bin`, 76730368 B, sha256 `49aa4cc9d1a511198749c8de5f1a48212f7bec8739ffe913c0c77b4f7f8c8c6e` | the file |
| key package | `g80_v16_key_v161_signed.bin`, 76730368 B, sha256 `c41c83f11a40f673cc92f69ec4869d20a03e53c6d12b42fcd89f036ce52a7d17` | `g80_build_key.py` (deterministic) |
| pubkey offset in `program` component | `0x67e2ce` (unique 64-byte match) | decrypted program component |
| `ram_key.key_addr` (live-RAM pubkey) | `0x69e1ce` | `g80_pubkey_patch.py` (confirmed on camera) |
| `blocks.key.addr` | `0x69e000` (1 KiB block, key at +`0x1ce`) | — |
| `blocks.key.official` sha256 | `1d20b9a5987477d64ae26c50d08546ea7ac7dd748f8517e09af8a6d422579338` | `g80_ram.bin` live block |
| `blocks.key.custom` sha256 | `e1698c8e7f5506ade06807b49866bce2ad81d30e1dea4280e7f3960d95762337` | live block + project key |
| header version bump | word `0x0160`→`0x0161` at header `0x1c` and mirror `0x2bc` (low byte `0x60`→`0x61`) | UPD header |
| update filenames (format strings in program) | boot path `a:\MC361.upd` / `a:\MC361e.upd` (the §8 version-check-skipping path); normal path prefix `G80__` | program `0x17a44c`, `0x52f30` |

The key-package header+directory diff (`0x1c`, `0x40-0x43`, `0x220-0x25f`, `0x2bc`, `0x41c-0x43b`) matches the shape of
the maintainer's emulation-validated, real-flashed GX80 package byte-for-byte.

## The RAM-key guard (safety-critical, verified)

Flash 1 only succeeds because the stock updater, which verifies with Panasonic's key, is made to accept the
project-signed package by writing the project key into **RAM** first (`g80_pubkey_patch.py --apply`, opcode `0x9c`,
proven on this G80). Guards: the live `blocks.key` block must hash to **official** (`1d20b9a5…`) before the write and
to **custom** (`e1698c8e…`) after; any other state must stop with nothing written. A battery pull restores the
official key (RAM only). After flash 1 the project key is in flash and no RAM key is needed for flash 2.

## Still needed before the installer can drive flash 1 (Connect stage)

Read-only, gatherable over USB from the live camera (safe; see `g80_gather_targets.py`, to be run in service mode):

- `version_word_addr` — GX80 uses `0xa0002`; on G80 that word reads `0x0151`, inconsistent with header `0x0160`, so
  the G80 location must be confirmed live. (Does **not** affect acceptance: the bumped `0x0161` beats any installed
  ≤ `0x0160`.)
- `battery.bar_code_addr` — GX80 `0x1d78670`; the G80 address and the "full" code must be read live (installer
  refuses to flash on less than full).
- `identity.word_index` / area table — GX80 `0x5ea0`; confirm the G80 settings-area word that gives manufacturer +
  model, so the installer identifies the camera instead of refusing.

Needs RE, and only for the **full** install (flash 2, `loader6`), not flash 1:

- The SD-loader hook (`loader_json`): blob address + the one `bl` site in the G80 program. This is still among the
  unresolved addresses.

## Safety model for flash 1

- The camera's **own updater verifies the package before writing**; a malformed or not-newer package is rejected
  (`0x80000064`/`0x80000066`), not written → no brick in that case.
- Flash 1 is official firmware + a 64-byte key swap: the smallest possible delta, closest to stock, lowest chance of
  a broken boot. Reversible with **Remove NOVA** (reflash official) as long as the camera still boots and takes
  updates.
- Irreducible risks: **power loss during the write** (require full battery, never interrupt) and the small chance of
  *accepted-but-functionally-broken*. The USB route cannot test the irreversible write itself.
- A wrong SD **filename** is harmless: the camera simply does not offer the update.

## Instruction-level confirmation of acceptance (2026-12-11)

Disassembled the G80 updater version-check (function entry `0x17ce92`, located via the twin gx80 `0x17cda8` ->
g80 `0x17cf52`). It reads the **package version as the halfword at header `0x1c`** (`ldrh r0,[r4,#0x1c]`), the
installed version from a context struct (`ldr r1,[r7,#0x18]`), and rejects when `installed >= package`
(`cmp r1,r0; bge reject`); a type-3 package (the `.upd` boot path) skips the check (`cmp r0,#3; beq skip`) — exactly
the §8 behaviour. This confirms the key package's bump target (`0x1c` -> `0x0161`) is the precise field the updater
compares, so `0x0161 >` any installed `<= 0x0160` is accepted. The installed-version source (`r7+0x18`) is populated
by the caller, so `version_word_addr` for the Connect-stage display is a separate trace (lower priority; does not
affect acceptance).
