#!/usr/bin/env python3
"""fwkeyfind.py -- recover a model's AES-5 content key by brute-testing a byte blob against its own firmware.

The encMode=3 key is NOT in the downloadable firmware ciphertext; it lives as a 16-byte constant in the camera's
program image, which is in RAM while the camera runs (GX80: RAM 0x7d2ba8). So the key is recovered by reading camera
RAM over the vendor USB service interface (04da:2370) -- exactly what NOVA already does via gx80_ram_patch.read -- and
then finding, in that dump, the 16 bytes that correctly decrypt the model's own firmware.

This tool does the "find" half, offline and deterministically: for every 16-byte-aligned window of the blob, try it as
the key, decrypt the first blocks of the firmware's `program` component, and accept it when the result begins with an
ARM reset vector (cond=AL ldr pc / branch) -- the same correctness signal fwdecrypt.py uses. No guessing: a key is
reported only when it actually decrypts the real firmware.

    # prove it: the GX80 program contains its own key
    python3 fwkeyfind.py GX80_V13.bin  program.plaintext.bin
    # real use on a new model: dump a chunk of the camera's program RAM, then
    python3 fwkeyfind.py G80__V16.bin  g80_ram_dump.bin

The blob can be a full RAM dump, a decrypted image, or any bytes that might contain the key. Reading the camera's RAM is
the one step this tool does not do (it needs the camera); everything after the dump is here.
"""
import sys, os, argparse, struct

_REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(_REPO, 'installer'))
from gx80inst import rebuild, aes5                                          # noqa: E402


def _program_component(binpath):
    data = open(binpath, 'rb').read()
    model = data[12:28].split(b'\0')[0]
    for r in rebuild.records(data, model):
        if r['name'] == 'program':
            raw = data[r['file_offset']:r['file_offset'] + r['bytes']]
            return model, raw, bytes.fromhex(r['field16'])
    raise SystemExit('no program component in ' + binpath)


def _screen(b):
    """Cheap screen on one decrypted block: first word is `ldr pc,[pc,#imm]` (0xe59ff0xx, 20 fixed bits) and the next
    three words are ARM cond=AL (top nibble 0xe). Panasonic program images begin with this (GX80: 0xe59ff070)."""
    if len(b) < 16:
        return False
    w0, w1, w2, w3 = struct.unpack_from('<4I', b, 0)
    return (w0 & 0xfffff000) == 0xe59ff000 and all((w >> 28) == 0xe for w in (w1, w2, w3))


def _confirm(b):
    """Stronger: on 256 decrypted bytes, demand the ldr-pc start and that most words are cond=AL ARM (real code). A wrong
    key gives ~1/16 cond=AL per word, so >=12/16 is essentially impossible by chance."""
    if not _screen(b):
        return False
    words = struct.unpack_from('<64I', b, 0)
    return sum((w >> 28) == 0xe for w in words[:16]) >= 12


def _keylike(w):
    """A 16-byte key is high-entropy: skip code and zero/padding regions cheaply before spending an AES decrypt."""
    return len(set(w)) >= 12


def find_key(binpath, blobpath, step=1, verbose=True):
    model, raw, iv = _program_component(binpath)
    blob = open(blobpath, 'rb').read()
    head = raw[:16]                                                          # one CBC block is enough to screen
    tried = 0
    for o in range(0, len(blob) - 16, step):
        cand = blob[o:o + 16]
        if not _keylike(cand):                                              # entropy pre-filter: skip code/zeros
            continue
        tried += 1
        if _screen(aes5.cbc(head, cand, iv, encrypt=False)):
            if _confirm(aes5.cbc(raw[:256], cand, iv, encrypt=False)):
                if verbose:
                    print(f"KEY FOUND for model {model.decode('ascii','replace')}: {cand.hex()}")
                    print(f"  at blob offset {o:#x} ({tried} AES tried)")
                return cand.hex()
    if verbose:
        print(f"no key found in {blobpath} ({tried} candidates AES-tested) for model {model.decode('ascii','replace')}")
    return None


def main():
    ap = argparse.ArgumentParser(description='Recover an AES-5 key from a blob by decrypt-testing a firmware .bin.')
    ap.add_argument('bin'); ap.add_argument('blob')
    ap.add_argument('--step', type=int, default=1, help='byte stride between candidates (default 1; use 4 for aligned-only, faster)')
    a = ap.parse_args()
    key = find_key(a.bin, a.blob, a.step)
    sys.exit(0 if key else 1)


if __name__ == '__main__':
    main()
