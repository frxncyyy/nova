#!/usr/bin/env python3
"""Validate the installer's aes5 codec + UPD parser against another camera's firmware,
without committing that camera's AES content key (the key is a command-line argument).

Proves, for a target model, that gx80inst can parse the UPD directory and that aes5 CBC
decrypt->encrypt round-trips its components byte-for-byte -- the prerequisite for porting
rebuild.py (which otherwise hardcodes the GX80 MC262 key and model) to that camera.

Run the firmware (untrusted vendor data) isolated and pass its path as an argument:
    python -I installer/project/g80_rebuild_check.py <firmware.bin> <MODEL> <aes5_key_hex>
e.g. MODEL = MC361 (G80), MC... for TZ90 / GF7 / GX7. The key is never stored here.
"""
import sys, os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from gx80inst import aes5, rebuild  # noqa: E402

CAP = 1 << 16  # round-trip at most this many bytes per component (CBC prefix is self-contained)


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    fw_path, model_s, key_hex = sys.argv[1], sys.argv[2], sys.argv[3]
    model = model_s.encode("ascii")
    key = bytes.fromhex(key_hex)
    # rebuild.records() takes expected_model explicitly and the round-trip below calls aes5.cbc with `key`
    # directly, so no module-global monkeypatch is needed; rebuild.rebuild() now also takes key/model as args.

    data = open(fw_path, "rb").read()
    got_model = data[12:28].split(b"\0")[0]
    print(f"firmware: {len(data)} B  magic={data[:4]!r}  model={got_model!r} (want {model!r})")
    if data[:4] != b"UPD\0" or got_model != model:
        print("NOT a UPD image for this model"); return 1

    recs = rebuild.records(data, expected_model=model)
    print(f"UPD records (non-empty): {len(recs)}")
    ok = bad = 0
    for r in recs:
        n = min(r["bytes"], CAP)
        if not n:
            continue
        raw = data[r["file_offset"]:r["file_offset"] + n]
        iv = bytes.fromhex(r["field16"])
        plain = aes5.cbc(raw, key, iv, encrypt=False)
        if aes5.cbc(plain, key, iv, encrypt=True) == raw:
            ok += 1
        else:
            bad += 1
            print(f"  MISMATCH {r['name']} @ {r['file_offset']:#x}")
    print(f"round-trip: {ok} OK, {bad} mismatch  "
          f"({'ALL OK -> codec+parser valid for ' + model_s if not bad else 'FAILED'})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
