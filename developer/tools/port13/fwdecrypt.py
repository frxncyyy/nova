#!/usr/bin/env python3
"""fwdecrypt.py -- build a decrypted firmware workspace from a Panasonic UPD .bin, using a known AES-5 key.

The emulator/resolver workspace (decrypted_v1x/program.plaintext.bin, postboot*, osdover, ...) is "bring your own"
because it is Panasonic's code. This tool reproduces it from the *public* firmware download, so a workspace never has
to be stored or shared -- only the 16-byte per-model key does.

    python3 fwdecrypt.py GX80_V13.bin  out/decrypted_v13/                 # GX80: key is the in-repo research key
    python3 fwdecrypt.py G80_V11.bin   out/decrypted_g80/  --key <32hex>  # another model: supply that model's key

What it does: parse the UPD directory (installer/gx80inst/rebuild.records), then for every encMode=3 (flags==3)
component, AES-5 CBC-decrypt it (installer/gx80inst/aes5) with the key and the component's own IV, and write
<name>.plaintext.bin. The model code in the .bin header is read automatically.

Keys are model-specific (verified: the GX80 key produces noise on GX7). encMode=3 keys are not published for most bodies
(open-camera-firmware/keys.json has only GM1/GM5); for a new model the key must be extracted from the camera or
researched. A decrypt is "right" when the program image begins with an ARM reset vector (ldr pc, ...) and, for a known
build, its version words match src/fwid.h -- this tool prints the program's first bytes so that can be checked.
"""
import sys, os, argparse, hashlib

_REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(_REPO, 'installer'))
from gx80inst import rebuild, aes5                                          # noqa: E402


def decrypt_workspace(binpath, outdir, key=None, verbose=True):
    key = bytes.fromhex(key) if key else rebuild.KEY
    data = open(binpath, 'rb').read()
    model = data[12:28].split(b'\0')[0]
    recs = rebuild.records(data, model)
    os.makedirs(outdir, exist_ok=True)
    written = []
    for r in recs:
        if r['flags'] != 3:
            continue
        raw = data[r['file_offset']:r['file_offset'] + r['bytes']]
        plain = aes5.cbc(raw, key, bytes.fromhex(r['field16']), encrypt=False)
        outp = os.path.join(outdir, r['name'] + '.plaintext.bin')
        open(outp, 'wb').write(plain)
        written.append((r['name'], len(plain), plain[:4]))
        if verbose:
            note = ''
            if r['name'] == 'program':
                arm_reset = (plain[3] >> 4) == 0xe and plain[3] & 0xf in (0x5, 0xa)   # cond=AL, ldr/b (reset vector)
                note = '  <- ARM reset vector OK' if arm_reset else '  <- NOT ARM (wrong key?)'
            print(f"  {r['name']:<14} {len(plain):>9} B  first4={plain[:4].hex()}{note}")
    if verbose:
        print(f"model={model.decode('ascii','replace')}  components={len(written)}  key={key.hex()}")
    return model, written


def main():
    ap = argparse.ArgumentParser(description='Decrypt a Panasonic UPD firmware into a plaintext workspace.')
    ap.add_argument('bin'); ap.add_argument('outdir')
    ap.add_argument('--key', help='32-hex-char AES-5 key (default: the in-repo GX80 research key)')
    a = ap.parse_args()
    decrypt_workspace(a.bin, a.outdir, a.key)


if __name__ == '__main__':
    main()
