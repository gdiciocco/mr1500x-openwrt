"""Verify the linked country table and the stream actually carried by the loader."""
import hashlib
import lzma
from pathlib import Path
import struct
import subprocess
import sys

import kernel_image

TABLE_SHA = "69a68a8ea0902597bf062af3d2afc88f684d2042bb870acbfb1bd3e6e86c0a1f"


def verify(kernel, nm):
    loader = kernel / "rtkload"
    image = (loader / "linux.bin").read_bytes()
    kernel_image.inspect(image)
    stream = (loader / "vmlinux_img.gz").read_bytes()
    plain = (loader / "vmlinux_img").read_bytes()
    if image[16:-2] != (loader / "nfjrom").read_bytes() or image.count(stream) != 1:
        raise ValueError("The kernel container does not contain the expected loader and stream")
    if stream[8:13] != bytes.fromhex("6d00008000") or int.from_bytes(stream[13:21], "little") != len(plain):
        raise ValueError("Unexpected loader LZMA settings or size")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
    if decoder.decompress(stream[8:]) != plain or not decoder.eof or len(decoder.unused_data) > 32:
        raise ValueError("Loader stream does not reproduce the raw kernel")
    # The first word is the vendor stream type. The loader places the flat
    # kernel at the board's fixed KSEG0 base, below the loader at 0x80f00000.
    start = 0x80000000
    entry = int.from_bytes(stream[4:8], "little")
    elf = (kernel / "vmlinux").read_bytes()
    if stream[:4] != bytes.fromhex("00000003") or start + len(plain) >= 0x80F00000 or entry != struct.unpack_from("<I", elf, 24)[0]:
        raise ValueError("Unexpected decompression range or entry address")
    symbols = subprocess.check_output([nm, "-S", str(kernel / "vmlinux")], text=True)
    symbol, = [line.split() for line in symbols.splitlines() if line.endswith(" country_chplan_map")]
    offset, size = int(symbol[0], 16) - start, int(symbol[1], 16)
    table = plain[offset:offset + size]
    if size != 1195 or hashlib.sha256(table).hexdigest() != TABLE_SHA:
        raise ValueError("Linked radio channel table differs from the hardware-tested table")
    if b"mr1500x@bridge-kit" not in plain:
        raise ValueError("Public kernel build marker is missing")
    print("Verified loader, decompressed kernel, entry point and hardware-tested country table.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2])
