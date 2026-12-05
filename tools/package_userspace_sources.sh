#!/usr/bin/env bash
# Collect the corresponding userspace sources from the pinned maintainer build.
# This optional release download is separate from the desktop installer.
set -euo pipefail
work=$(realpath "${1:?Usage: package_userspace_sources.sh BUILD_DIR OUTPUT.tar.gz}")
output=$(realpath -m "${2:?Missing output path}")
ow=$work/openwrt
g=$work/gpl/MR60Xv2_GPLcode
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage"/{upstream,distfiles,vendor-module-source}
snapshot() {
    local name=$1 source=$2 commit=$3
    [[ $(git -C "$source" rev-parse HEAD) == "$commit" ]]
    git -C "$source" archive --prefix="$name/" --format=tar.gz "$commit" > "$stage/upstream/$name.tar.gz"
}
snapshot openwrt "$ow" 57a6d97ddf8f6541a52e0f8fad8c6f47685a1bc3
snapshot luci "$ow/feeds/luci" e4c46338b196e486a88b1a75b78e283708c82bc4
snapshot packages "$ow/feeds/packages" 48242ee7a190db7740f7b9b3ef1debfa4d5857f6
# Select target package sources explicitly. The SDK download cache also
# contains firmware for unrelated radios which this root filesystem omits.
sources=(busybox ca-certificates cgi-io dnsmasq dropbear elfutils ethtool firewall
    fstools fwtool gcc hostapd iproute2 iptables iw json-c jsonfilter libelf libiwinfo
    libmnl libnl-tiny libubox lua lucihttp mtd-utils musl netifd odhcp6c odhcpd
    openwrt-keyring opkg ppp procd rpcd ubox ubus uci uclient uhttpd urngd usign
    ustream-ssl wireless-regdb wolfssl zlib)
for name in "${sources[@]}"; do
    matches=("$ow/dl/$name"[-_][0-9]*)
    [[ ${#matches[@]} == 1 && -f ${matches[0]} ]]
    cp "${matches[0]}" "$stage/distfiles/"
done
cp "$ow/dl/wireless_tools.29.tar.gz" "$stage/distfiles/"
linux=$g/sdk/openwrt-21.02/target/linux/linux-4.4
cp -R "$linux/fs/overlayfs" "$stage/vendor-module-source/"
cp -R "$g/openwrt/package/gpio-button-hotplug/src" "$stage/vendor-module-source/gpio-button-hotplug"
cp "$linux/COPYING" "$g/build/kernel.config" "$stage/vendor-module-source/"
cd "$stage"
find upstream distfiles vendor-module-source -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
tar --sort=name --mtime=@1700000000 --owner=0 --group=0 --numeric-owner -cf - . | gzip -1n > "$output.part"
mv "$output.part" "$output"
