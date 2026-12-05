"""Native-Python donor/recovery preparation for the MR1500X bridge kit.

The default mode prepares kernel #3 and both stock recovery files. Factory
mode also reconstructs the OpenWrt filesystem from the release template and
the user's official donor. Source builders may supply their own root image.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from contextlib import contextmanager
import urllib.request
import zipfile

import extract_stock_rootfs as vendor
import kernel_image
import mk_cvimg
import prepare_bundle as bundle

FIRMWARE_URL = "https://static.mercusys.com/software/MR1500X_V2_1.1.3_Build_2025061020250902063658.zip"
FIRMWARE_ZIP_SHA256 = "b7b2fe9dc738929313f05bb41e2e347557f168d44833e54a193770e195a64d7c"
DONOR_BIN_SHA256 = bundle.DONOR
ITALIAN_KERNEL_SHA256 = "452ea2228ed8228d44d59ae110bbc91cb17025755f31a5145169956af1c56b4c"
MAX_FIRMWARE_BYTES = 64 * 1024 * 1024
MAX_ROOT_IMAGE_BYTES = 0x600000 + 16
MAX_KERNEL_IMAGE_BYTES = 0x3C0000


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def firmware_bin_from_zip(data: bytes, *, check_zip_hash: bool = True) -> bytes:
    """Return the one expected donor .bin from a verified official ZIP."""
    if check_zip_hash and sha256(data) != FIRMWARE_ZIP_SHA256:
        raise ValueError("Firmware ZIP SHA-256 does not match the pinned official download")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            candidates = [i for i in archive.infolist()
                          if not i.is_dir() and i.filename.lower().endswith(".bin")]
            matches = [i for i in candidates
                       if sha256(archive.read(i)) == DONOR_BIN_SHA256]
            if len(matches) != 1:
                raise ValueError("Firmware ZIP must contain exactly one pinned official donor image")
            return archive.read(matches[0])
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid firmware ZIP") from exc


def firmware_bin_or_zip(data: bytes) -> bytes:
    """Accept only the pinned raw donor or the pinned official ZIP."""
    if data.startswith(b"PK\x03\x04"):
        return firmware_bin_from_zip(data)
    if sha256(data) != DONOR_BIN_SHA256:
        raise ValueError("Input is neither the pinned firmware ZIP nor the pinned donor .bin")
    return data


def read_bounded(path: Path, limit: int) -> bytes:
    """Read a local input while enforcing the same explicit size caps as fetches."""
    with Path(path).open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Input exceeds size limit ({limit} bytes): {path}")
    return data


def stock_images(donor: bytes) -> tuple[bytes, bytes]:
    """Extract and validate the official stock root container and kernel."""
    if sha256(donor) != DONOR_BIN_SHA256:
        raise ValueError("Donor image SHA-256 does not match the official firmware")
    stock_root = vendor.section(donor, "file-system")
    os_image = vendor.section(donor, "os-image")
    if stock_root[:4] != b"hsqs" or not vendor.check_gate(stock_root):
        raise ValueError("Donor stock rootfs is not a valid sealed SquashFS")
    if len(os_image) < 16 or os_image[:4] != b"cr6c":
        raise ValueError("Donor os-image does not start with the expected kernel container")
    kernel_len = int.from_bytes(os_image[12:16], "big") + 16
    if kernel_len > len(os_image):
        raise ValueError("Donor kernel container length exceeds os-image section")
    stock_kernel = os_image[:kernel_len]
    kernel_image.inspect(stock_kernel)
    return (mk_cvimg.build(b"r6cr", 0x80F00000, 0x400000, stock_root),
            stock_kernel)


def _download(url: str, limit: int) -> bytes:
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeded the expected size limit")
    return data


@contextmanager
def _output_lock(output: Path):
    """Serialize commits to a prepared directory without adding files to it."""
    lock_path = output.parent / ("." + output.name + ".portable-prepare.lock")
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            if lock.read(1) == b"":
                lock.seek(0)
                lock.write(b"\0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def prepare_local(donor: bytes, output: Path, openwrt_root: bytes | None = None,
                  italian_kernel: bytes | None = None, fetch=_download) -> dict[str, str]:
    """Write verified local recovery images and, optionally, a fresh-install kit.

    With no `openwrt_root`, only the stock root/kernel and optional Italian
    kernel are prepared, making this safe for repair of an existing install.
    When supplied, the root must be an explicitly selected locally built image;
    only then are the pinned offline relay packages fetched.
    """
    stock_root, stock_kernel = stock_images(donor)
    if openwrt_root is not None and not 16 <= len(openwrt_root) <= MAX_ROOT_IMAGE_BYTES:
        raise ValueError("Locally built root image is outside the permitted size bounds")
    images = {"stock-root.bin": stock_root, "stock-kernel.bin": stock_kernel}
    if italian_kernel is None:
        from portable_kernel import build as build_portable_kernel
        italian_kernel = build_portable_kernel(stock_kernel)
    if sha256(italian_kernel) != ITALIAN_KERNEL_SHA256:
        raise ValueError("Italian kernel does not match the reviewed, pinned portable target")
    images["it-kernel.bin"] = italian_kernel
    if openwrt_root is not None:
        images["openwrt-root.bin"] = openwrt_root
    for name, data in images.items():
        bundle.validate(name, data)

    payloads = dict(images)
    if openwrt_root is not None:
        for name, (feed, expected) in bundle.PACKAGES.items():
            url = f"https://downloads.openwrt.org/releases/21.02.7/packages/mipsel_24kc/{feed}/{name}"
            data = fetch(url, 1024 * 1024)
            if sha256(data) != expected:
                raise ValueError(f"Package checksum failed for {name}")
            payloads[name] = data
    manifest = {name: sha256(data) for name, data in payloads.items()}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix=".portable-") as temp:
        stage = Path(temp)
        for name, data in payloads.items():
            (stage / name).write_bytes(data)
        (stage / "images.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                            encoding="utf-8")
        with _output_lock(output):
            # Invalidate any previous commit before changing payloads. If a
            # move fails, verifiers see no manifest. Serialize commits so two
            # concurrent profiles cannot publish a mixed set.
            (output / "images.json").unlink(missing_ok=True)
            known = set(bundle.IMAGES) | set(bundle.PACKAGES)
            for stale in known - set(payloads):
                (output / stale).unlink(missing_ok=True)
            for name in payloads:
                (stage / name).replace(output / name)
            (stage / "images.json").replace(output / "images.json")
    return manifest


def prepare_from_file(output: Path, firmware_path: Path | None = None,
                      openwrt_root_path: Path | None = None,
                      italian_kernel_path: Path | None = None,
                      fetch=_download, *, factory_data: Path | None = None) -> dict[str, str]:
    """Wizard-friendly API: use a local ZIP/BIN, or download the pinned ZIP."""
    source = (read_bounded(firmware_path, MAX_FIRMWARE_BYTES) if firmware_path
              else fetch(FIRMWARE_URL, MAX_FIRMWARE_BYTES))
    donor = firmware_bin_or_zip(source)
    root_image = read_bounded(openwrt_root_path, MAX_ROOT_IMAGE_BYTES) if openwrt_root_path else None
    if factory_data is not None:
        if root_image is not None:
            raise ValueError("Choose either the release template or a root filesystem you built.")
        import portable_factory
        root_image = portable_factory.build(donor, factory_data)
    kernel_image_bytes = (read_bounded(italian_kernel_path, MAX_KERNEL_IMAGE_BYTES)
                          if italian_kernel_path else None)
    return prepare_local(donor, output, root_image, kernel_image_bytes, fetch)


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path,
                        help="official firmware ZIP or raw donor .bin; default downloads pinned ZIP")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--factory", action="store_true", help="assemble the first-install filesystem from the release template")
    modes.add_argument("--openwrt-root", type=Path,
                        help="optional locally built r6cr image (enables fresh-install files)")
    parser.add_argument("--italian-kernel", type=Path,
                        help="optional candidate .bin, accepted only at the reviewed SHA-256 pin")
    parser.add_argument("--output", type=Path, required=True,
                        help="prepared directory for local use")
    args = parser.parse_args(argv)
    manifest = prepare_from_file(args.output, args.firmware, args.openwrt_root,
                                 args.italian_kernel, factory_data=(Path(__file__).resolve().parents[1] / "release-data")
                                 if args.factory else None)
    print(f"Prepared {len(manifest)} verified local files in {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
