"""BTC-R2 native checks; run from the Crust root with PYTHONPATH=.

These tests exercise encoding.crust through the reference interpreter only.
The rust-bitcoin comparison lives in replay.py.
"""
import random
import unittest
from pathlib import Path

from compiler.interp import call, load_module

U64_MAX = (1 << 64) - 1
MODULE = load_module(Path(__file__).with_name("encoding.crust").read_text())
BOUNDARIES = [0, 1, 251, 252, 253, 254, 255, 256,
              65534, 65535, 65536, 65537,
              4294967294, 4294967295, 4294967296, 4294967297,
              (1 << 63) - 1, 1 << 63, U64_MAX - 1, U64_MAX]


def compact(value):
    n = call(MODULE, "compact_len", value)
    return bytes(call(MODULE, "compact_byte", value, i) for i in range(n))


def compact_decode(data):
    slots = list(data) + [0] * (9 - len(data))
    return (call(MODULE, "compact_status", len(data), *slots),
            call(MODULE, "compact_value", len(data), *slots))


def le_decode(width, data):
    slots = list(data) + [0] * (8 - len(data))
    return (call(MODULE, "le_status", width, len(data), *slots),
            call(MODULE, "le_value", width, len(data), *slots))


class CompactSizeTests(unittest.TestCase):
    def test_known_vectors(self):
        vectors = {
            0: "00", 1: "01", 252: "fc", 253: "fdfd00", 255: "fdff00",
            256: "fd0001", 65535: "fdffff", 65536: "fe00000100",
            4294967295: "feffffffff", 4294967296: "ff0000000001000000",
            U64_MAX: "ffffffffffffffffff",
        }
        for value, hexed in vectors.items():
            self.assertEqual(compact(value).hex(), hexed)
            self.assertEqual(compact_decode(bytes.fromhex(hexed)), (0, value))

    def test_round_trip_boundaries_and_seeded(self):
        rng = random.Random(20261226)
        values = BOUNDARIES + [rng.randrange(1 << 64) for _ in range(512)]
        for value in values:
            self.assertEqual(compact_decode(compact(value)), (0, value))
            # One past the end is the refusal sentinel, never a byte.
            n = call(MODULE, "compact_len", value)
            self.assertEqual(call(MODULE, "compact_byte", value, n), 256)

    def test_refusals(self):
        self.assertEqual(compact_decode(b"")[0], 1)                 # truncated
        self.assertEqual(compact_decode(b"\xfd\x01")[0], 1)         # truncated
        self.assertEqual(compact_decode(b"\x01\x00")[0], 2)         # extra
        self.assertEqual(compact_decode(b"\xfd\x42\x00")[0], 3)     # non-canonical
        self.assertEqual(compact_decode(b"\xfe\x42\x00\x00\x00")[0], 3)
        self.assertEqual(compact_decode(b"\xff" + b"\x42" + b"\x00" * 7)[0], 3)
        self.assertEqual(compact_decode(b"\xfd\xfd\x00"), (0, 253))
        # Invalid byte slot inside the stated length.
        self.assertEqual(call(MODULE, "compact_status", 1, 300, 0, 0, 0, 0, 0, 0, 0, 0), 4)
        # Refusals never carry a value.
        self.assertEqual(compact_decode(b"\xfd\x42\x00")[1], 0)


class LittleEndianTests(unittest.TestCase):
    def test_known_vectors(self):
        for width, value, hexed in [(2, 0x1234, "3412"), (4, 0x12345678, "78563412"),
                                    (8, 0x0102030405060708, "0807060504030201"),
                                    (2, 65535, "ffff"), (4, 4294967295, "ffffffff"),
                                    (8, U64_MAX, "ffffffffffffffff")]:
            got = bytes(call(MODULE, "le_byte", value, width, i) for i in range(width))
            self.assertEqual(got.hex(), hexed)
            self.assertEqual(le_decode(width, got), (0, value))

    def test_too_wide_and_bad_width(self):
        self.assertEqual(call(MODULE, "le_byte", 65536, 2, 0), 256)
        self.assertEqual(call(MODULE, "le_byte", 4294967296, 4, 0), 256)
        self.assertEqual(call(MODULE, "le_byte", 1, 3, 0), 256)
        self.assertEqual(le_decode(3, b"\x01\x00\x00")[0], 4)
        self.assertEqual(le_decode(2, b"\x01")[0], 1)        # truncated
        self.assertEqual(le_decode(2, b"\x01\x00\x00")[0], 2)  # extra

    def test_seeded_round_trip(self):
        rng = random.Random(20261226)
        for width in (2, 4, 8):
            for _ in range(256):
                value = rng.randrange(1 << (8 * width))
                got = bytes(call(MODULE, "le_byte", value, width, i)
                            for i in range(width))
                self.assertEqual(got, value.to_bytes(width, "little"))
                self.assertEqual(le_decode(width, got), (0, value))


if __name__ == "__main__":
    unittest.main()
