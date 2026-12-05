# Handoff for a maintenance agent

Start with the model, region, installed software, the operator's physical topology and the desired station country. Treat the working Ethernet management connection as your recovery path. Keep passwords, PSKs, SSIDs, BSSIDs, unit MACs, flash contents, SSH keys and support logs local. Use synthetic fixtures in issues and tests.

## What changed

Upstream baseline is `a07e5f0dbaa57ac2f9d166e11d2f9d775ab9db3d`. The public entry points are `start.py` for install/setup, `prepare.sh` for building and `tests/test_offline.py` for the network-service fixtures. `build_image.sh` builds the root filesystem. `tools/build_bridge_kernel.sh` copies the pinned GPL BSP to a separate directory and emits `out/it-kernel.bin` in vendor CR6C format. Kernel #3 includes the Italy channel plan, OpenWrt AF_PACKET receive-type filtering, and the RTL8832BR PCIe RX mitigation build option. The mitigation mode and receive backlog are configured at runtime by `bridge/install-performance-settings.sh`, separately from the kernel build. Static checks do not prove a successful boot on every device.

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

In SCANNING, compare the actual AP primary channel with the operating country's available channels. In ASSOCIATED or 4WAY_HANDSHAKE, verify the VID 0 lookup, parent interface, derived MAC setup and WPA2 parameters. After COMPLETED, check netifd attachment, upstream gateway reachability, relay state, then a DHCP lease and Internet from a wired client with every other upstream path disconnected. The hardware evidence covers channel 100 at 80 MHz and a service restart. Roaming between DFS channels, cold-boot reliability across units, other regions and WPA3 remain open test cases. The single-unit throughput and latency results are recorded below.

For a router already running kernel #3, copy `bridge/install-performance-settings.sh` to it and run `sh install-performance-settings.sh` as root. The script takes no arguments. It installs or refreshes its two owned files, applies and reads back dynamic RX mitigation and `net.core.netdev_max_backlog=2048`, and leaves `/etc/config` and the network service untouched. At 2048, the measured unit had no local softnet drops in six disjoint >100 Mbit/s windows totaling 127.47 seconds; the 1000 comparison included drop events. This is a measured starting point, not a throughput guarantee.

## Performance evidence

With broadcast forwarding enabled on the original vendor kernel, a capture showed duplicate IPv4 packets directed to the wired client and to the radio MAC. Kernel #2 added OpenWrt's AF_PACKET option 24 (`PACKET_RECV_TYPE`). With relayd's receive mask 0x06, the repeat capture saw 85,632 IPv4 frames for the wired client and zero copies for the radio MAC. Upstream DHCP and an outgoing UDP broadcast also passed. Kernel #3 retains that change. Hardware NAT did not accelerate this IPv4 relay path.

The RTL8832BR driver accounts for `wlan0-vxd` traffic. Its fixed mitigation mode bypasses the adaptive watchdog. Kernel #3 compiles the PCIe mitigation support; menu **11** enables dynamic mode on WWAN startup and persists `net.core.netdev_max_backlog=2048`. At backlog 1000 a load test counted 323 local RX queue drops. At 2048 six intervals above 100 Mbit/s had zero softnet drops over 127.47 seconds. Two simultaneous 384 MiB HTTPS transfers delivered about 97.5 Mbit/s combined. Some ping timeouts and TCP reordering indications remained.

A separate end-to-end UDP test sent 30 datagrams/second in each direction during ordinary use and with 12/2 Mbit/s of extra TCP traffic. Under the latter load, dynamic moderation and the stock `dev_weight=64` gave 38.53 ms RTT p95 and 50.41 ms p99, with one loss per 2,160 datagrams each way. A fixed 8-packet/128 µs setting gave 101.70 ms p99 with eight upstream and twelve downstream losses. All 24 short runs recorded zero additional softnet drops. The installer leaves dev_weight at its existing value. A single-unit test cannot isolate loss on the Internet path or qualify cold starts, roaming or latency for every game.

## Existing installations

Export the configuration and retain a tested recovery path first. A reflash can preserve overlay files that shadow the new ROM. Compare `/rom/etc/init.d/mr1500x-wwan` and `/etc/init.d/mr1500x-wwan`, and the corresponding `/lib/functions/mr1500x-*.sh` files. Resolve differences as an explicit migration. The guided profile assumes this fork's services and the reference LAN/WAN layout. An upstream-only image needs the new root filesystem and wpa_cli. A working low-band 5 GHz client does not require the optional Italian kernel.

## Build, inspect and reproduce

- Ubuntu 22.04 x86-64, a normal user, i386 runtime for the MSDK, and native Linux storage. `bash prepare.sh` builds locally and exports firmware only after validating the official donor, both recovery images, headers, payload checksums, rootfs seal, bounds and package hashes. `prepared/images.json` records this particular build. Keep donor data and generated images out of Git and public release assets.
- `python3 tests/test_offline.py` runs synthetic shell/UCI/network fixtures. `python3 -m unittest discover -s tests -p 'test_installer.py'` checks the desktop wizard. `bash build_image.sh --selftest` tests sealing and wrapping.
- The kernel container is `cr6c`, flash `0x40000..0x400000` including header. The rootfs container is `r6cr`, payload at `0x400000` with a 6 MiB custom-image budget. The bounded settings partition is `0xa00000..0xfa0000` in physical flash. Its sysfs offset is relative to its parent. Preserve the factory tail. Recovery TFTP ACKs confirm transport only. Require a normal boot and the kernel build marker after a kernel write.
- The factory reference input pins are in `build_image.sh`; recovery pins and OpenWrt package links are in `tools/prepare_bundle.py`. Preserve the source and build instructions when redistributing project code. The upstream [license notes](../LICENSE) exclude vendor RF data.
