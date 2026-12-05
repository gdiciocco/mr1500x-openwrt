"""Offline unit checks for portable donor preparation."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import kernel_image
import mk_cvimg
import portable_prepare as portable
import prepare_bundle as bundle


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PortablePrepareTests(unittest.TestCase):
    def test_zip_and_raw_inputs_require_exact_pins(self):
        donor = b"official donor fixture"
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, "w") as archive:
            archive.writestr("firmware.bin", donor)
            archive.writestr("readme.txt", "fixture")
        old_donor, old_zip = portable.DONOR_BIN_SHA256, portable.FIRMWARE_ZIP_SHA256
        try:
            portable.DONOR_BIN_SHA256 = sha(donor)
            portable.FIRMWARE_ZIP_SHA256 = sha(archive_bytes.getvalue())
            self.assertEqual(portable.firmware_bin_or_zip(archive_bytes.getvalue()), donor)
            self.assertEqual(portable.firmware_bin_or_zip(donor), donor)
            with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
                portable.firmware_bin_or_zip(archive_bytes.getvalue() + b"x")
            with self.assertRaisesRegex(ValueError, "neither"):
                portable.firmware_bin_or_zip(b"untrusted")
        finally:
            portable.DONOR_BIN_SHA256, portable.FIRMWARE_ZIP_SHA256 = old_donor, old_zip

    def test_local_recovery_only_and_optional_fresh_install(self):
        donor = b"donor fixture"
        stockfs = bytearray(1024)
        stockfs[:4] = b"hsqs"
        stock_kernel = mk_cvimg.build(b"cr6c", 0x80F00000, 0x40000, bytes(4096))
        patched_kernel = mk_cvimg.build(b"cr6c", 0x80F00000, 0x40000, bytes([1]) * 4096)
        old = (portable.DONOR_BIN_SHA256, portable.ITALIAN_KERNEL_SHA256,
               portable.vendor.section, portable.vendor.check_gate, bundle.STOCK_ROOT,
               bundle.STOCK_KERNEL, bundle.PACKAGES)
        try:
            portable.DONOR_BIN_SHA256 = sha(donor)
            portable.ITALIAN_KERNEL_SHA256 = sha(patched_kernel)
            portable.vendor.section = lambda blob, name: bytes(stockfs) if name == "file-system" else stock_kernel
            portable.vendor.check_gate = lambda data: True
            stock_container = mk_cvimg.build(b"r6cr", 0x80F00000, 0x400000, bytes(stockfs))
            bundle.STOCK_ROOT = sha(stock_container)
            bundle.STOCK_KERNEL = sha(stock_kernel)
            bundle.PACKAGES = {"test.ipk": ("base", sha(b"ipk"))}
            with tempfile.TemporaryDirectory() as temp:
                out = Path(temp)
                only_recovery = portable.prepare_local(donor, out, italian_kernel=patched_kernel)
                self.assertEqual(set(only_recovery), {"stock-root.bin", "stock-kernel.bin", "it-kernel.bin"})
                self.assertFalse((out / "openwrt-root.bin").exists())
                self.assertEqual(kernel_image.inspect((out / "stock-kernel.bin").read_bytes())["checksum"], "PASS")
                self.assertEqual(json.loads((out / "images.json").read_text()), only_recovery)

                # Only explicit local rootfs input triggers fresh-install IPKs.
                manifest = portable.prepare_local(donor, out, stock_container,
                                                  italian_kernel=patched_kernel,
                                                  fetch=lambda _url, _limit: b"ipk")
                self.assertIn("openwrt-root.bin", manifest)
                self.assertEqual((out / "test.ipk").read_bytes(), b"ipk")
                recovery = portable.prepare_local(donor, out, italian_kernel=patched_kernel)
                self.assertEqual(set(recovery), {"stock-root.bin", "stock-kernel.bin", "it-kernel.bin"})
                self.assertFalse((out / "openwrt-root.bin").exists())
                self.assertFalse((out / "test.ipk").exists())
        finally:
            (portable.DONOR_BIN_SHA256, portable.ITALIAN_KERNEL_SHA256,
             portable.vendor.section, portable.vendor.check_gate, bundle.STOCK_ROOT,
             bundle.STOCK_KERNEL, bundle.PACKAGES) = old

    def test_failed_publish_invalidates_old_manifest(self):
        donor = b"donor fixture"
        stockfs = bytearray(1024)
        stockfs[:4] = b"hsqs"
        kernel = mk_cvimg.build(b"cr6c", 0x80F00000, 0x40000, bytes(4096))
        old = (portable.DONOR_BIN_SHA256, portable.ITALIAN_KERNEL_SHA256,
               portable.vendor.section, portable.vendor.check_gate, bundle.STOCK_ROOT,
               bundle.STOCK_KERNEL)
        try:
            portable.DONOR_BIN_SHA256 = sha(donor)
            portable.ITALIAN_KERNEL_SHA256 = sha(kernel)
            portable.vendor.section = lambda blob, name: bytes(stockfs) if name == "file-system" else kernel
            portable.vendor.check_gate = lambda data: True
            bundle.STOCK_ROOT = sha(mk_cvimg.build(b"r6cr", 0x80F00000, 0x400000, bytes(stockfs)))
            bundle.STOCK_KERNEL = sha(kernel)
            with tempfile.TemporaryDirectory() as temp:
                out = Path(temp)
                portable.prepare_local(donor, out, italian_kernel=kernel)
                original_replace = Path.replace

                def fail_one(source, target):
                    if Path(target) == out / "stock-kernel.bin":
                        raise OSError("fixture interrupted publication")
                    return original_replace(source, target)

                with mock.patch.object(Path, "replace", fail_one):
                    with self.assertRaisesRegex(OSError, "interrupted"):
                        portable.prepare_local(donor, out, italian_kernel=kernel)
                self.assertFalse((out / "images.json").exists())
        finally:
            (portable.DONOR_BIN_SHA256, portable.ITALIAN_KERNEL_SHA256,
             portable.vendor.section, portable.vendor.check_gate,
             bundle.STOCK_ROOT, bundle.STOCK_KERNEL) = old


if __name__ == "__main__":
    unittest.main()
