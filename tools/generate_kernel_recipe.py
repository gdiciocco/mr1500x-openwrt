"""Regenerate the public kernel #3 BSDIFF patches from local references.

Maintainer-only use; neither reference container nor extracted raw kernel is
written to release-data. Requires bsdiff4==1.4.4.
"""
import hashlib
import importlib.metadata
import lzma
from pathlib import Path
import sys

import bsdiff4
import portable_kernel as recipe
import kernel_image


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lzma_raw(container):
    if len(container) < recipe.RAW_LZMA_OFFSET + 13:
        raise ValueError("Reference kernel is missing its loader/LZMA stream")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
    raw = decoder.decompress(container[recipe.RAW_LZMA_OFFSET:])
    if not decoder.eof:
        raise ValueError("Reference kernel LZMA stream did not finish")
    consumed = len(container[recipe.RAW_LZMA_OFFSET:]) - len(decoder.unused_data)
    return raw, consumed


def generate(donor: bytes, target: bytes, output_dir: Path):
    if importlib.metadata.version("bsdiff4") != "1.4.4":
        raise ValueError("Use the pinned maintainer dependency: bsdiff4==1.4.4")
    if kernel_image.inspect(donor)["container_sha256"] != recipe.STOCK_KERNEL_SHA256:
        raise ValueError("Donor kernel does not match the pinned official stock image")
    if kernel_image.inspect(target)["container_sha256"] != recipe.TARGET_KERNEL_SHA256:
        raise ValueError("Target reference is not the hardware-tested #3 container")

    donor_raw, _ = lzma_raw(donor)
    target_raw, target_stream_bytes = lzma_raw(target)
    if sha(donor_raw) != recipe.STOCK_RAW_SHA256:
        raise ValueError("Decoded donor kernel differs from the pinned base")
    if sha(target_raw) != recipe.TARGET_RAW_SHA256:
        raise ValueError("Decoded target kernel differs from the pinned #3 build")

    # This stream remainder is the target's seven-byte encoder footer, 804
    # zero bytes from the nfjrom alignment area, and the final CR6C checksum.
    target_tail = target[recipe.RAW_LZMA_OFFSET + target_stream_bytes:]
    expected_tail = recipe.TRAILER + target[-2:]
    if target_tail != expected_tail:
        raise ValueError("Target stream tail differs from the reviewed literal recipe")

    donor_loader = donor[recipe.HEADER_BYTES:recipe.HEADER_BYTES + recipe.LOADER_BYTES]
    target_loader = target[recipe.HEADER_BYTES:recipe.HEADER_BYTES + recipe.LOADER_BYTES]
    if sha(target_loader) != recipe.TARGET_LOADER_SHA256:
        raise ValueError("Target loader prefix hash mismatch")

    banned = (b"C:\\Users\\", b"/home/", b"/var/tmp/mercusys",
              b"192.168.1.", b"192.168.2.")
    if any(marker.lower() in target_raw.lower() for marker in banned):
        raise ValueError("Target raw kernel includes a maintainer path or private address")

    raw_patch = bsdiff4.diff(donor_raw, target_raw)
    loader_patch = bsdiff4.diff(donor_loader, target_loader)
    if sha(raw_patch) != recipe.RAW_PATCH_SHA256 or sha(loader_patch) != recipe.LOADER_PATCH_SHA256:
        raise ValueError("Generated delta differs from the reviewed BSDIFF recipe")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "kernel-3-raw.bsdiff").write_bytes(raw_patch)
    (output_dir / "kernel-3-loader.bsdiff").write_bytes(loader_patch)
    return {"raw_patch_bytes": len(raw_patch), "raw_patch_sha256": sha(raw_patch),
            "loader_patch_bytes": len(loader_patch), "loader_patch_sha256": sha(loader_patch),
            "target_stream_bytes": target_stream_bytes,
            "literal_trailer_bytes": len(recipe.TRAILER), "full_kernel_distributed": False}


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: python tools/generate_kernel_recipe.py STOCK_KERNEL #3_KERNEL release-data")
    result = generate(Path(sys.argv[1]).read_bytes(), Path(sys.argv[2]).read_bytes(), Path(sys.argv[3]))
    for key, value in result.items():
        print(f"{key}: {value}")
