# Porting NOVA to another camera

How NOVA stops being GX80-byte-specific, and what it takes to bring up a new body. This is the plan of record; the GX80
v1.2 -> v1.3 port (`tools/port13/`) is the worked precedent, and `hoangphi01/novax9` is an independent proof that the
same code base ports across models (GX80 -> GX9).

## The honest gate

Three things get called "dumps". They are not equally hard, and only the first is needed to START:

1. **Firmware program image** — Panasonic's public `.bin` update, decrypted. The static code NOVA matches against.
   No camera power-on, no service mode. ~80% of the address work needs only this. **Verified reproducible** (see
   "Firmware acquisition" below): the GX80 v1.3 reference workspace was downloaded and decrypted end-to-end with
   `tools/port13/fwdecrypt.py`; its program image matches `src/fwid.h`'s v1.3 words exactly. The catch is the
   per-model **key** (gate 1b), not the download.
2. **RAM dumps** — live memory, pulled over the camera's USB service interface. Needed only to run the emulator
   (`emu.py`) against real memory, i.e. to *validate* a port, after the static work.
3. **Firmware-accept + SD loader** — the per-model patch that makes the camera run project-signed firmware. This is the
   brick-risk step. Last, always human-confirmed, never guessed. Signatures do not help here.

No amount of tooling removes gate 1. The camera-model survey lives in `targets/` (below).

## What makes it GX80-specific today, and the fix

NOVA calls Panasonic's own firmware functions by absolute address (~1100 literals across `src/` and `sdk/gx80.h`).
Those addresses move between firmware versions and do not exist at the same place — or at all — on another model.

The port is **address resolution by function shape, not by offset**:

| layer | file | what it does |
|---|---|---|
| decoders | `tools/port13/fwreloc.py` | Thumb/ARM BL, movw/movt — pure, shared |
| **fingerprint core** | `tools/port13/fwsig.py` | `function_starts` + `norm_hash` (masks every branch/literal/pointer) + `match` (unique-hash pairing, refuses ambiguity). **Model-independent.** |
| same-model relocate | `tools/port13/fwreloc.py` | v1.2->v1.3 via a shift map (assumes near-identical images) |
| cross-model resolve | *`fwresolve.py` (next)* | pairs functions with `fwsig.match`, then anchors data/table/RAM addresses from literals the matched functions reference |
| per-model data | *`targets/<model>/addrs.tsv` (next)* | the resolved addresses as data; the build reads them; C source stops carrying literals |
| gate | `tools/port13/mkv13.py` law (exit 2 on any unresolved) + `emu.py` | **no binary builds until every address NOVA uses is resolved and verified** |

`norm_hash` is the keystone. It identifies a function by the instructions it runs after masking out everything that
differs between builds (call displacements, loaded addresses, absolute pointers). A function the compiler emitted for
two different bodies from the same Panasonic source hashes identically unless its own logic changed. Proven with no
firmware in `test/port/test_fwsig.py` (decoder vs. `fwid.h` ground truth; masking really is branch-independent;
`match` pairs by shape regardless of position and refuses duplicates).

The discipline is non-negotiable and inherited from `port13`: **a function is matched only when its normalised hash is
unique in both images. Everything ambiguous is left unmatched and listed, never guessed.** A wrong address on a camera
is a crash or a brick.

## Bring-up checklist for a new model

1. Get the decrypted `program` image: download Panasonic's `.bin`, then `fwdecrypt.py BIN out/ --key <model key>`
   (gate 1 + 1b). Add a `targets/<model>/` entry: model id, firmware version(s), link base.
2. `fwsig.fingerprint(ref_img)` once for GX80 (the reference NOVA is written against) and for the target image.
3. `fwsig.match` -> function correspondence. Resolve data/table/RAM literals from matched functions.
4. Triage: everything unresolved goes to `targets/<model>/manual.tsv` with disassembly evidence in both images
   (same rule as `port13/manual_v13.tsv`).
5. Build the emulator workspace (gate 2) and run the suite. Require **0 unresolved**.
6. Only then: the firmware-accept + loader work (gate 3), on the bench, reversible, with Remove-NOVA proven first.

## Firmware acquisition (verified 2026-12-10)

Tested, not assumed:

* Panasonic firmware downloads are public and reachable, e.g. `GX80_V13.zip` (75 MB) and `GX7__V13.zip` (32 MB) from
  `av.jpn.support.panasonic.com/support/share/eww/en/dsc/fts/...` (`/win/*.exe`, `/mac/*.zip`). No account.
* `tools/port13/fwdecrypt.py` turns a downloaded `.bin` into the plaintext workspace. For GX80 the decrypt is correct
  and complete (all 21 encMode=3 components; `program` begins `70f09fe5`, an ARM reset vector; v1.3 `fwid` words match).
* **The AES-5 key is per-model.** The GX80 key (`rebuild.py:KEY`) decrypts GX80; on GX7 it produces noise. So each
  target needs its own 16-byte key.
* Public encMode=3 keys are scarce: `iampaulc/open-camera-firmware/keys.json` publishes **only GM1 and GM5**. None of
  GX80, GX7, G80, GF7, TZ90. GX80's key exists only because NOVA's research extracted it.
* encMode=3 is "read-only" in the toolkit sense: flashing a modified build is blocked by an **ECDSA P-256 signature**
  whose private key Panasonic holds. NOVA defeats this for GX80 with its own project signing key + a one-time
  camera-prep step (installer `camera.py` "RAM key"). **That prep is per-model and is gate 3 — the brick-risk step.**

So for the four target bodies the blocker is no longer "find the firmware" — it is **the per-model AES key** (gate 1b),
and that key is extracted from the camera. This is where the physical cameras are actually needed.

### Key recovery (gate 1b) — the verified method

The key is **not** in the downloadable ciphertext (confirmed: the 16 key bytes do not occur in `GX80_V13.bin`). It is a
constant in the **program image**, which is in RAM while the camera runs — in GX80 at program offset `0x7b2ba8`, i.e.
**RAM `0x7d2ba8`**, sitting alone in a `.data` slot (zero padding, then the key, then `FF`s). That is why both the GX80
and the G80 keys were "recovered read-only from the camera over USB" (open-camera-firmware #5, G80 = MC361): you read
the camera's program RAM and pick the key out of it.

NOVA already has every piece except the dump itself:

1. Camera in service mode (USB `04da:2370`) — `installer/project/gx80_usb_probe.py` opens it; the service-mode key
   combo is per model (GX80's is in the install guide; a new model's must be found once).
2. Read program RAM over USB — `installer/project/gx80_ram_patch.read(usb, addr, n)`. Dump the `.data` region (for a
   same-gen body, around the GX80 analogue `0x7d2xxx`; when unsure, dump a wide program-RAM window).
3. `tools/port13/fwkeyfind.py MODEL.bin ram_dump.bin` — finds the key by decrypt-testing every window against the
   model's own firmware; accepts one only when `program` decrypts to an ARM reset vector. No guessing.
4. `tools/port13/fwdecrypt.py MODEL.bin out/ --key <found>` — full plaintext workspace.

`tools/port13/camgrab.py` chains 2–4 into one command (read-only USB dump → `fwkeyfind` → `fwdecrypt`); it implements
only the read ops (0x9B / 0x5C block), never the write op 0x9C, so it cannot change the camera. Its non-USB half
(key-find + decrypt) is verified; the USB dump needs the camera + `pyusb`/`libusb-package` + a service-mode body.

Only step 1–2 need the camera. `fwkeyfind.py` is proven by recovering the GX80 key from the GX80 program image offline.
The GX80 key is shared across its MC262 twins (GX80/GX85/GX7 Mk II); G80's is shared across MC361 (G80/G81/G85). GX7
Mk1 (model `GX7`), TZ90 and GF7 are distinct models — each needs its own dump.

### Prior art, and the decrypt caveat (researched 2026-12-10)

The RAM-dump path is not theoretical — it is how this whole family has been done:

* **flickering-star/lumix-firmware-research** — the proven upstream method on GM1 / GM5 / GX9: the `04da:2370` service
  transport (bulk OUT 01 / IN 82, interrupt IN 83), read ops `38/70/5c` / `0x9B`, RAM write `0x9C`, plus an emulator.
  NOVA's own USB layer is the same transport.
* **A G81 owner** (blog.holmebengt.com, Reddit r/Lumix) dumped **471 MiB of live RAM** from a DMC-G81 (MC361, the G80
  family) over that exact interface — 1 KiB blocks, SHA-256, resumable — the same shape as `gx80_ram_patch`. So the dump
  step is demonstrated on a target body. His public bundle is notes/tools, not the raw dump.

**The caveat (unresolved — do not assume):** whether the G80/MC361 `program` fully decrypts is disputed.
* open-camera-firmware #5 reports G80 decrypts **20/20 partitions with the key** (but the key is withheld).
* The G81 owner concluded the firmware path was a **dead end** — program at ~8.0-bit entropy, "not disassemblable." But
  he **never obtained the MC361 key** (he states AES is demonstrated only for GX9/GM1/GM5), so his dead end is "no key,"
  not "key fails." A separate note that the GM5 program "stayed high-entropy even after the AES key" is a yellow flag
  that some bodies may carry a second layer.
* For GX80 there is no such doubt: with the key the `program` decrypts to clean ARM (verified here).

Decisive test, when a G80 key exists: `fwdecrypt.py G80__V16.bin out/ --key <k>` — if `program` begins with an ARM
reset vector, it is clean like GX80; if it stays high-entropy, MC361 has an extra layer and the port is much harder.

**RESOLVED (2026-12): G80/MC361 decrypts to clean ARM.** Key recovered from a live G80's own RAM over the read-only
service interface (`camgrab.py` dump → `fwkeyfind.py`), found at RAM `0x816cb4` (GX80's analogue was `0x7d2ba8`).
`fwdecrypt.py G80__V16.bin --key <k>` then yields a clean image: `program` starts `70f09fe5` (ARM reset), all 20
encrypted components decode coherently. open-camera #5 was right; the "dead-end" claim came only from lacking the key.
The key is per-body/per-model and copyright-sensitive — recover your own, do not redistribute it.

Note on `fwkeyfind.py` scale: pure-Python AES over a full 471 MiB RAM dump is hours. The entropy pre-filter (only
key-like 16-byte windows reach AES) cuts that sharply; narrowing the dump to the program `.data` region (GX80 analogue
around RAM `0x7d2xxx`) makes it seconds. For a one-off, point it at the `.data` region, not the whole dump.

## Camera survey (this project's targets)

| model | code base vs GX80 | firmware file | AES key (gate 1b) | realism |
|---|---|---|---|---|
| **GX9** (MC282) | same RTOS/display/Photo-Style (per novax9) | public | — | proven feasible by novax9 |
| **G80/G81/G85** (MC361) | same ARM generation | public | **recovered (own RAM dump); decrypts clean** | key gate cleared; function-port is the remaining work (~24% auto, see below) |
| **GX7 mk1** | older engine, no 4K | public (`GX7__V13`, verified downloaded) | not published; GX80 key gives noise | partial: open-gate / 4K features N/A |
| **TZ90** (ZS70) | compact, different sensor/lens | public | not published | unknown |
| **GF7** | older, no 4K | public | not published | unknown |

Features that assume 4K / open gate / V-Log hardware (`opengate.c`, 4K bitrate) are not portable to bodies that lack
them; those degrade to the look/LUT/menu subset. Function resolution is the same problem regardless.

## Next steps (code)

- `targets/` data layout + a loader so `sdk/gx80.h` and `src/` literals come from the per-model table.
- Validate `fwresolve` end-to-end against the known GX80 v1.2->v1.3 answer key (`addrmap_v12_v13.tsv`, 918 rows):
  needs a decrypted v1.2 image (Panasonic now serves only v1.3; drop `GX80_V12.bin`, trusted sha `6148ec81…`).

## Results: automated GX80 -> G80 function resolution (2026-12)

`fwresolve.py` built: cross-model resolver on `fwsig` unique-hash function pairs (whole-function shape, branch/literal
masked). Maps an address by locating its enclosing GX80 function, pairing it to the G80 function, and carrying the
in-function offset (equal normalised hash ⇒ identical instruction layout ⇒ offset maps 1:1). REFUSES unmatched
functions instead of guessing.

Measured against NOVA's own firmware references (the 421 program-range addresses in `addrmap_v12_v13.tsv`, resolved in
v1.3 coordinates → G80):

| outcome | count | share |
|---|---|---|
| auto-resolved (entry `high` + interior `layout`) | ~86–97 | **~20–24%** |
| refused (enclosing function not uniquely matched) | ~335 | ~76% |

The ceiling (~24%) was confirmed three independent ways: whole-function hashing, denser all-push-prologue detection,
and per-function byte-window anchoring — all land near the same number. It is **not** a tooling gap: 44% of *all*
functions match across the two models, but NOVA's hooks cluster in menu / video / display code, which is exactly where
MC262 and MC361 genuinely diverge. The interior-offset invariant (prefix-alignment of matched pairs) holds for 95.4%,
so auto-resolved interior refs still need a disasm spot-check (the `layout` tier flags them).

### Ghidra-backed resolver (`ghidra_resolve.py`) — nearly doubles coverage

The lightweight `fwsig` hash sees raw bytes only. Feeding both decrypted programs through **Ghidra 12 headless**
auto-analysis (raw ARM, base `0x20000`) finds ~45% more functions (19,138 GX80 / 19,735 G80 vs 13,212) and
disassembles ARM/Thumb cleanly. `ghidra/ExportFuncs.java` dumps per-function `(entry, instr_count, mnemonic_sig,
callees)`; `ghidra_resolve.py` then matches in two stages:

1. **signature seed** — functions with a mnemonic signature (operands dropped ⇒ relocation-invariant) unique in both.
2. **callgraph propagation** — an unmatched function whose matched callee-set (and, for the top tier, caller-set)
   maps to exactly one unmatched target is paired. Both sides agree ⇒ `cg2` (verified); callee-only ⇒ `cg1` (lead).

Result on NOVA's 421 program-range firmware refs:

| tier | count | share |
|---|---|---|
| verified (`sig` + `cg2`) | 162 | 38% |
| speculative (`cg1`, verify by disasm) | 33 | 8% |
| manual (enclosing function unmatched) | 226 | 54% |

**~46% auto, up from fwsig's 24%.** Cross-validation: where `fwresolve` and `ghidra_resolve` both resolve a ref they
agree (e.g. `0x2cc70→0x2cf2c`, `0x2e53c→0x2e7f8`) — two independent methods, same G80 address ⇒ high confidence even
without a v1.2 ground-truth run.

### Multi-signal + BSim (`bsim_match.py`) — the automated ceiling, and candidate assist

Throwing everything at GX80->G80 (two enriched Ghidra exports per model: `ExportFuncs2.java` adds decompiler **p-code
signatures**, scalar **constants** and CFG block counts; `ExportBSim.java` dumps Ghidra **BSim decompiler
feature-vectors**, ~72 features/function). `bsim_match.py` then chains: exact p-code/mnemonic/constant seeds -> bidirectional
callgraph propagation -> **BSim feature-Jaccard similarity** (fuzzy, catches rewritten-but-similar functions) ->
positional gap-fill.

A **layout guard** separates two different facts that earlier counts conflated: function **identity** (this G80
function is the twin — any tier gives it) vs **layout identity** (interior offset maps 1:1 — only an identical
mnemonic sequence gives it). A nonzero offset through an identity-only pair (`const`/`cg2`/`bsim`) is NOT a valid
address, so it is reported as `located`, not `verified`.

| tier | count | share | interior offset |
|---|---|---|---|
| verified | 174 | 41% | exact (1:1 layout or offset-0) |
| located  | 27  | 6%  | twin known; offset needs alignment |
| speculative | 27 | 6% | identity-only lead |
| manual | 193 | 45% | no match |

`align_located.py` then pins the `located` refs inside their rewritten twins using **independent** evidence only —
a mapped-callee branch target, or bracketing between mapped-callee anchors — and refuses the rest (it does not guess by
global ordinal position, which self-checks showed is unreliable). Of 27 located refs, **10 pass the mnemonic self-check**
(ref on an instruction boundary + confirmed anchor); the other 17 are mid-instruction/table bytes needing manual review.
Net **~43% exact addresses**, **54% twin-function known**.

**54% is NOT the ceiling — it is the limit of *function matching alone*, and most of what it misses is data, not
rewritten code.** Ground-truth analysis (below) shows **198 of the 421 refs are data addresses** (not inside any
function), so function matching structurally cannot resolve them regardless of model. Of the refs that function matching
leaves unresolved on a *same-model* v12->v13 run, 158/165 are `table`/`settings` data — only ~16 are code. Cross-model
adds only ~28 genuinely-divergent code refs on top. Two data levers in `resolve_data.py` close most of it:
- **accessor path** — a table is reached by code that loads its base; map that code site through a matched function and
  read the target on the other model.
- **base + offset** — a table *entry* with no code reference is the nearest resolved address plus the intra-region
  delta; data regions move as a block, so the delta is constant within a region.

Scored on v12->v13 ground truth, the three methods together resolve **354/421 = 84% at 100% precision** (matcher 256,
accessor 37, base+offset 61 — base+offset held 100% up to a 0x40000 gap). Applied cross-model, **GX80->G80 resolves
345/421 = 81%** (matcher 201, accessor 40, base+offset 104; `g80_portmap.tsv`). 76 refs remain — the ~28 divergent code
functions plus data in regions with no resolved anchor.

**Manual phase = confirm + extract-diff, not search.** `bsim_match.py --map` emits a ranked G80 candidate for most refs
(`g80_candidates.tsv`); note this figure counts a nearest-function lead even for data addresses and includes 1.00 ties,
so it is a *starting lead*, not a resolution. `DecompileFn.java` then decompiles the GX80 function and its top candidate
for side-by-side C comparison. Worked example — GX80 `0xbe23e` vs G80 `0xbf4a0` (BSim 0.81): identical control flow
confirms the twin, and the diff surfaces changed mode constants (`G80` adds `0x128`/`0x129`, shuffles `0x109`<->`0x111`) —
the semantic change a correct port must carry. This is the collaborative-RE workflow, same as how the G81 CFW got cracked.

**Precision — measured (`precision_test.py`).** The GX80 v1.2 image decrypts with the same in-repo key (model MC262),
so the matcher can be run v12->v13 and scored against the known-correct `addrmap_v12_v13.tsv` (the matcher never sees the
map — no circularity). Result over all 421 in-range refs:

| tier | precision | of which interior-offset |
|---|---|---|
| verified | **222/222 = 100%** | 80/80 correct |
| speculative | **34/34 = 100%** | — |

Crucially this is **not** just unchanged addresses: of the 256 predictions, **197 refs actually moved (v12 != v13) and
all 197 were predicted correctly** (pcode 153, gap 32, mnem 9, bsim_hi 3); the 59 unmoved pass trivially. Zero false
addresses, including the 80 hard interior-offset predictions — the layout guard holds. The GX80->G80 `verified` set is
147 pcode + 14 mnem + 7 bsim_hi + 6 cg2; the exact-seed tiers (161 refs) are the ones proven at 100% here, so those
addresses are trustworthy. The fuzzy tiers (`bsim_hi`, `cg2`) carried only 10 moved samples in this run — treat them as
strong but not independently proven. The 41% `verified` is limited by data refs that function matching cannot reach (see
above), not by false matching.

**Decompile-compare confirms what BSim under-scores (`decompile_compare.py`).** Decompiling each manual ref's GX80
function and its top G80 candidate and comparing C structure (call / branch / return counts, constants) confirmed
**16/19** candidate twins outright — including pairs BSim scored only 0.46-0.47. Trivial wrappers (<=1 call, no branch)
are flagged weak (shape is not distinctive) and need a mapped-callee check instead.

Artifacts: `bsim_match.py`, `align_located.py`, `precision_test.py`, `decompile_compare.py`,
`ghidra/{ExportFuncs2,ExportBSim,ResolveData,DecompileFn}.java`, `g80_candidates.tsv`. The same pipeline serves
TZ90 (DC2702) and GX7 once their keys are recovered the same way.


## G80 port status (2026-12-11) -- CORRECTED denominator

Earlier "92-94%" counted PROGRAM-RANGE refs only (312/336 src-referenced program addrs). The
mod also references RAM globals and postboot images. Real working-build denominator = 761
distinct src-referenced firmware addresses:

| Category                        | Resolved | Total | Method / status |
|---------------------------------|----------|-------|-----------------|
| Program code (src)              | 312      | 336   | matcher + accessor + decompile; 92% |
| RAM .data shadow (0x1d2x)       | 0        | ~280  | need G80 startup copy-loop offset -> becomes program-data refs |
| RAM true/.bss (0x1f6x etc.)     | ~45      | ~87   | literal-pair voting (not yet run); accessor gave 45 solid |
| postboot1/2/5 (0x9xx-0x1cxx)    | 0        | 58    | G80 images ARE decrypted; rerun matcher on them |
| **Working-build total**         | **~357** | **761** | **~47%** |

### BOOT GATE (blocks first flash regardless of map)
- G80 program image ends at 0x8215f7 (GX80 v1.3: 0x7dd3d7; shift +0x44220).
- NOVA_BASE 0x80c000 and the 0x800000 payload-load region BOTH collide with live G80 firmware.
  -> G80 NOVA base must move to >= 0x822000 (free 0x822000..0x910000).
- fwdisp picks NOVA12/13 by GX80 signature; G80 matches neither -> dispatcher is a safe no-op on G80.
- OPEN: does G80's SD loader use the same copy-to-0x800000 + call-0x800009 mechanism? That is the
  exploit NOVA rides. Proven iff the G80 RAM dump (key extraction) came through this SD path.

### Field-offset hazard (separate from address map)
~230 hardcoded `+0xNN` struct-field offsets in src/ are NOT relocated (fwreloc touches addresses
only). G80 moves some struct layouts (proven: 0x26775c twin, +0x4b0->+0x4cc). Needs an offset-pair
voter ([rX,#off]<->[rY,#off']) across twin functions; same voter covers true-RAM fields.

### Reusable for TZ90/GF7/GX7
Resolver toolkit (bsim_match, resolve_data, align_located, decompile_compare, Ghidra exporters) is
model-agnostic. Per model: extract key + decrypt, Ghidra pass, run pipeline -> <model>_portmap.tsv,
offset audit, hardware test. fwreloc Reloc is GX80-only -> the G80 build path must be a generic
RelocPort(portmap, image) so camera 2-4 only swap files.

## Field-offset layer (struct offsets, separate from the address map)

The address resolver relocates firmware *addresses*. It does not touch the hardcoded `+0xNN`
struct field offsets in `developer/src/*.c`. When G80 changes a struct's layout those offsets
move (proven: fn `0x26775c`, field `+0x4b0 -> +0x4cc`). A wrong offset makes NOVA read/write the
wrong field, so this is a correctness layer that must land before a real payload.

### Voter

`offset_vote.py` disassembles each twin pair from `g80_portmap.tsv` (Capstone, Thumb) and walks
them in lockstep. While the mnemonic sequence stays identical (layout-guard), every `ldr/str
[base,#imm]` yields a vote `gx80_off -> g80_off`. Diverging mnemonics stop the pair, so offsets are
never trusted past a layout change. Branch condition codes are treated as one family for alignment
only (offsets are never read from branches).

Outputs (in `developer/tools/port13/`):
- `offset_votes.tsv` — every aligned ld/st offset pair with its firmware function and instruction
  address. 7912 votes across 394 twins. This is the per-site ground-truth lookup table.
- `offset_map.tsv` — per gx80 offset value: dominant g80 value, agreement, verdict.
- `src_offset_triage.tsv` — every `+0xNN` site in `src/` cross-referenced to the global verdict.

Self-check: the voter reproduces the hand-verified `0x26775c 0x4b0 -> 0x4cc`.

### What this resolves, and what it does not

A *global* offset map is unsafe: the same small offset (`0x10`, `0x14`, `0xc`) is **ambiguous** —
it names different fields in different structs and maps different ways (119 of 389 distinct offsets).
Correction is therefore **per-site**, read from `offset_votes.tsv` by firmware function.

Src triage (271 offset sites, 79 distinct): ~169 globally stable (low risk), ~41 likely shifted,
~34 ambiguous, ~27 never seen in a twin. The verdict is a **risk prior for prioritising hardware
tests, not a proof** — a "stable" site can still be wrong if its particular struct moved without a
twin exercising that value. Exact per-site correction needs struct identity, which is coupled to the
still-open RAM-data (0x1d2x/.data shadow) resolution: NOVA's struct *bases* (e.g. `SCR_LCD`
`0x03dc3058`) live in that unresolved space. So this layer is engine-complete and triaged; full
closure rides on RAM-data resolution plus the camera as oracle (proof-of-life proved live offset
tests are cheap and reversible).

## Generic model relocator and the G80 gap

`mkg80.py` is the generic "RelocPort": a `PortReloc` class, interface-compatible with `fwreloc.Reloc`,
that maps a NOVA (GX80 v1.2) firmware address to G80 by composing two legs in one `reloc()` call:

    v12 addr --[fwreloc, must be 'high']--> v13 addr --[g80_portmap.tsv]--> g80 addr

An address is resolved iff both legs succeed. Cameras 2-4 reuse the engine and only swap the portmap
and the per-model images. Requires the decrypted GX80 v1.2 and v1.3 workspaces (fwreloc model) plus the
decrypted G80 program image (enc byte replacement); build with `GX80_ROOT` pointing at them.

Running `mkg80.py` (no toolchain needed -- source analysis only) writes `g80_gap.tsv` and reports the
exact remaining work for a buildable G80 NOVA.BIN. Current state (1011 distinct firmware addresses NOVA
references): program_code 570/643 resolved (89%), program_data 134/223, settings_ram 56/61, and the two
walls at 0% -- **ram (699 occurrences)** and **postboot1/2/5 (205)**. Every unresolved address fails at
the v13->g80 leg: fwreloc (the GX80-internal v12->v13 map) is complete, so the whole gap is G80 portmap
coverage. RAM is NOVA's runtime struct bases (e.g. `SHADOW_D`, `SCR_LCD`) -- the same unresolved .data
shadow the field-offset layer depends on. Postboot G80 images are decrypted but have no Ghidra export yet.

Remaining blockers for a flashable build, in order: (1) resolve RAM + postboot addresses (RE, offline-
capable: extend resolve_data / rerun the matcher on postboot once its Ghidra export exists); (2) the
armv7a clang+lld+llvm toolchain to compile; (3) the camera for the flash/test.

## RAM resolution by literal-pair voting

`ram_vote.py` closes part of the RAM gap without Ghidra. A RAM address is loaded in code as a
PC-relative literal (`ldr rX,[pc,#imm]`). In a twin pair with an identical instruction stream, the
literal at slot k on GX80 v1.3 maps to the literal at slot k on G80. Voting across the 394 twins
resolves 186 distinct v1.3 RAM addresses (178 shifted, 8 identity) -> `ram_map.tsv`, which `mkg80.py`
merges on top of the portmap. Covers struct bases in the .data shadow (0x1d2xxxx), .bss (0x1f6xxxx)
and settings (0x4xxxx).

Limit: the voter resolves RAM *bases* that appear as bare literals in twin code. NOVA often uses
`base + offset` interiors, so only ~70 of its RAM occurrences coincide directly; the `+offset` part is
supplied by the field-offset layer (offset_votes.tsv). Full .data-shadow coverage (306 refs) needs the
exact G80 startup copy-loop src->dst, not interpolation: the shadow delta is base +0x20000 but with
per-struct local shifts (0x1fdf4..0x20640), so interpolating across a struct boundary would mis-map a
field. That copy-loop RE is the next RAM lever.

## Expanded matcher pass (full twin set)

The portmap's 394 twins are the NOVA-referenced subset. Running the whole BSim match (`bsim_match.py` on
the committed Ghidra exports) yields 11160 verified + same-layout twin pairs (`twins_expanded.tsv`). Feeding
that set to the literal voter resolves 4138 firmware addresses (RAM + program pointers) into `ram_map.tsv`,
and `resolve_more.py` adds 33 program refs the matcher reaches directly (`g80_extra.tsv`). `mkg80.py` merges
both on top of the portmap.

Result (1011 distinct firmware addresses NOVA references): 506 resolved. program_code 618/643 (96%),
program_data 138/223, settings 57/61. Remaining walls: ram 164/699 (interiors = base[ram_map] + offset
[offset_votes], a synthesis the gap counter does not credit), postboot 0/205 (no Ghidra export of the
postboot images yet), program_data 85 (table bases reached only by the accessor path, needs Ghidra refsto/
refsfrom). None are address-resolution dead ends; they need offset synthesis or a Ghidra pass, not guesses.

## RAM interiors by safe same-delta bracketing

`ram_interp.py` resolves the `base+offset` RAM interiors that never appear as a literal. Over the dense
anchor set (ram_map.tsv), an interior is resolved only when it sits STRICTLY BETWEEN two anchors that carry
the SAME delta within a tight window (0x2000) -- one linear block, no struct boundary crossed. A leave-one-
out check on the anchors themselves set the rule: the strict two-sided test is ~1.6% wrong, but a looser
"within 0x100 of one anchor" fallback was 11% wrong (deltas change inside a struct in the dense settings
region), so that fallback is dropped. Resolves 92 RAM refs into ram_interp.tsv (merged by mkg80).

Cumulative G80 resolution (validated): 604/1011 distinct firmware addresses (60%). settings 93%,
program_code 96%, ram 299/699 (43%). Remaining: postboot 205 (Ghidra), program_data 85 (accessor path,
Ghidra), ram 400 (not in a safe block -- copy-loop RE or struct model), program_code 25. Bracket results
carry a ~1.6% residual, so they are strong leads to confirm on the camera (proof-of-life made that cheap and
reversible), not certainties.
