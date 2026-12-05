# Handoff for a maintenance agent

Start with the model, region, installed software, the operator's physical topology and the desired station country. Treat the working Ethernet management connection as your recovery path. Keep passwords, PSKs, SSIDs, BSSIDs, unit MACs, flash contents, SSH keys and support logs local. Use synthetic fixtures in issues and tests.

## What changed

Upstream baseline is `a07e5f0dbaa57ac2f9d166e11d2f9d775ab9db3d`. The public entry points are `start.py` for install/setup, `prepare.sh` for building and `tests/test_offline.py` for the network-service fixtures. `build_image.sh` still builds just the root filesystem. `tools/build_bridge_kernel.sh` copies the pinned GPL BSP to a separate directory and applies `patches/kernel-it-dfs-source.patch`. The patch selects vendor channel plan 0x3A for Italy, uses the kernel string header for the Ethernet driver and changes the vendor loader's LZMA settings to fit the kernel partition. The other country entries retain their upstream values. The release kernel has the build identity `mr1500x@bridge-kit`.

The 5 GHz station is the pre-existing **wlan0-vxd**. The AP uses the primary **wlan0**. The start service sets the configured country, derives per-unit MACs while the devices are down, ensures an 802.1Q VID 0 lookup device **wlan0-vxd.0** exists and opens the primary before starting the supplicant. The Realtek untagged data path needs that lookup. A successful association by itself can still leave EAPOL traffic stuck. The supplicant and the WWAN IP belong on **wlan0-vxd**. The lookup device can remain down, unnumbered and outside br-lan. Creating a station with the generic mac80211 interface-add command can hang the driver.

After WPA completes, the watcher attaches the existing station to netifd via `network.interface.wwan add_device` and brings up only WWAN. `relayd` links LAN and WWAN for IPv4, including DHCP broadcasts. The profile joins both Ethernet VLAN devices to br-lan, disables the local DHCP/RA services and hardware NAT and preserves a separate wired fallback. Review `bridge/apply-profile.sh` and its rollback before modifying this topology.

## Read-only triage on the router

```sh
cat /proc/version
df -k /overlay
cat /proc/mounts | grep ' /overlay '
cat /proc/net/rtk_wifi6/wlan0/country_code
cat /proc/net/rtk_wifi6/wlan0-vxd/chan_plan
cat /proc/net/vlan/wlan0-vxd.0
wpa_cli -i wlan0-vxd status | grep -E '^(wpa_state|freq)='
ifstatus wwan | jsonfilter -e '@.up' -e '@.l3_device'
pidof relayd
```

In SCANNING, compare the actual AP primary channel with the operating country's available channels. In ASSOCIATED or 4WAY_HANDSHAKE, verify the VID 0 lookup, parent interface, derived MAC setup and WPA2 parameters. After COMPLETED, check netifd attachment, upstream gateway reachability, relay state, then a DHCP lease and Internet from a wired client with every other upstream path disconnected. The hardware evidence covers channel 100 at 80 MHz and a service restart. Roaming between DFS channels, cold-boot reliability across units, other regions, WPA3 and throughput remain open test cases.

## Existing installations

Export the configuration and retain a tested recovery path first. A reflash can preserve overlay files that shadow the new ROM. Compare `/rom/etc/init.d/mr1500x-wwan` and `/etc/init.d/mr1500x-wwan`, and the corresponding `/lib/functions/mr1500x-*.sh` files. Resolve differences as an explicit migration. The guided profile assumes this fork's services and the reference LAN/WAN layout. An upstream-only image needs the new root filesystem and wpa_cli. A working low-band 5 GHz client does not require the optional Italian kernel.

## Build, inspect and reproduce

- Ubuntu 22.04 x86-64, a normal user, i386 runtime for the MSDK, and native Linux storage. `bash prepare.sh` builds locally and exports firmware only after validating the official donor, both recovery images, headers, payload checksums, rootfs seal, bounds and package hashes. `prepared/images.json` records this particular build. Keep donor data and generated images out of Git and public release assets.
- `python3 tests/test_offline.py` runs synthetic shell/UCI/network fixtures. `python3 -m unittest discover -s tests -p 'test_installer.py'` checks the desktop wizard. `bash build_image.sh --selftest` tests sealing and wrapping.
- The kernel container is `cr6c`, flash `0x40000..0x400000` including header. The rootfs container is `r6cr`, payload at `0x400000` with a 6 MiB custom-image budget. The bounded settings partition is `0xa00000..0xfa0000` in physical flash. Its sysfs offset is relative to its parent. Preserve the factory tail. Recovery TFTP ACKs confirm transport only. Require a normal boot and the kernel build marker after a kernel write.
- The factory reference input pins are in `build_image.sh`; recovery pins and OpenWrt package links are in `tools/prepare_bundle.py`. Preserve the source and build instructions when redistributing project code. The upstream [license notes](../LICENSE) exclude vendor RF data.
