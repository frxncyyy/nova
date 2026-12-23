# Branches: `main` / `zh-cn` / `installer`

> Read this before touching `app/`, `installer/`, `tools/release/`, or before syncing firmware between branches.
> Chinese-side detail: `D:/Project/Open/nova-cn/developer/BRANCHES.zh-CN.md`.
> Version bumps: see `developer/VERSIONING.md` before building a numbered release.

## Layout

| Working dir | Branch | Role | Build |
|---|---|---|---|
| `D:/Project/Open/nova` | `main` | firmware, English, S9 menu **on** | `S9=1` |
| `D:/Project/Open/nova-cn` | `zh-cn` | firmware port, Simplified Chinese, S9 **off** | `S9=0` |
| `D:/Project/Open/nova-installer` | `installer` | **installer only** (`app/` + `installer/` + `tools/release/`) | Python / .NET, no firmware |

`nova-installer` is a `git worktree` of the `nova-cn` clone (shared object store), not a separate clone.

## Installer is frozen here

`app/`, `installer/`, `tools/release/`, `docs/images/installer/` and the install sections of `README*.md` / `docs/*.md`
are **no longer modified on `main` or `zh-cn`**. All installer work (features, targets, packaging, screenshots) happens in
`D:/Project/Open/nova-installer` on the `installer` branch.

- `installer` never merges firmware changes from `main`/`zh-cn`; it only reads release packages.
- Firmware changes never pull installer changes back; ship the installer from the `installer` branch.
- Consequence: the installer on `main` stays at its English 1.0 state, the one on `zh-cn` at its Chinese 1.1 state.

## Firmware flow

`main` is the only source of firmware features. Each change is built here, then merged into `zh-cn`, where the Chinese
translation pack, glyph tier and wrap layout are updated. `zh-cn` must never carry firmware features of its own.

```sh
# on zh-cn
git fetch D:/Project/Open/nova main
git merge FETCH_HEAD
```
