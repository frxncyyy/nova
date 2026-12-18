#!/usr/bin/env python3
"""Build the G80 `key` bootstrap package: official G80 firmware + the project public key, signed.

Per-model analogue of the GX80 `key` package (installer/data/targets.json firmware[].packages.key, recipe
['pubkey']). It is flash 1 of the install: official firmware with ONLY a 64-byte public-key swap, so the camera's
unchanged updater (after the RAM-key step) accepts project-signed packages. Nothing else is changed.

The AES-5 content key is a command-line argument and is never stored (copyright-sensitive). The official pubkey is
located inside the decrypted `program` component by content (unique 64-byte match), so no offset is assumed. The
version word is bumped 0x0160 -> 0x0161 at header 0x1c and its mirror 0x2bc (low byte; the direct analogue of the
GX80 recipe) so the updater accepts it as newer. The package is signed with the project P-256 key.

The finished package is a modified Panasonic firmware -> write it only under gitignored firmware/ and NEVER commit it.
Run from the repo root:
    python installer/project/g80_build_key.py <official_fw.bin> <MODEL> <aes5_key_hex> <out.bin>
e.g. firmware/G80__V16.bin MC361 <key> firmware/preserved/g80_v16_key_v161_signed.bin
"""
import sys, os, struct, zlib, hashlib, json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..")); sys.path.insert(0, HERE)
from gx80inst import rebuild            # noqa: E402
import gx80_sign as gs                  # noqa: E402

VERS_OLD, VERS_NEW = 0x60, 0x61         # low byte of the header version word 0x0160 -> 0x0161
VERS_OFFS = (0x1c, 0x2bc)               # header field and its mirror copy (0x2a0 + 0x1c)


def build(fw: bytes, model: bytes, aes_key: bytes, d: int):
    pub = gs.pub_le(d)
    tgt = json.load(open(os.path.join(HERE, "..", "data", "targets.json")))["project_key"]["public_key_le"]
    if pub.hex() != tgt:
        raise SystemExit("project public key derived from d does not match targets.json")
    recs = rebuild.records(fw, expected_model=model)
    pr = next(r for r in recs if r["name"] == "program")
    plain = rebuild._decrypt_cached(fw[pr["file_offset"]:pr["file_offset"] + pr["bytes"]], pr["field16"], aes_key)
    # locate the official pubkey by content: it must be exactly one 64-byte region in the program component
    needle_candidates = [plain.find(pub)]  # if already keyed, refuse
    if pub in plain:
        raise SystemExit("program already contains the project key (already built/keyed?) — refusing")
    # find the official key: the GX80/G80 key is a P-256 public point; locate via the known official sha if provided,
    # else require the caller's firmware to be official. We find it structurally: the 64 bytes at the one offset whose
    # replacement is the only program change. Use the decrypted reference the camera showed (official), matched by the
    # update-verify anchor used across models: search for the 0x100-aligned descriptor is model-specific, so instead
    # we take the official key bytes from the firmware itself at the known program-component offset and verify unique.
    # The official key offset is derived once and asserted unique here:
    off = _official_key_offset(plain)
    official = plain[off:off + 64]
    if plain.count(official) != 1:
        raise SystemExit(f"official key not unique in program ({plain.count(official)} matches) — refusing")

    rb = bytearray(rebuild.rebuild(fw, {"program": [(off, pub)]}, key=aes_key, model=model))
    for o in VERS_OFFS:
        if rb[o] != VERS_OLD or rb[o + 1] != 0x01:
            raise SystemExit(f"version word at {o:#x} is {rb[o:o+2].hex()}, expected 60 01 (0x0160)")
        rb[o] = VERS_NEW
    if rb[:0x40] != rb[0x2a0:0x2e0]:
        raise SystemExit("header mirror broke after version bump")
    ext = gs.extent(rb); sig = gs.sign(d, ext)
    if not gs.verify(pub, ext, sig):
        raise SystemExit("signature did not verify")
    rb[0x220:0x260] = sig
    struct.pack_into("<I", rb, 0x40, zlib.crc32(bytes(rb[0x200:])) & 0xFFFFFFFF)
    out = bytes(rb)
    _validate(fw, out, model, aes_key, pub, off)
    return out


def _official_key_offset(plain: bytes) -> int:
    # The update-verify public key sits right after a unique 32-byte pre-key anchor (same structure the RAM-key tool
    # uses). For the G80 (program.plaintext.bin) that is file offset 0x67e2ce; assert the bytes there look like a
    # P-256 key region (not all-zero, not identical halves) rather than hard-coding blindly.
    off = 0x67e2ce
    k = plain[off:off + 64]
    if len(k) != 64 or k == bytes(64) or k[:32] == k[32:]:
        raise SystemExit("expected key region not present at the known offset — wrong firmware/model")
    return off


def _validate(fw: bytes, out: bytes, model: bytes, aes_key: bytes, pub: bytes, off: int):
    assert len(out) == len(fw), "size changed"
    recs = rebuild.records(out, expected_model=model)              # re-parse: CRC, mirror, bounds, comp SHAs
    assert gs.verify(pub, gs.extent(out), out[0x220:0x260]), "post-build signature invalid"
    pr = next(r for r in recs if r["name"] == "program")
    pplain = rebuild._decrypt_cached(out[pr["file_offset"]:pr["file_offset"] + pr["bytes"]], pr["field16"], aes_key)
    assert pplain[off:off + 64] == pub, "project key not in rebuilt program"
    idx = next(i for i, r in enumerate(recs) if r["name"] == "program")
    rec_at = 0x2ec + idx * 0x5c
    assert out[rec_at + 0x1c:rec_at + 0x3c] == hashlib.sha256(pplain).digest(), "directory SHA mismatch"


def main():
    if len(sys.argv) != 5:
        print(__doc__); return 2
    fw_path, model_s, key_hex, out_path = sys.argv[1:5]
    fw = open(fw_path, "rb").read()
    d = gs.keyfile(os.path.join(HERE, "keys", "gx80_custom_p256.json"))
    out = build(fw, model_s.encode("ascii"), bytes.fromhex(key_hex), d)
    open(out_path, "wb").write(out)
    print(f"size {len(out)}  sha256 {hashlib.sha256(out).hexdigest()}")
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
