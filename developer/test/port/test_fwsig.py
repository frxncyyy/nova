"""Unit tests for the model-portable fingerprint core (tools/port13/fwsig.py). No firmware workspace required."""
import os, sys, struct, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools', 'port13'))
import fwsig
from fwreloc import thumb_bl


class TestDecoder(unittest.TestCase):
    """src/fwid.h records real GX80 firmware BL encodings and their targets -- ground truth."""
    CASES = [(0x000a0080, 0xfc36f0b4, 0x1548f0),
             (0x000ac160, 0xf939f209, 0x2b53d6),
             (0x000d0208, 0xfafff0e8, 0x1b880a),
             (0x000e2204, 0xfa12f17b, 0x25d62c)]

    def test_thumb_bl_matches_firmware(self):
        for addr, word, want in self.CASES:
            self.assertEqual(thumb_bl(struct.pack('<I', word), 0, addr), want, f"@ {addr:#x}")


class TestFingerprint(unittest.TestCase):
    def test_norm_hash_is_branch_independent(self):
        """Same function shape, different call displacement -> same fingerprint (the cross-model invariant)."""
        def fn(target, at=0x20000):
            off = (target - (at + 2 + 4)) >> 1
            S = (off >> 23) & 1; i1 = (off >> 22) & 1; i2 = (off >> 21) & 1
            h1 = 0xf000 | (S << 10) | ((off >> 11) & 0x3ff)
            h2 = 0xd000 | (((~i1 & 1) ^ S) << 13) | (((~i2 & 1) ^ S) << 11) | (off & 0x7ff)
            return b'\x10\xb5' + struct.pack('<HH', h1, h2) + b'\x10\xbd'
        a, b = fn(0x154800), fn(0x300000)
        self.assertNotEqual(a, b)                                   # bytes really differ
        self.assertEqual(fwsig.norm_hash(a, 0, len(a)), fwsig.norm_hash(b, 0, len(b)))

    def test_match_pairs_by_shape(self):
        ref = {0x1000: b'AAAA', 0x2000: b'BBBB', 0x3000: b'CCCC'}
        tgt = {0x8000: b'BBBB', 0x9000: b'AAAA', 0xa000: b'CCCC'}
        self.assertEqual(fwsig.match(ref, tgt), {0x1000: 0x9000, 0x2000: 0x8000, 0x3000: 0xa000})

    def test_match_refuses_ambiguous(self):
        self.assertEqual(fwsig.match({0x1000: b'X', 0x2000: b'X'}, {0x5000: b'X'}), {})


class TestSelftest(unittest.TestCase):
    def test_module_selftest_passes(self):
        self.assertEqual(fwsig._selftest(), 0)


if __name__ == '__main__':
    unittest.main()
