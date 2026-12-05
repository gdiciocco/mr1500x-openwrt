"""Verify the linked country table and the stream actually carried by the loader."""
import hashlib
import lzma
from pathlib import Path
import struct
import subprocess
import sys

import kernel_image

TABLE_SHA = "69a68a8ea0902597bf062af3d2afc88f684d2042bb870acbfb1bd3e6e86c0a1f"


def check_load_range(stream, size, elf):
    # The vendor prefix varies. The entry is at byte four.
    start = 0x80000000
    entry = struct.unpack_from("<I", stream, 4)[0]
    if not start <= entry < start + size < 0x80F00000 or entry != struct.unpack_from("<I", elf, 24)[0]:
        raise ValueError("Unexpected decompression range or entry address")
    return start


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
    start = check_load_range(stream, len(plain), (kernel / "vmlinux").read_bytes())
    symbols = subprocess.check_output([nm, "-S", str(kernel / "vmlinux")], text=True)
    symbol, = [line.split() for line in symbols.splitlines() if line.endswith(" country_chplan_map")]
    offset, size = int(symbol[0], 16) - start, int(symbol[1], 16)
    table = plain[offset:offset + size]
    if size != 1195 or hashlib.sha256(table).hexdigest() != TABLE_SHA:
        raise ValueError("Linked radio channel table differs from the hardware-tested table")
    if b"Linux version 4.4.176 (mr1500x@packet-recv-type)" not in plain or b") #3 " not in plain:
        raise ValueError("Public kernel #3 build marker is missing")
    if not any(row.split()[-1:] == ["phl_dbg_cmd_int_mit"] for row in symbols.splitlines()):
        raise ValueError("PCIe RX interrupt moderation command is missing")
    packet_header = (kernel / "include/uapi/linux/if_packet.h").read_text()
    if not any(row.split()[:3] == ["#define", "PACKET_RECV_TYPE", "24"] for row in packet_header.splitlines()):
        raise ValueError("OpenWrt packet socket option 24 is missing")
    print("Verified loader, kernel #3 identity, entry point, Italian channel plan and performance patches.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2])
