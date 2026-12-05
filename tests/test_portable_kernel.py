"""Network-backed verification for the donor-dependent kernel recipe."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import urllib.request
import zipfile

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / "tools"
import sys
sys.path.insert(0, str(TOOLS))

import extract_stock_rootfs
import kernel_image
import portable_kernel

FIRMWARE_URL = "https://static.mercusys.com/software/MR1500X_V2_1.1.3_Build_2025061020250902063658.zip"
FIRMWARE_ZIP_SHA256 = "b7b2fe9dc738929313f05bb41e2e347557f168d44833e54a193770e195a64d7c"
FIRMWARE_BIN_SHA256 = "511897d33b32bb766ae2778b38770c9ea65fa2f51ec140216ba1cba5951939d4"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PortableKernel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        supplied = os.environ.get("MR1500X_DONOR_ZIP")
        if supplied:
            zip_bytes = Path(supplied).read_bytes()
        else:
            with urllib.request.urlopen(FIRMWARE_URL, timeout=90) as response:
                zip_bytes = response.read()
        if sha(zip_bytes) != FIRMWARE_ZIP_SHA256:
            raise RuntimeError("Official donor firmware ZIP hash mismatch")
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".bin")]
            if len(names) != 1:
                raise RuntimeError("Donor ZIP must contain one firmware image")
            firmware = archive.read(names[0])
        if sha(firmware) != FIRMWARE_BIN_SHA256:
            raise RuntimeError("Official donor firmware image hash mismatch")
        os_image = extract_stock_rootfs.section(firmware, "os-image")
        length = 16 + struct.unpack_from(">I", os_image, 12)[0]
        cls.stock_kernel = os_image[:length]
        if kernel_image.inspect(cls.stock_kernel)["container_sha256"] != portable_kernel.STOCK_KERNEL_SHA256:
            raise RuntimeError("The donor did not yield the pinned stock kernel")

    def test_exact_published_kernel_hash_including_container(self):
        rebuilt = portable_kernel.build(self.stock_kernel)
        result = kernel_image.inspect(rebuilt)
        self.assertEqual(len(rebuilt), 3906578)
        self.assertEqual(result["container_sha256"], portable_kernel.TARGET_KERNEL_SHA256)
        self.assertEqual(sha(rebuilt), portable_kernel.TARGET_KERNEL_SHA256)

    def test_wrong_donor_is_refused(self):
        wrong = bytearray(self.stock_kernel)
        wrong[0] ^= 0x20
        with self.assertRaises((ValueError, struct.error)):
            portable_kernel.build(bytes(wrong))

    def test_wrong_patch_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="mr1500x-kernel-recipe-") as temp:
            data_dir = Path(temp)
            for name in ("kernel-3-raw.bsdiff", "kernel-3-loader.bsdiff"):
                shutil.copyfile(REPO / "release-data" / name, data_dir / name)
            patch_path = data_dir / "kernel-3-loader.bsdiff"
            patch = bytearray(patch_path.read_bytes())
            patch[-1] ^= 1
            patch_path.write_bytes(patch)
            with self.assertRaisesRegex(ValueError, "loader patch SHA-256 mismatch"):
                portable_kernel.build(self.stock_kernel, release_data=data_dir)


if __name__ == "__main__":
    unittest.main(verbosity=2)
