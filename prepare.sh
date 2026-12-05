#!/usr/bin/env bash
# Download, build and verify locally. This step never contacts the router.
set -euo pipefail
umask 022
repo=$(cd "$(dirname "$0")" && pwd)
cd "$repo"
mode=${1:-full}
case "$mode" in
    full|--factory-root) ;;
    *) echo "Usage: bash prepare.sh [--factory-root]" >&2; exit 2 ;;
esac
source /etc/os-release
if [[ $(uname -m) != x86_64 || $ID != ubuntu || $VERSION_ID != 22.04 || $(id -u) == 0 ]]; then
    echo "Use a normal user in Ubuntu 22.04 on an x86-64 PC (WSL 2 is supported)." >&2
    exit 1
fi
work=$HOME/.cache/mr1500x-bridge-v0.1
mkdir -p "$work"
exec 9>"$work/prepare.lock"
flock -n 9 || { echo "Another preparation is running."; exit 1; }
# Keep OpenWrt and all executable files on the native Linux filesystem.
source_dir=$(mktemp -d "$work/kit.XXXXXX")
for path in build_image.sh tools files src modules config patches; do
    cp -R "$repo/$path" "$source_dir/"
done
find "$source_dir" -type f -exec chmod 644 {} +
find "$source_dir" -mindepth 1 -type d -exec chmod 755 {} +
chmod 755 "$source_dir"/files/etc/preinit "$source_dir"/files/etc/init.d/* \
    "$source_dir"/files/etc/rc.button/reset "$source_dir"/files/lib/netifd/wireless/mac80211.sh \
    "$source_dir"/files/sbin/netup "$source_dir"/tools/*.py
jobs=$(nproc)
if (( jobs > 8 )); then jobs=8; fi
packages=(build-essential git python3 curl unzip rsync xz-utils bc gawk flex bison patch file perl
    gettext zlib1g-dev libssl-dev libncurses-dev libc6:i386 zlib1g:i386 libstdc++6:i386 wget time
    ca-certificates python3-distutils python3-setuptools bzip2 libelf-dev libusb-1.0-0-dev
    libxml-parser-perl swig xsltproc)
missing=()
for package in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true) != 'install ok installed' ]]; then
        missing+=("$package")
    fi
done
if (( ${#missing[@]} )); then
    echo "Installing Ubuntu build dependencies. sudo may ask for your Linux password."
    sudo dpkg --add-architecture i386
    sudo apt-get update
    sudo apt-get install -y "${missing[@]}"
fi
echo "Building on the Linux disk. Detailed build logs are in $work/build."
bash "$source_dir/build_image.sh" --workdir "$work/build" --jobs "$jobs" --keep
if [[ $mode == --factory-root ]]; then
    mkdir -p "$repo/factory-output"
    python3 - "$source_dir/tools" "$work/build/out/mr1500x-root-r6cr.bin" "$repo/factory-output/openwrt-root.bin" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
import prepare_bundle
data = Path(sys.argv[2]).read_bytes()
prepare_bundle.validate("openwrt-root.bin", data)
out = Path(sys.argv[3])
stage = out.with_suffix(".part")
stage.write_bytes(data)
stage.replace(out)
print(f"Ready. Download factory-output/{out.name} to the installation PC.")
print(f"SHA-256 for the desktop wizard: {prepare_bundle.digest(data)}")
PY
    exit 0
fi
bash "$source_dir/tools/build_bridge_kernel.sh" "$work/build" "$jobs" > "$work/build/bridge-kernel.log" 2>&1 ||
    { tail -30 "$work/build/bridge-kernel.log"; exit 1; }
python3 "$source_dir/tools/prepare_bundle.py" "$work/build" "$repo/prepared"
