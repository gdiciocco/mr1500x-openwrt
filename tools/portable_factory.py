"""Rehydrate RF data into the standard root image using donor-local XZ slices.

The release payload is the standard, pinned public root image with only two
SquashFS fragment block LZMA2 payloads zeroed, plus decoded fragment blocks
whose RF byte ranges are cleared. The recipe contains donor offsets, lengths
and hashes, never vendor table contents. At runtime, Python's standard-library
XZ/LZMA support extracts the pinned donor tables, patches the cleared blocks,
recompresses them, and requires byte identity with the pinned public root.
"""
from __future__ import annotations

import hashlib
import json
import lzma
from pathlib import Path, PurePosixPath
import tempfile

import extract_stock_rootfs as vendor
import prepare_bundle as bundle

DONOR_SHA256 = bundle.DONOR
TARGET_ROOT_SHA256 = "0e8fc331dae05af24f487235ab922d88303d9f68c8506646ff40e481c72c1c95"
RECIPE_SHA256 = "819762ad802eb322358d0ec9a5a68a50fe106ed235250388b204f3386704ca82"
RF_FILE_COUNT = 39
MAX_RF_FILE_BYTES = 64 * 1024
MAX_XZ_OUTPUT_BYTES = 262144
XZ_MAGIC = bytes.fromhex("fd377a585a00")
LZMA2_FILTER = {"id": lzma.FILTER_LZMA2, "dict_size": 262144, "preset": 6}
TEMPLATE_NAME = "rootfs-template.dat"
BLOCKS_NAME = "rf-cleared-blocks.dat"
RECIPE_NAME = "rf-recipe.json"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(p in ("", ".", "..") for p in path.parts):
        raise ValueError(f"Unsafe RF path in recipe: {value!r}")
    if path.parts[:2] != ("etc", "conf"):
        raise ValueError(f"RF path is outside etc/conf: {value!r}")
    return path.as_posix()


def _read_rf_files(stockfs: Path) -> dict[str, bytes]:
    base = Path(stockfs) / "etc" / "conf"
    if not base.is_dir():
        raise ValueError("Donor stockfs path lacks etc/conf")
    paths = sorted(p for p in base.rglob("*") if p.is_file())
    if len(paths) != RF_FILE_COUNT:
        raise ValueError(f"Expected {RF_FILE_COUNT} files under donor etc/conf, found {len(paths)}")
    files = {}
    for path in paths:
        rel = PurePosixPath("etc/conf") / path.relative_to(base).as_posix()
        name = _safe_path(rel.as_posix())
        data = path.read_bytes()
        if not data or len(data) > MAX_RF_FILE_BYTES:
            raise ValueError(f"Invalid donor RF/config file size: {name} ({len(data)} bytes)")
        files[name] = data
    return files


def _find_all(data: bytes, needle: bytes) -> list[int]:
    positions = []
    pos = 0
    while True:
        pos = data.find(needle, pos)
        if pos < 0:
            return positions
        positions.append(pos)
        pos += 1


def _decompress_xz_at(data: bytes, start: int) -> tuple[bytes, int] | None:
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 * 1024 * 1024)
    try:
        decoded = decoder.decompress(data[start:], max_length=MAX_XZ_OUTPUT_BYTES + 1)
    except lzma.LZMAError:
        return None
    if not decoder.eof or len(decoded) > MAX_XZ_OUTPUT_BYTES:
        return None
    stream_size = len(data) - start - len(decoder.unused_data)
    if stream_size <= 0:
        return None
    return decoded, stream_size


def _raw_layout(image: bytes, stream_start: int, stream_size: int,
                decoded: bytes) -> tuple[int, int]:
    """Find and validate the raw LZMA2 payload slot in a SquashFS XZ stream."""
    stream_end = stream_start + stream_size
    found = []
    for payload_start in range(stream_start + 12, min(stream_start + 64, stream_end)):
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW,
                                        filters=[dict(LZMA2_FILTER)])
        try:
            raw_decoded = decoder.decompress(image[payload_start:stream_end],
                                             max_length=MAX_XZ_OUTPUT_BYTES + 1)
        except lzma.LZMAError:
            continue
        if not decoder.eof or raw_decoded != decoded:
            continue
        payload_size = stream_end - payload_start - len(decoder.unused_data)
        if payload_size <= 0:
            continue
        rebuilt = lzma.compress(decoded, format=lzma.FORMAT_RAW,
                                filters=[dict(LZMA2_FILTER)])
        if rebuilt == image[payload_start:payload_start + payload_size]:
            found.append((payload_start, payload_size))
    if len(found) != 1:
        raise ValueError("Could not uniquely verify the raw LZMA2 payload in the SquashFS XZ stream")
    return found[0]


def xz_slices_for_files(files: dict[str, bytes], filesystem: bytes) -> dict[str, dict]:
    """Map donor file bytes to literal slices or complete XZ stream slices."""
    if len(files) != RF_FILE_COUNT:
        raise ValueError(f"Expected {RF_FILE_COUNT} donor files, found {len(files)}")
    recipes: dict[str, dict] = {}
    pending = set(files)
    for name in sorted(pending):
        found = filesystem.find(files[name])
        if found >= 0:
            recipes[name] = {"kind": "literal", "offset": found,
                             "decoded_offset": 0, "decoded_size": len(files[name])}
            pending.remove(name)
    pos = 0
    while pending:
        start = filesystem.find(XZ_MAGIC, pos)
        if start < 0:
            break
        pos = start + 1
        result = _decompress_xz_at(filesystem, start)
        if result is None:
            continue
        decoded, stream_size = result
        for name in sorted(tuple(pending)):
            offset = decoded.find(files[name])
            if offset >= 0:
                recipes[name] = {"kind": "xz", "offset": start,
                                 "compressed_size": stream_size,
                                 "decoded_offset": offset,
                                 "decoded_size": len(decoded)}
                pending.remove(name)
    if pending:
        raise ValueError("Could not locate donor RF files: " + ", ".join(sorted(pending)))
    for name, entry in recipes.items():
        data = files[name]
        if entry["kind"] == "literal":
            recovered = filesystem[entry["offset"]:entry["offset"] + len(data)]
        else:
            start = entry["offset"]
            end = start + entry["compressed_size"]
            decoded = lzma.decompress(filesystem[start:end], format=lzma.FORMAT_XZ,
                                      memlimit=64 * 1024 * 1024)
            begin = entry["decoded_offset"]
            recovered = decoded[begin:begin + len(data)]
        if recovered != data:
            raise ValueError(f"Donor XZ slice failed byte verification: {name}")
        entry.update({"path": name, "file_size": len(data), "file_sha256": sha256(data)})
    return recipes


def _locate_target_blocks(image: bytes, files: dict[str, bytes]) -> list[dict]:
    blocks = []
    pos = 0
    while True:
        start = image.find(XZ_MAGIC, pos)
        if start < 0:
            break
        pos = start + 1
        result = _decompress_xz_at(image, start)
        if result is None:
            continue
        decoded, stream_size = result
        matching = [name for name, data in files.items() if decoded.find(data) >= 0]
        if not matching:
            continue
        payload_offset, payload_size = _raw_layout(image, start, stream_size, decoded)
        blocks.append({"stream_offset": start, "stream_size": stream_size,
                       "payload_offset": payload_offset, "payload_size": payload_size,
                       "decoded_size": len(decoded), "decoded": decoded,
                       "matching_files": matching})
    if len(blocks) != 2:
        raise ValueError(f"Expected two donor-containing XZ fragment blocks, found {len(blocks)}")
    return blocks


def _group_files(files: dict[str, bytes], sources: dict[str, dict]) -> list[dict]:
    groups: dict[str, dict] = {}
    for name, data in sorted(files.items()):
        digest = sha256(data)
        group = groups.setdefault(digest, {"sha256": digest, "size": len(data),
                                           "paths": [], "source": sources[name],
                                           "destinations": []})
        if group["size"] != len(data):
            raise ValueError("SHA-256 collision with inconsistent file lengths")
        group["paths"].append(name)
    return [groups[key] for key in sorted(groups)]


def generate(donor: bytes, stockfs: Path, standard_root: bytes,
             release_data: Path) -> dict:
    """Create a local template and donor-slice recipe from the normal root image."""
    # Pin both inputs before parsing/decompressing any untrusted block data.
    if sha256(donor) != DONOR_SHA256:
        raise ValueError("Donor image SHA-256 does not match the pinned firmware")
    if sha256(standard_root) != TARGET_ROOT_SHA256:
        raise ValueError("Public root image SHA-256 does not match the reviewed standard target")
    bundle.validate("openwrt-root.bin", standard_root)
    files = _read_rf_files(stockfs)
    donor_fs = vendor.section(donor, "file-system")
    source_recipes = xz_slices_for_files(files, donor_fs)
    groups = _group_files(files, source_recipes)
    blocks = _locate_target_blocks(standard_root, files)

    # For every distinct RF file byte string, find all target occurrences. This
    # includes duplicate appearances and shared fragments, not just first hits.
    for group in groups:
        data = files[group["paths"][0]]
        for index, block in enumerate(blocks):
            for offset in _find_all(block["decoded"], data):
                group["destinations"].append({"block": index, "offset": offset})
        if not group["destinations"]:
            raise ValueError(f"Target fragment blocks lack donor RF file {group['paths'][0]}")

    cleared = [bytearray(b["decoded"]) for b in blocks]
    claims: list[dict[int, int]] = [dict() for _ in blocks]
    for group in groups:
        data = files[group["paths"][0]]
        for dest in group["destinations"]:
            claim = claims[dest["block"]]
            for i, value in enumerate(data, dest["offset"]):
                old = claim.get(i)
                if old is not None and old != value:
                    raise ValueError("RF source byte ranges overlap inconsistently")
                claim[i] = value
                cleared[dest["block"]][i] = 0

    # Remove the r6cr wrapper from the release template. Runtime recreates this
    # checked header; the .dat template can never be mistaken for flash input.
    template = bytearray(standard_root)
    template[:16] = bytes(16)
    # Record and scrub any direct raw occurrences outside the XZ payload slots.
    payload_ranges = [(b["payload_offset"], b["payload_offset"] + b["payload_size"])
                      for b in blocks]
    for start, end in payload_ranges:
        template[start:end] = bytes(end - start)
    direct_slots = []
    direct_seen = set()
    for group in groups:
        data = files[group["paths"][0]]
        for offset in _find_all(standard_root, data):
            contained = any(start <= offset and offset + len(data) <= end
                             for start, end in payload_ranges)
            partial = any(offset < end and offset + len(data) > start
                          for start, end in payload_ranges) and not contained
            if partial:
                raise ValueError("A donor table crosses an XZ payload boundary")
            if not contained:
                key = (group["sha256"], offset)
                if key not in direct_seen:
                    direct_seen.add(key)
                    direct_slots.append({"group_sha256": group["sha256"], "offset": offset})
                template[offset:offset + len(data)] = bytes(len(data))
    for group in groups:
        data = files[group["paths"][0]]
        if template.find(data) >= 0 or any(c.find(data) >= 0 for c in cleared):
            raise ValueError(f"RF bytes remain in release template data: {group['paths'][0]}")

    block_manifest = []
    block_payload = bytearray()
    for index, block in enumerate(blocks):
        block_data = bytes(cleared[index])
        block_manifest.append({"stream_offset": block["stream_offset"],
                               "stream_size": block["stream_size"],
                               "payload_offset": block["payload_offset"],
                               "payload_size": block["payload_size"],
                               "decoded_size": block["decoded_size"],
                               "cleared_offset": len(block_payload),
                               "cleared_sha256": sha256(block_data)})
        block_payload.extend(block_data)
    recipe = {"version": 2, "donor_bin_sha256": DONOR_SHA256,
              "target_root_sha256": TARGET_ROOT_SHA256,
              "template_sha256": sha256(bytes(template)),
              "template_bytes": len(template),
              "blocks_sha256": sha256(bytes(block_payload)),
              "blocks_bytes": len(block_payload),
              "blocks": block_manifest, "groups": groups,
              "direct_slots": direct_slots,
              "rf_file_count": len(files)}
    recipe_bytes = (json.dumps(recipe, indent=2) + "\n").encode("utf-8")

    # Prove the runtime reconstruction before staging these local files.
    runtime = _build(donor, {TEMPLATE_NAME: bytes(template), BLOCKS_NAME: bytes(block_payload),
                             RECIPE_NAME: recipe}, sha256(recipe_bytes))
    if runtime != standard_root:
        raise ValueError("Portable reconstruction did not reproduce the pinned public image")
    release_data = Path(release_data)
    release_data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=release_data, prefix=".factory-") as stage_name:
        stage = Path(stage_name)
        (stage / TEMPLATE_NAME).write_bytes(template)
        (stage / BLOCKS_NAME).write_bytes(block_payload)
        (stage / RECIPE_NAME).write_bytes(recipe_bytes)
        # Recipe is the commit marker and is promoted last.
        (release_data / RECIPE_NAME).unlink(missing_ok=True)
        (stage / TEMPLATE_NAME).replace(release_data / TEMPLATE_NAME)
        (stage / BLOCKS_NAME).replace(release_data / BLOCKS_NAME)
        (stage / RECIPE_NAME).replace(release_data / RECIPE_NAME)
    return recipe


def _load_release(release_data: Path | dict) -> tuple[bytes, bytes, bytes]:
    if isinstance(release_data, dict):
        template = release_data[TEMPLATE_NAME]
        blocks = release_data[BLOCKS_NAME]
        recipe = release_data[RECIPE_NAME]
        if isinstance(recipe, dict):
            recipe_bytes = (json.dumps(recipe, indent=2) + "\n").encode("utf-8")
        elif isinstance(recipe, str):
            recipe_bytes = recipe.encode("utf-8")
        else:
            recipe_bytes = recipe
        return template, blocks, recipe_bytes
    release_data = Path(release_data)
    template = (release_data / TEMPLATE_NAME).read_bytes()
    blocks = (release_data / BLOCKS_NAME).read_bytes()
    recipe_bytes = (release_data / RECIPE_NAME).read_bytes()
    return template, blocks, recipe_bytes


def _source_bytes(filesystem: bytes, source: dict, size: int) -> bytes:
    offset = source["offset"]
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("Invalid donor slice offset")
    if source["kind"] == "literal":
        data = filesystem[offset:offset + size]
    elif source["kind"] == "xz":
        length = source["compressed_size"]
        if not isinstance(length, int) or length <= 0 or offset + length > len(filesystem):
            raise ValueError("Invalid donor XZ block range")
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 * 1024 * 1024)
        decoded = decoder.decompress(filesystem[offset:offset + length],
                                     max_length=MAX_XZ_OUTPUT_BYTES + 1)
        if (not decoder.eof or decoder.unused_data or len(decoded) > MAX_XZ_OUTPUT_BYTES or
                len(decoded) != source["decoded_size"]):
            raise ValueError("Donor XZ slice failed structural validation")
        begin = source["decoded_offset"]
        data = decoded[begin:begin + size]
    else:
        raise ValueError("Unknown donor RF encoding")
    if len(data) != size:
        raise ValueError("Donor RF slice is truncated")
    return data


def _build(donor: bytes, release_data: Path | dict, expected_recipe_sha256: str) -> bytes:
    # Fingerprint source and template before parsing or decoding compressed data.
    if sha256(donor) != DONOR_SHA256:
        raise ValueError("Donor image SHA-256 does not match the pinned firmware")
    template, cleared_payload, recipe_bytes = _load_release(release_data)
    if sha256(recipe_bytes) != expected_recipe_sha256:
        raise ValueError("Portable factory recipe failed its compiled-in SHA-256 pin")
    recipe = json.loads(recipe_bytes.decode("utf-8"))
    if (recipe.get("version") != 2 or recipe.get("donor_bin_sha256") != DONOR_SHA256 or
            recipe.get("target_root_sha256") != TARGET_ROOT_SHA256):
        raise ValueError("Portable factory recipe is untrusted or targets another image")
    if (len(template) != recipe.get("template_bytes") or sha256(template) != recipe.get("template_sha256") or
            len(cleared_payload) != recipe.get("blocks_bytes") or
            sha256(cleared_payload) != recipe.get("blocks_sha256")):
        raise ValueError("Portable factory template or cleared blocks failed fingerprint checks")
    if len(recipe.get("blocks", [])) != 2 or recipe.get("rf_file_count") != RF_FILE_COUNT:
        raise ValueError("Portable factory recipe has an unexpected fragment/file count")
    donor_fs = vendor.section(donor, "file-system")

    groups = recipe.get("groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("Portable factory recipe has no RF source groups")
    data_by_hash = {}
    seen_paths = set()
    for group in groups:
        digest = group.get("sha256")
        size = group.get("size")
        paths = group.get("paths")
        if (not isinstance(digest, str) or len(digest) != 64 or not isinstance(size, int) or
                size <= 0 or size > MAX_RF_FILE_BYTES or not isinstance(paths, list) or not paths):
            raise ValueError("Invalid RF source group")
        for name in paths:
            _safe_path(name)
            if name in seen_paths:
                raise ValueError("Duplicate path in portable factory recipe")
            seen_paths.add(name)
        content = _source_bytes(donor_fs, group["source"], size)
        if sha256(content) != digest:
            raise ValueError("Extracted donor RF bytes do not match the recipe hash")
        data_by_hash[digest] = content
    if len(seen_paths) != RF_FILE_COUNT:
        raise ValueError("Portable factory recipe does not cover every RF/config path")

    mutable_blocks = []
    for block in recipe["blocks"]:
        start = block["cleared_offset"]
        size = block["decoded_size"]
        end = start + size
        if (not isinstance(start, int) or start < 0 or size <= 0 or size > MAX_XZ_OUTPUT_BYTES or
                end > len(cleared_payload)):
            raise ValueError("Invalid cleared fragment block range")
        data = cleared_payload[start:end]
        if sha256(data) != block["cleared_sha256"]:
            raise ValueError("Cleared fragment block failed hash verification")
        mutable_blocks.append(bytearray(data))
    if (sum(len(b) for b in mutable_blocks) != len(cleared_payload) or
            [b["cleared_offset"] for b in recipe["blocks"]] !=
            [sum(len(x) for x in mutable_blocks[:i]) for i in range(len(mutable_blocks))]):
        raise ValueError("Cleared fragment block table does not cover its payload")

    claimed: list[dict[int, int]] = [dict() for _ in mutable_blocks]
    for group in groups:
        content = data_by_hash[group["sha256"]]
        destinations = group.get("destinations")
        if not isinstance(destinations, list) or not destinations:
            raise ValueError("RF group has no target fragment ranges")
        for dest in destinations:
            index, offset = dest.get("block"), dest.get("offset")
            if (not isinstance(index, int) or index < 0 or index >= len(mutable_blocks) or
                    not isinstance(offset, int) or offset < 0 or offset + len(content) > len(mutable_blocks[index])):
                raise ValueError("Invalid RF destination range")
            for i, value in enumerate(content, offset):
                old = claimed[index].get(i)
                if old is not None and old != value:
                    raise ValueError("RF destination ranges overlap inconsistently")
                claimed[index][i] = value
                mutable_blocks[index][i] = value

    output = bytearray(template)
    direct_claims: dict[int, int] = {}
    for slot in recipe.get("direct_slots", []):
        digest = slot.get("group_sha256")
        offset = slot.get("offset")
        if digest not in data_by_hash or not isinstance(offset, int) or offset < 0:
            raise ValueError("Invalid direct RF source slot")
        data = data_by_hash[digest]
        if offset + len(data) > len(output) or any(output[offset:offset + len(data)]):
            raise ValueError("Direct RF slot is not clear in the template")
        for i, value in enumerate(data, offset):
            old = direct_claims.get(i)
            if old is not None and old != value:
                raise ValueError("Direct RF source ranges overlap inconsistently")
            direct_claims[i] = value
            output[i] = value

    # Restore the known checked wrapper only after verifying the non-flashable
    # template, block file and exact recipe manifest.
    output[:16] = (b"r6cr" + (0x80F00000).to_bytes(4, "big") +
                   (0x400000).to_bytes(4, "big") + (len(output) - 16).to_bytes(4, "big"))

    for index, block in enumerate(recipe["blocks"]):
        raw = lzma.compress(bytes(mutable_blocks[index]), format=lzma.FORMAT_RAW,
                            filters=[dict(LZMA2_FILTER)])
        payload_offset, payload_size = block["payload_offset"], block["payload_size"]
        if (not isinstance(payload_offset, int) or payload_offset < 0 or
                not isinstance(payload_size, int) or payload_size <= 0 or
                len(raw) != payload_size or payload_offset + payload_size > len(output)):
            raise ValueError("LZMA2 output does not fit the pinned fragment slot")
        if any(output[payload_offset:payload_offset + payload_size]):
            raise ValueError("Pinned LZMA2 payload slot is not zero-filled")
        output[payload_offset:payload_offset + payload_size] = raw
        stream_offset, stream_size = block["stream_offset"], block["stream_size"]
        decoded = lzma.decompress(output[stream_offset:stream_offset + stream_size],
                                  format=lzma.FORMAT_XZ, memlimit=64 * 1024 * 1024)
        if decoded != bytes(mutable_blocks[index]):
            raise ValueError("Rebuilt SquashFS fragment failed XZ verification")

    result = bytes(output)
    if sha256(result) != TARGET_ROOT_SHA256:
        raise ValueError("Reconstructed root image is not byte-identical to the reviewed target")
    bundle.validate("openwrt-root.bin", result)
    return result


def build(donor: bytes, release_data: Path) -> bytes:
    """Return the standard r6cr image with donor-local RF data restored."""
    return _build(donor, release_data, RECIPE_SHA256)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--donor", type=Path, required=True, help="pinned official firmware .bin")
    parser.add_argument("--stockfs", type=Path, required=True, help="locally extracted donor rootfs")
    parser.add_argument("--standard-root", type=Path, required=True, help="pinned standard public root image")
    parser.add_argument("--release-data", type=Path, required=True,
                        help="local release staging directory; never commit generated data")
    args = parser.parse_args()
    recipe = generate(args.donor.read_bytes(), args.stockfs, args.standard_root.read_bytes(),
                      args.release_data)
    print(f"Generated RF-free two-fragment template for {recipe['rf_file_count']} donor files")
