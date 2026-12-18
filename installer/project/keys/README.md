# Keys

Two different kinds of key live here. One is tracked; the others must never be.

## Tracked: the project signing key

- `gx80_custom_p256.json` — the project's own ECDSA P-256 key pair. It is the project's own key, not Panasonic's,
  so it is committed. It signs the rebuilt update packages; the matching public key is in every camera after the
  first flash and in `installer/data/targets.json`.

## Never tracked: per-model content keys (`*.key`)

The AES-5 **content key** decrypts Panasonic's own firmware so a package can be rebuilt. Only the GX80 family key
(MC262, already public upstream) is built in (`gx80inst/_modelkeys.py`). Every other model, including the G80 family
(MC361, file `g80_aes5.key`), supplies its key as a local file. Each key is recoverable from that model's own camera
(read-only, over USB).

### Local key file

For a firmware profile with an `aes5` block and no built-in key, the installer searches (first hit wins) the paths in
`aes5.search`, then `installer/project/keys/<key_file>`. These files are git-ignored (`*.key`, `*_aes5.key`) and are
never committed and never put in a release download. If none exists, the installer stops with a clear message; it
never guesses a key and never creates one.

### Adding a camera later

To add TZ90 / GX7 / GF7: recover its key from its own camera the same read-only way, add one line to
`BUILTIN_KEYS` in `gx80inst/_modelkeys.py`, and add that model's firmware profile. No tester-side step.
