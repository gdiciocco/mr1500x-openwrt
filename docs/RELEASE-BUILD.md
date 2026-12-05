# Reproducing the desktop kit

The desktop release and the optional source archive serve different users. The named release ZIP contains the runtime recipe and factory reconstruction data. Userspace source downloads are separate from installation.

## Kernel

The official vendor ZIP and extracted donor are pinned in `tools/portable_prepare.py`. The desktop tool extracts both stock recovery files. It decodes the donor kernel, applies the two BSDIFF40 deltas, encodes the result using the checksum-verified LZMA SDK 4.06 from the OpenWrt mirror, then validates the complete recovery container. On Windows the SDK supplies its own encoder. No target compiler is used on the desktop.

| Item | SHA-256 |
| --- | --- |
| Stock recovery kernel | `440f192d5e62144a18b8b84325627a60b3295c9be02d2a1130001bf39d297154` |
| Portable performance kernel #3 | `452ea2228ed8228d44d59ae110bbc91cb17025755f31a5145169956af1c56b4c` |
| Stock recovery filesystem | `e831c0ab0f0926844b1be43701893ee716d81bc4224a82e3bbb812f469f964cd` |
| Public source-built OpenWrt filesystem used by the desktop kit | `0e8fc331dae05af24f487235ab922d88303d9f68c8506646ff40e481c72c1c95` |

The portable kernel is the byte-identical hardware-tested reference. To build from source, `bash prepare.sh` uses the pinned board SDK and `tools/build_bridge_kernel.sh`. A fresh link can produce different build IDs. `tools/check_kernel_build.py` checks the resulting loader, linked channel plan, kernel identity and performance features. The two source patches under `patches/` are the editable form of the changes. `tools/generate_kernel_recipe.py` regenerates the deltas from the two reference kernel containers with the maintainer dependency `bsdiff4==1.4.4`.

## Root filesystem

On Ubuntu 22.04 x86-64, run `bash prepare.sh --factory-root` to build the complete filesystem from public sources and a pinned donor. It validates the image and prints its SHA-256. The vendor radio and thermal configuration comes from the donor on the machine doing the build. The generated full root and donor stay local.

The desktop template omits the two compressed SquashFS fragment payloads that contain vendor data. The release provides the other bytes in those fragments with the vendor ranges cleared. On the user's PC, Python extracts the 39 files from the verified donor, fills those ranges, then recreates the LZMA2 payloads. The resulting image must match the complete reference above, including the filesystem metadata, file modes, device nodes and boot seal.

Maintainer commands for the pinned reference build:

```sh
python3 tools/portable_factory.py --donor official.bin --stockfs BUILD_DIR/stockfs \
  --standard-root BUILD_DIR/out/mr1500x-root-r6cr.bin --release-data /tmp/mr1500x-factory-data
python3 tools/package_desktop.py --revision HEAD --donor official.bin \
  --factory-data /tmp/mr1500x-factory-data --output /tmp/mr1500x-bridge-v0.2.0.zip
```

The packager validates reconstruction before adding the three named factory assets to a Git archive. For a new reference image, review the changed input, refresh the pinned digests, and validate both preparation modes before tagging. Keep hardware backups and user profiles outside the release build directory.

The optional `mr1500x-userspace-sources-v0.2.0.tar.gz` release asset contains the pinned OpenWrt and feeds snapshots, target package sources, and the sources of the vendor overlay and GPIO modules. The fork itself supplies the board scripts, rootfs partition module, hostapd patch, kernel changes and build configuration. The original board SDK and toolchain are available from the manufacturer's pinned GPL download in `build_image.sh`. To assemble the optional source archive from a completed build:

```sh
bash tools/package_userspace_sources.sh BUILD_DIR mr1500x-userspace-sources-v0.2.0.tar.gz
```

Inspect the package license notices in the corresponding upstream sources and see [LICENSE](../LICENSE) and [COPYING](../COPYING).
