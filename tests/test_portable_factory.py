"""Portable factory reconstruction tests; no proprietary fixture is bundled."""
import hashlib
import json
import lzma
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import portable_factory as factory
import prepare_bundle as bundle


def sha(data):
    return hashlib.sha256(data).hexdigest()


def xz(data):
    return lzma.compress(data, format=lzma.FORMAT_XZ,
                         filters=[{"id": lzma.FILTER_LZMA2,
                                   "dict_size": 262144, "preset": 6}])


class PortableFactoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="portable-factory-test-")
        self.root = Path(self.tmp.name)
        self.stockfs = self.root / "stockfs"
        self.conf = self.stockfs / "etc" / "conf" / "rtl8832bre" / "RFE50"
        self.conf.mkdir(parents=True)
        self.files = {}
        unique = [b"RF-fixture-%02d-" % i + hashlib.sha256(bytes([i])).digest()
                  for i in range(38)]
        for i in range(39):
            data = unique[0] if i == 38 else unique[i]
            rel = f"etc/conf/rtl8832bre/RFE50/table{i:02d}.dat"
            (self.root / "stockfs" / rel).write_bytes(data)
            self.files[rel] = data
        first = unique[:20] + [unique[0], unique[0]]
        second = unique[20:] + [unique[0]]
        self.target_blocks = [b"first\0".join(first), b"second\0".join(second)]
        self.source_fs = b"".join(xz(data) for data in unique)
        self.donor = b"synthetic pinned donor"
        self.image = self._target_image()
        self.release = self.root / "portable-factory"
        self.release.mkdir()
        self.old = (factory.DONOR_SHA256, factory.TARGET_ROOT_SHA256,
                    factory.RECIPE_SHA256, factory.vendor.section, bundle.validate)
        factory.DONOR_SHA256 = sha(self.donor)
        factory.TARGET_ROOT_SHA256 = sha(self.image)
        factory.RECIPE_SHA256 = "test recipe sha is supplied during generation"
        factory.vendor.section = lambda _donor, _section: self.source_fs
        bundle.validate = lambda _role, _data: None

    def tearDown(self):
        (factory.DONOR_SHA256, factory.TARGET_ROOT_SHA256,
         factory.RECIPE_SHA256, factory.vendor.section, bundle.validate) = self.old
        self.tmp.cleanup()

    def _target_image(self):
        payload = b"".join(xz(block) for block in self.target_blocks) + b"tail"
        header = (b"r6cr" + (0x80F00000).to_bytes(4, "big") +
                  (0x400000).to_bytes(4, "big") + len(payload).to_bytes(4, "big"))
        return header + payload

    def test_generate_scrubbed_two_block_release_and_exact_reconstruction(self):
        recipe = factory.generate(self.donor, self.stockfs, self.image, self.release)
        self.assertEqual(recipe["rf_file_count"], 39)
        self.assertEqual(len(recipe["blocks"]), 2)
        self.assertEqual(len(list(self.release.iterdir())), 3)
        template = (self.release / factory.TEMPLATE_NAME).read_bytes()
        cleared = (self.release / factory.BLOCKS_NAME).read_bytes()
        self.assertEqual(template[:16], bytes(16))
        self.assertTrue(all(template[b["payload_offset"]:
                                     b["payload_offset"] + b["payload_size"]] ==
                            bytes(b["payload_size"]) for b in recipe["blocks"]))
        self.assertFalse(any(data in template or data in cleared for data in self.files.values()))
        # One file's donor bytes are referenced by multiple paths and fragment
        # occurrences. All identical locations must be cleared and restored.
        duplicate = next(g for g in recipe["groups"] if len(g["paths"]) == 2)
        self.assertGreaterEqual(len(duplicate["destinations"]), 3)
        recipe_path = self.release / factory.RECIPE_NAME
        factory.RECIPE_SHA256 = sha(recipe_path.read_bytes())
        self.assertEqual(factory.build(self.donor, self.release), self.image)

    def test_wrong_donor_fails_before_decompression(self):
        factory.generate(self.donor, self.stockfs, self.image, self.release)
        factory.vendor.section = mock.Mock(side_effect=AssertionError("decoder called too early"))
        with self.assertRaisesRegex(ValueError, "Donor image SHA-256"):
            factory.build(b"wrong", self.release)
        factory.vendor.section.assert_not_called()

    def test_template_and_recipe_pins_fail_before_decompression(self):
        factory.generate(self.donor, self.stockfs, self.image, self.release)
        recipe_path = self.release / factory.RECIPE_NAME
        factory.RECIPE_SHA256 = sha(recipe_path.read_bytes())
        factory.vendor.section = mock.Mock(side_effect=AssertionError("decoder called too early"))
        template_path = self.release / factory.TEMPLATE_NAME
        original = template_path.read_bytes()
        template_path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        with self.assertRaisesRegex(ValueError, "template or cleared blocks"):
            factory.build(self.donor, self.release)
        factory.vendor.section.assert_not_called()
        template_path.write_bytes(original)

        recipe = json.loads(recipe_path.read_text())
        recipe["version"] = 999
        recipe_path.write_text(json.dumps(recipe))
        with self.assertRaisesRegex(ValueError, "recipe failed its compiled-in SHA"):
            factory.build(self.donor, self.release)
        factory.vendor.section.assert_not_called()

    def test_wrong_standard_root_fails_before_donor_decode(self):
        factory.vendor.section = mock.Mock(side_effect=AssertionError("decoder called too early"))
        with self.assertRaisesRegex(ValueError, "reviewed standard target"):
            factory.generate(self.donor, self.stockfs, self.image + b"x", self.release)
        factory.vendor.section.assert_not_called()


if __name__ == "__main__":
    unittest.main()
