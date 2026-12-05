# Mercusys MR1500X EU v2.0 wireless client bridge

Connect wired devices to a 5 GHz WPA2 network. The router joins the access point as a station and relays IPv4 and upstream DHCP to its Ethernet ports.

**[Download the Windows kit](https://github.com/gdiciocco/mr1500x-openwrt/releases/download/v0.2.0/mr1500x-bridge-v0.2.0.zip)** · [Installation and recovery](docs/INSTALL.md) · [Technical handoff](docs/AGENT-HANDOFF.md) · [Guida rapida in italiano](docs/AVVIO-RAPIDO.md)

Extract the release ZIP, double-click **START.cmd**, then choose **U** for a working bridge or **F** for a first installation while your PC has Internet. The wizard downloads the pinned official Mercusys firmware or accepts your copy. On Windows x64 it can download its own portable Python. All preparation runs on the PC, before you disconnect from the Internet. Allow 150 MB of free space. Connect the router only after the offline check passes.

| Your starting point | What to do |
| --- | --- |
| Already running this fork's working bridge | Choose **U**. The wizard prepares the kernel, guides you into recovery, then applies the performance settings over SSH after normal boot. Your SSID, addresses and root filesystem are preserved. |
| Mercusys factory firmware | Choose **F**. The release installer assembles the OpenWrt filesystem using radio data from the official firmware. Follow the [factory steps](docs/INSTALL.md#2-install-openwrt) for the filesystem, optional Italian kernel and network setup. |

The operating country for kernel #3 is **Italy**. It enables the Italian DFS channel plan, adds OpenWrt's packet-socket filtering for relayd and enables the Realtek PCIe RX interrupt watchdog. The measured profile uses dynamic interrupt moderation and a receive backlog of 2048. On one unit, six test windows above 100 Mbit/s totalled 127.47 seconds with zero local softnet drops. The [test notes](docs/AGENT-HANDOFF.md#performance-evidence) give the end-to-end results and limits.

## Compatibility

| | Scope |
| --- | --- |
| Hardware | Mercusys MR1500X EU, label **Ver: 2.0**, reference stock firmware 1.1.3 Build 20250610. The guided path is for this revision only. |
| Wireless | 5 GHz client, WPA2-Personal. Kernel #3 supports Italian DFS client channels. Select the country where the router operates. |
| Verified on hardware | One v2.0 unit completed WPA2 on DFS channel 100 at 80 MHz. An Ethernet client received an upstream DHCP offer and reached the Internet with its other wired uplink disconnected. The station reconnected after a service restart. |
| Limits | IPv4 relay. Applications requiring transparent Layer 2 or IPv6 bridging need a different design. Cold-boot reconnection and throughput have not been qualified across devices. |
| Software | OpenWrt 21.02.7 userspace and vendor Linux 4.4.176. Use this legacy platform on a trusted LAN. |

## Where this fork starts

[adaasch/mr1500x-openwrt](https://github.com/adaasch/mr1500x-openwrt/tree/a07e5f0dbaa57ac2f9d166e11d2f9d775ab9db3d) supplied the root filesystem port, bounded storage layout, device services and recovery format. This fork adds the 5 GHz client data path, country-plan patch, network configuration, guided installer and recovery checks. The upstream design notes are preserved in [UPSTREAM.md](UPSTREAM.md).

Credentials are entered during local setup. The installer reads the vendor radio files from the pinned official firmware on your PC. The optional userspace source archive is for maintainers. See the [release build notes](docs/RELEASE-BUILD.md), [LICENSE](LICENSE) and [COPYING](COPYING).
