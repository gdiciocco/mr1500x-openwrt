#!/usr/bin/env bash
# Build the public MR1500X kernel #3 using the pinned vendor SDK.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(realpath "${1:?Pass the work directory used by build_image.sh}")
jobs=${2:-4}
src=$work/gpl/MR60Xv2_GPLcode/sdk/openwrt-21.02/target/linux
out=$work/bridge-kernel-v3
mkdir -p "$out" "$work/out"
if [[ ! -f $out/.patched ]]; then
    temp=$(mktemp -d "$out/source.XXXXXX")
    cp -a "$src"/{linux-4.4,target,rtknet} "$temp/"
    cp "$work/gpl/MR60Xv2_GPLcode/build/kernel.config" "$temp/linux-4.4/.config"
    sed -i 's/^# CONFIG_OVERLAY_FS is not set$/CONFIG_OVERLAY_FS=m/' "$temp/linux-4.4/.config"
    grep -qx 'CONFIG_OVERLAY_FS=m' "$temp/linux-4.4/.config"
    patch --batch --forward --fuzz=0 -d "$temp" -p1 < "$repo/patches/kernel-it-dfs-source.patch"
    patch --batch --forward --fuzz=0 -d "$temp/linux-4.4" -p1 < "$repo/patches/kernel3-performance.patch"
    mv "$temp" "$out/source"
    touch "$out/.patched"
fi
bsp=$out/source
kernel=$bsp/linux-4.4
toolchains=("$work"/msdk/msdk-*/bin/mipsel-linux-uclibc-gcc)
[[ ${#toolchains[@]} == 1 && -x ${toolchains[0]} ]]
export ARCH=mips CROSS_COMPILE=${toolchains[0]%gcc}
export DIR_LINUX="$kernel" DIR_ROOT="$bsp" DIR_BOARD="$bsp/target"
export KBUILD_BUILD_USER=mr1500x KBUILD_BUILD_HOST=packet-recv-type
export KBUILD_BUILD_TIMESTAMP='Sat Dec 5 00:14:05 UTC 2026' KBUILD_BUILD_VERSION=3
make -C "$kernel" olddefconfig
make -C "$kernel" -j"$jobs" vmlinux
make -C "$kernel/rtkload"
python3 "$repo/tools/kernel_image.py" inspect "$kernel/rtkload/linux.bin"
python3 "$repo/tools/check_kernel_build.py" "$kernel" "${CROSS_COMPILE}nm"
cp "$kernel/rtkload/linux.bin" "$work/out/it-kernel.bin"
