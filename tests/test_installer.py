import hashlib
import json
import io
import struct
import tarfile
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import start
import mk_cvimg
import uboot_fs_seal
import check_kernel_build


class Installer(unittest.TestCase):
    def test_vendor_prefix_can_vary_but_entry_address_must_match(self):
        entry = 0x80000040
        elf = bytes(24) + struct.pack("<I", entry)
        for prefix in (1, 2, 3):
            stream = struct.pack(">I", prefix) + struct.pack("<I", entry)
            self.assertEqual(check_kernel_build.check_load_range(stream, 4096, elf), 0x80000000)
        wrong = bytes(4) + struct.pack("<I", entry + 4)
        with self.assertRaises(ValueError):
            check_kernel_build.check_load_range(wrong, 4096, elf)
        with self.assertRaises(ValueError):
            check_kernel_build.check_load_range(stream, 16, elf)

    def test_setup_archive_keeps_credentials_out_of_files_on_the_pc(self):
        data = b"synthetic profile\n"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "sample.ipk").write_bytes(b"fixture")
            packages = {"sample.ipk": ("base", hashlib.sha256(b"fixture").hexdigest())}
            with patch.object(start, "PREPARED", path), patch.dict(start.bundle.PACKAGES, packages, clear=True):
                result = start.setup_archive(data)
                self.assertEqual(list(path.iterdir()), [path / "sample.ipk"])
                with tarfile.open(fileobj=io.BytesIO(result)) as contents:
                    self.assertEqual(contents.extractfile("profile").read(), data)
                    self.assertEqual(contents.getmember("profile").mode, 0o600)
                    self.assertEqual(contents.extractfile("packages/sample.ipk").read(), b"fixture")
                (path / "sample.ipk").write_bytes(b"modified")
                with self.assertRaises(ValueError):
                    start.setup_archive(data)

    def test_profile_handles_punctuation_and_utf8_without_shell_interpolation(self):
        ssid = "Lab '$ réseau"
        passphrase = 'abc DEF"$123'
        lines = start.profile(ssid, passphrase, "IT", "198.51.100.40/24", "198.51.100.1").decode().splitlines()
        self.assertEqual(lines, [ssid, hashlib.pbkdf2_hmac("sha1", passphrase.encode(), ssid.encode(), 4096, 32).hex(),
                                 "IT", "198.51.100.40", "255.255.255.0", "198.51.100.1"])

    def test_rejects_bad_profile_before_contact(self):
        ok = ["Example", "passphrase", "IT", "198.51.100.40/24", "198.51.100.1"]
        for field, value in [(0, "bad\nname"), (0, "x" * 33), (1, "short"), (2, "ZZZ"),
                             (3, "192.168.77.40/24"), (3, "198.51.100.0/24"), (4, "198.51.100.40"),
                             (4, "203.0.113.1"), (3, "198.51.100.40")]:
            args = ok.copy()
            args[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                start.profile(*args)

    def test_rootfs_damage_and_stock_substitution(self):
        data = mk_cvimg.build(b"r6cr", 0x80F00000, 0x400000, uboot_fs_seal.seal(b"hsqs" + bytes(4000)))
        start.bundle.validate("openwrt-root.bin", data)
        for name, image in [("stock-root.bin", data), ("it-kernel.bin", data),
                            ("openwrt-root.bin", data[:-1]), ("openwrt-root.bin", data[:-1] + b"\x01")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                start.bundle.validate(name, image)

    def test_incomplete_preparation_stops_before_network(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(start, "PREPARED", Path(temp)):
            (Path(temp) / "images.json").write_text(json.dumps({}))
            with patch.object(start.tftp_push, "main") as push, self.assertRaises(ValueError):
                start.flash("it-kernel.bin")
            push.assert_not_called()

    def test_existing_bridge_update_never_writes_rootfs_or_replaces_profile(self):
        with patch.object(start, "prepare") as prep, patch.object(start, "flash", return_value=True) as flash, \
                patch.object(start, "tune_existing") as tune, patch("builtins.input", side_effect=["y", "y"]):
            start.guided_upgrade()
        prep.assert_called_once_with("1")
        flash.assert_called_once_with("it-kernel.bin")
        tune.assert_called_once()

    def test_cancelled_kernel_transfer_skips_tuning(self):
        with patch.object(start, "prepare"), patch.object(start, "flash", return_value=False), \
                patch.object(start, "tune_existing") as tune, patch("builtins.input", return_value="y"):
            start.guided_upgrade()
        tune.assert_not_called()

    def test_factory_wizard_stops_if_rootfs_readiness_is_unknown(self):
        with patch.object(start, "prepare") as prep, patch.object(start, "flash", return_value=None) as flash, \
                patch.object(start, "system_check") as check, patch("builtins.input", return_value="y"):
            start.guided_factory()
        prep.assert_called_once_with("2")
        flash.assert_called_once_with("openwrt-root.bin")
        check.assert_not_called()

    def test_factory_wizard_can_keep_stock_kernel(self):
        with patch.object(start, "prepare"), patch.object(start, "flash", return_value=True) as flash, \
                patch.object(start, "system_check"), patch.object(start, "configure", return_value=True) as configure, \
                patch.object(start, "tune_existing") as tune, patch("builtins.input", side_effect=["y", "y", "n", "y"]):
            start.guided_factory()
        flash.assert_called_once_with("openwrt-root.bin")
        configure.assert_called_once()
        tune.assert_not_called()

    def test_recovery_page_required_after_operator_confirmation(self):
        with patch.object(start, "verified", return_value={"openwrt-root.bin": "fake"}), \
                patch("builtins.input", return_value="MR1500X v2.0"), \
                patch.object(start.tftp_handshake_check, "verify_http", return_value=(False, "LuCI")), \
                patch.object(start.tftp_push, "main") as push, self.assertRaises(ValueError):
            start.flash("openwrt-root.bin")
        push.assert_not_called()

    def test_recovery_kernel_requires_local_country(self):
        with patch.object(start, "verified", return_value={"it-kernel.bin": "fake"}), patch("builtins.input", return_value="DE"), \
                patch.object(start.tftp_handshake_check, "verify_http") as probe:
            start.flash("it-kernel.bin")
        probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
