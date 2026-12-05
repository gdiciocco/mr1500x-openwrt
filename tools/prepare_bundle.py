"""Export validated local images, official recovery files and offline packages."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import urllib.request

import extract_stock_rootfs as vendor
import kernel_image
import mk_cvimg

DONOR = "511897d33b32bb766ae2778b38770c9ea65fa2f51ec140216ba1cba5951939d4"
STOCK_KERNEL = "440f192d5e62144a18b8b84325627a60b3295c9be02d2a1130001bf39d297154"
STOCK_ROOT = "e831c0ab0f0926844b1be43701893ee716d81bc4224a82e3bbb812f469f964cd"
PACKAGES = {
    "relayd_2020-04-25-f4d759be-1_mipsel_24kc.ipk":
        ("base", "1251221d85accc3820078d1846e2f93bc7dde4f16a7949f24cfd729e97a2b2d3"),
    "luci-proto-relay_git-19.307.61018-284918b_all.ipk":
        ("luci", "b9e55872931051a465f1255b08a5f3e4bce77616f97fdffe9b6e38c88927695c"),
}
IMAGES = ("openwrt-root.bin", "it-kernel.bin", "stock-root.bin", "stock-kernel.bin")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(name, data):
    if name not in IMAGES:
        raise ValueError("Unknown image role")
    if "kernel" in name:
        kernel_image.inspect(data)
        if name == "stock-kernel.bin" and digest(data) != STOCK_KERNEL:
            raise ValueError("Unexpected stock kernel")
        return
    header = struct.unpack_from(">4sIII", data)
    if header != (b"r6cr", 0x80F00000, 0x400000, len(data) - 16):
        raise ValueError("Invalid root filesystem header")
    body = data[16:]
    if len(body) % 2 or not body.startswith(b"hsqs") or vendor.sum16(body) or not vendor.check_gate(body):
        raise ValueError("Invalid root filesystem checksum or boot seal")
    if name == "stock-root.bin":
        if digest(data) != STOCK_ROOT:
            raise ValueError("Unexpected stock root filesystem")
    elif len(body) > 0x600000:
        raise ValueError("Root filesystem exceeds the reserved space")


def export(work, out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        donor, = (work / "fwzip").glob("*.bin")
        data = donor.read_bytes()
        if digest(data) != DONOR:
            raise ValueError("Expected the pinned official firmware")
        stock = vendor.section(data, "file-system")
        os_image = vendor.section(data, "os-image")
        kernel_end = 16 + struct.unpack_from(">I", os_image, 12)[0]
        images = {
            "openwrt-root.bin": (work / "out/mr1500x-root-r6cr.bin").read_bytes(),
            "it-kernel.bin": (work / "out/it-kernel.bin").read_bytes(),
            "stock-root.bin": mk_cvimg.build(b"r6cr", 0x80F00000, 0x400000, stock),
            "stock-kernel.bin": os_image[:kernel_end],
        }
        manifest = {}
        for name, image in images.items():
            validate(name, image)
            (stage / name).write_bytes(image)
            manifest[name] = digest(image)
        for name, (feed, expected) in PACKAGES.items():
            url = f"https://downloads.openwrt.org/releases/21.02.7/packages/mipsel_24kc/{feed}/{name}"
            with urllib.request.urlopen(url, timeout=90) as response:
                package = response.read(1024 * 1024)
            if digest(package) != expected:
                raise ValueError(f"Package checksum failed for {name}")
            (stage / name).write_bytes(package)
            manifest[name] = expected
        # Publish the manifest last. Interrupted exports cannot pass verification.
        for name in manifest:
            (stage / name).replace(out / name)
        marker = stage / "images.json"
        marker.write_text(json.dumps(manifest, indent=2) + "\n")
        marker.replace(out / marker.name)
    print("READY. Keep the prepared folder with the installer, including both stock recovery files.")


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
