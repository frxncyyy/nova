# Versioning and release builds

Read this before building a numbered release. The rule is the same on `main` and `zh-cn`; only the string format differs.

## Where the version lives

| Branch | Macros | Format | Current |
|---|---|---|---|
| `main` | `NOVA_VERSION` in `developer/src/pages.c` | `vMAJOR.MINOR.PATCH` | `v1.0.5` |
| `zh-cn` | `NOVA_VERSION` in `developer/src/pages.c` | `nova-WD-zh vMAJOR.MINOR.PATCH` | `nova-WD-zh v1.0.6` |

Change only the digits in that macro. Do **not** lengthen the string: on `main` the image has zero headroom
(`_end == 0x90a800`, the `nova.ld` assert), so one extra byte breaks the release link.

## When to bump

Only bump when the user says the version may be upgraded (for example "可以升级版本" / "升级版本").
If the user does not mention upgrading, leave `NOVA_VERSION` untouched.

- **Small upgrade (小版本)**: increment the third number, `x.x.x` -> `x.x.(x+1)`.
  Examples: `v1.0.1` -> `v1.0.2`; `nova-WD-zh v1.0.2` -> `nova-WD-zh v1.0.3`.
- **Large upgrade (大版本)**: increment the second number and reset the third to `0`, `x.x.x` -> `x.(x+1).0`.
  Examples: `v1.0.1` -> `v1.1.0`; `nova-WD-zh v1.0.2` -> `nova-WD-zh v1.1.0`.

If the user gives exact numbers for a build (e.g. "main 1.0.1, zh-cn 1.0.2"), use those numbers instead.

## After bumping

Rebuild and report `_end` / remaining space:

```sh
# main
cd developer && FLAVOUR=release sh build.sh 2>&1 | grep "^release"

# zh-cn (delete out/v13/tree whenever src/ changed)
cd developer && rm -rf out/v13/tree
FLAVOUR=release sh build.sh 2>&1 | grep "^release"
FW=13 FLAVOUR=release sh build.sh 2>&1 | grep "^release"
FLAVOUR=release CARD=1 sh build.sh 2>&1 | grep -E "^release|^card"
```
