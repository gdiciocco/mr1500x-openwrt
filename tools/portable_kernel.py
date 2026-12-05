"""Rebuild the tested MR1500X #3 kernel from an official stock kernel donor.

This recipe distributes BSDIFF data for the LZMA-decoded kernel and loader
prefix, never a complete kernel image. The exact LZMA 4.06 SDK encoder is
downloaded on demand and SHA-256 checked before it is used.
"""
from __future__ import annotations

import bz2
import hashlib
import json
import lzma
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import tempfile
import urllib.request
import zipfile

import kernel_image

HERE = Path(__file__).resolve().parent
DEFAULT_RELEASE_DATA = HERE.parent / "release-data"
HEADER_BYTES = 16
LOADER_BYTES = 10248
RAW_LZMA_OFFSET = HEADER_BYTES + LOADER_BYTES

STOCK_KERNEL_SHA256 = "440f192d5e62144a18b8b84325627a60b3295c9be02d2a1130001bf39d297154"
STOCK_RAW_SHA256 = "370801df470e98a682b8b7223fbf71c2099999e5ed97a0097b982f35ae539f26"
TARGET_RAW_SHA256 = "8be40d4954177a823abae0a43034aae3cedfab295189a9d45d6b56a4ded8c0c1"
TARGET_KERNEL_SHA256 = "452ea2228ed8228d44d59ae110bbc91cb17025755f31a5145169956af1c56b4c"
TARGET_LOADER_SHA256 = "7545363c7cc8c9db69023e8f415e76e4198d3f3841868093cfbe3e5bb422c9d1"
TARGET_RAW_BYTES = 13510368
RAW_PATCH_SHA256 = "984d77ca0a64855cee9f6e04d99d9f2edc2e229ce0aada8d4ba68307df24242d"
LOADER_PATCH_SHA256 = "9f76e1480d3d63aa2b92f4c4094ffa5e09f03767e9a29f181db6e630ff7a92b7"
TRAILER_SHA256 = "92ce3998d390cb073b06d6ab05c5cf874480f7e7dc709581e1b04f309a45c738"
TRAILER = bytes.fromhex("000000768f72ee") + bytes(804)

SDK_URL = "https://mirror2.openwrt.org/sources/lzma406.zip"
SDK_SHA256 = "855b181829c673f664d4009402ea1b1142f8857eb08d151c8cd4c375ed4a8cca"
SDK_ENCODER_SHA256 = "8457ac5138561c2ac4bdc88be2caccb4ac023a4ac28fa2a34b21e501aae704e0"
MAX_SDK_BYTES = 1024 * 1024


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bsdiff_int(data: bytes, offset: int) -> int:
    if offset + 8 > len(data):
        raise ValueError("Truncated BSDIFF integer")
    value = int.from_bytes(data[offset:offset + 8], "little")
    magnitude = value & ((1 << 63) - 1)
    return -magnitude if value & (1 << 63) else magnitude


def _apply_bsdiff(old: bytes, patch: bytes, expected_size: int) -> bytes:
    """Apply the BSDIFF40 format with Python's standard-library bzip2 decoder."""
    if len(patch) < 32 or patch[:8] != b"BSDIFF40":
        raise ValueError("Bad or truncated BSDIFF patch")
    ctrl_len = _read_bsdiff_int(patch, 8)
    diff_len = _read_bsdiff_int(patch, 16)
    new_size = _read_bsdiff_int(patch, 24)
    if min(ctrl_len, diff_len, new_size) < 0 or new_size != expected_size:
        raise ValueError("BSDIFF patch has invalid lengths")
    ctrl_end = 32 + ctrl_len
    diff_end = ctrl_end + diff_len
    if diff_end > len(patch):
        raise ValueError("BSDIFF patch streams are truncated")
    try:
        ctrl = bz2.decompress(patch[32:ctrl_end])
        diff = bz2.decompress(patch[ctrl_end:diff_end])
        extra = bz2.decompress(patch[diff_end:])
    except (OSError, EOFError) as error:
        raise ValueError("BSDIFF patch stream is invalid") from error

    out = bytearray(new_size)
    old_pos = new_pos = ctrl_pos = diff_pos = extra_pos = 0
    steps = 0
    while new_pos < new_size:
        steps += 1
        if steps > new_size + 1 or ctrl_pos + 24 > len(ctrl):
            raise ValueError("BSDIFF control stream is invalid")
        add_len = _read_bsdiff_int(ctrl, ctrl_pos)
        copy_len = _read_bsdiff_int(ctrl, ctrl_pos + 8)
        seek = _read_bsdiff_int(ctrl, ctrl_pos + 16)
        ctrl_pos += 24
        if add_len < 0 or copy_len < 0 or new_pos + add_len + copy_len > new_size:
            raise ValueError("BSDIFF operation exceeds output bounds")
        if diff_pos + add_len > len(diff):
            raise ValueError("BSDIFF diff stream is truncated")
        for index in range(add_len):
            source_pos = old_pos + index
            old_byte = old[source_pos] if 0 <= source_pos < len(old) else 0
            out[new_pos + index] = (diff[diff_pos + index] + old_byte) & 0xFF
        new_pos += add_len
        old_pos += add_len
        diff_pos += add_len
        if extra_pos + copy_len > len(extra):
            raise ValueError("BSDIFF extra stream is truncated")
        out[new_pos:new_pos + copy_len] = extra[extra_pos:extra_pos + copy_len]
        new_pos += copy_len
        extra_pos += copy_len
        old_pos += seek
    if (ctrl_pos != len(ctrl) or diff_pos != len(diff) or
            extra_pos != len(extra)):
        raise ValueError("BSDIFF patch contains trailing operations or data")
    return bytes(out)


def _sdk_archive(cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    archive = cache_dir / f"lzma406-{SDK_SHA256}.zip"
    if archive.exists() and _sha(archive.read_bytes()) == SDK_SHA256:
        return archive
    fd, partial_name = tempfile.mkstemp(prefix="lzma406-", suffix=".download", dir=cache_dir)
    os_close_fd = fd
    partial = Path(partial_name)
    try:
        with os.fdopen(os_close_fd, "wb") as out, urllib.request.urlopen(SDK_URL, timeout=60) as response:
            data = response.read(MAX_SDK_BYTES + 1)
            if len(data) > MAX_SDK_BYTES:
                raise ValueError("Pinned LZMA SDK download exceeds 1 MiB")
            out.write(data)
        if _sha(partial.read_bytes()) != SDK_SHA256:
            raise ValueError("LZMA SDK archive checksum mismatch")
        partial.replace(archive)
    finally:
        partial.unlink(missing_ok=True)
    return archive


def _encoder(cache_dir: Path) -> tuple[Path, Path | None]:
    """Return the checked encoder and, on POSIX, the extracted source tree."""
    archive = _sdk_archive(cache_dir)
    if platform.system() == "Windows":
        exe = cache_dir / f"lzma406-{SDK_ENCODER_SHA256}.exe"
        if not exe.exists() or _sha(exe.read_bytes()) != SDK_ENCODER_SHA256:
            with zipfile.ZipFile(archive) as source:
                names = [name for name in source.namelist() if name.lower().endswith("/lzma.exe") or name.lower() == "lzma.exe"]
                if len(names) != 1:
                    raise ValueError("Pinned LZMA SDK does not contain one encoder")
                data = source.read(names[0])
            if _sha(data) != SDK_ENCODER_SHA256:
                raise ValueError("LZMA encoder checksum mismatch")
            fd, temp_name = tempfile.mkstemp(prefix="lzma406-", suffix=".exe", dir=cache_dir)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                Path(temp_name).replace(exe)
            finally:
                Path(temp_name).unlink(missing_ok=True)
        return exe, None

    source_dir = cache_dir / f"lzma406-source-{SDK_SHA256}"
    executable = source_dir / "SRC/7zip/Compress/LZMA_Alone/lzma"
    if source_dir.exists() and not executable.exists():
        shutil.rmtree(source_dir)
    if not executable.exists():
        stage = Path(tempfile.mkdtemp(prefix="lzma406-source-", dir=cache_dir))
        try:
            with zipfile.ZipFile(archive) as source:
                for entry in source.infolist():
                    relative = Path(entry.filename)
                    if relative.is_absolute() or ".." in relative.parts or ":" in entry.filename:
                        raise ValueError("Unsafe path in pinned LZMA SDK archive")
                    dest = stage / relative
                    if entry.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(source.read(entry))
            stage_exe = stage / "SRC/7zip/Compress/LZMA_Alone/lzma"
            subprocess.run(["make", "-C", str(stage_exe.parent),
                            "CXX=g++ -O3 -Wall -fpermissive"], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                stage.replace(source_dir)
            except OSError:
                if not executable.exists():
                    raise
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return executable, source_dir


def _encode(raw: bytes, cache_dir: Path) -> bytes:
    encoder, _source_tree = _encoder(cache_dir)
    with tempfile.TemporaryDirectory(prefix="mr1500x-kernel-") as temp:
        root = Path(temp)
        raw_path = root / "vmlinux_img"
        output_path = root / "vmlinux_img.gz"
        raw_path.write_bytes(raw)
        subprocess.run([str(encoder), "e", raw_path.name, output_path.name, "-lc1", "-lp2"],
                       cwd=root,
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        result = output_path.read_bytes()
    if len(result) < 13 or result[:5] != bytes.fromhex("6d00008000"):
        raise ValueError("LZMA 4.06 produced an unexpected stream")
    if int.from_bytes(result[5:13], "little") != len(raw):
        raise ValueError("LZMA 4.06 output length field is incorrect")
    return result


def _wrap_kernel(nfjrom: bytes) -> bytes:
    payload_len = len(nfjrom) + 2
    header = struct.pack(">4sIII", b"cr6c", 0x80F00000, 0x40000, payload_len)
    checksum = (-sum(word[0] for word in struct.iter_unpack(">H", nfjrom))) & 0xFFFF
    # nfjrom is even length. The two-byte checksum closes the payload sum.
    result = header + nfjrom + checksum.to_bytes(2, "big")
    kernel_image.inspect(result)
    return result


def build(stock_kernel: bytes, release_data: Path | None = None,
          encoder_cache: Path | None = None) -> bytes:
    """Build the exact #3 container from the pinned official stock kernel.

    ``stock_kernel`` is the exact ``os-image`` CR6C kernel extracted from the
    official 1.1.3 donor. Optional paths are exposed for deterministic tests.
    """
    data_dir = Path(release_data) if release_data is not None else DEFAULT_RELEASE_DATA
    cache_dir = Path(encoder_cache) if encoder_cache is not None else Path.home() / ".cache" / "mr1500x-openwrt"
    info = kernel_image.inspect(stock_kernel)
    if info["container_sha256"] != STOCK_KERNEL_SHA256:
        raise ValueError("Unexpected donor kernel; use the pinned official MR1500X 1.1.3 donor")
    if len(stock_kernel) < RAW_LZMA_OFFSET + 13:
        raise ValueError("Stock donor kernel is truncated before its LZMA stream")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
    try:
        stock_raw = decoder.decompress(stock_kernel[RAW_LZMA_OFFSET:])
    except lzma.LZMAError as error:
        raise ValueError("Stock donor kernel LZMA stream is invalid") from error
    if not decoder.eof or _sha(stock_raw) != STOCK_RAW_SHA256:
        raise ValueError("Stock donor decoded kernel does not match the pinned base")

    raw_patch = (data_dir / "kernel-3-raw.bsdiff").read_bytes()
    if _sha(raw_patch) != RAW_PATCH_SHA256:
        raise ValueError("Kernel raw patch SHA-256 mismatch")
    target_raw = _apply_bsdiff(stock_raw, raw_patch, TARGET_RAW_BYTES)
    if _sha(target_raw) != TARGET_RAW_SHA256:
        raise ValueError("Kernel raw patch failed its SHA-256 check")

    loader_patch = (data_dir / "kernel-3-loader.bsdiff").read_bytes()
    if _sha(loader_patch) != LOADER_PATCH_SHA256:
        raise ValueError("Kernel loader patch SHA-256 mismatch")
    loader = _apply_bsdiff(stock_kernel[HEADER_BYTES:HEADER_BYTES + LOADER_BYTES],
                           loader_patch, LOADER_BYTES)
    if _sha(loader) != TARGET_LOADER_SHA256:
        raise ValueError("Kernel loader patch failed its SHA-256 check")

    trailer = TRAILER
    if len(trailer) != 811 or _sha(trailer) != TRAILER_SHA256:
        raise ValueError("Kernel trailer recipe failed its SHA-256 check")
    compressed = _encode(target_raw, cache_dir)
    nfjrom = loader + compressed + trailer
    image = _wrap_kernel(nfjrom)
    if _sha(image) != TARGET_KERNEL_SHA256:
        raise ValueError("Reconstructed kernel container differs from tested #3")
    return image


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_kernel", type=Path, help="pinned official donor CR6C kernel")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    image = build(args.stock_kernel.read_bytes())
    args.output.write_bytes(image)
    print(json.dumps({"bytes": len(image), "sha256": _sha(image)}, indent=2))
