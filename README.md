# Mercusys MR1500X v2.0 wireless client bridge

Connect Ethernet devices to an existing 5 GHz WPA2 network. The router joins the access point as a station. Wired clients receive IPv4 addresses from the upstream DHCP server through OpenWrt's `relayd`. A separate wired management address remains available if Wi-Fi goes down.

**[Download the guided installer](https://github.com/gdiciocco/mr1500x-openwrt/releases/tag/v0.1.0)** · **[Installation and recovery guide](docs/INSTALL.md)** · **[Handoff for your agent](docs/AGENT-HANDOFF.md)**

Download **mr1500x-bridge-v0.1.0.zip** from the release assets and extract it. On Windows, double-click **START.cmd**. Choose **1** while your PC still has Internet. The installer fetches the inputs, builds the firmware locally and prepares the stock recovery images. Only connect the router when preparation has finished. The ZIP itself is an installer, not an image to upload to LuCI or the Mercusys web interface.

## Compatibility

| | Scope |
| --- | --- |
| Hardware | Mercusys MR1500X EU, label **Ver: 2.0**, reference stock firmware 1.1.3 Build 20250610. The guided path is for this revision only. |
| Wireless | 5 GHz client, WPA2-Personal. An optional rebuilt kernel adds Italian DFS client channels. Select the country where the router operates. |
| Verified on hardware | One v2.0 unit completed WPA2 on DFS channel 100 at 80 MHz. An Ethernet client received an upstream DHCP offer and reached the Internet with its other wired uplink disconnected. The station reconnected after a service restart. |
| Limits | IPv4 relay. Applications requiring transparent Layer 2 or IPv6 bridging need a different design. Cold-boot reconnection and throughput have not been qualified across devices. |
| Software | OpenWrt 21.02.7 userspace and vendor Linux 4.4.176. Use this legacy platform on a trusted LAN. |

## Where this fork starts

[adaasch/mr1500x-openwrt](https://github.com/adaasch/mr1500x-openwrt/tree/a07e5f0dbaa57ac2f9d166e11d2f9d775ab9db3d) supplied the root filesystem port, bounded storage layout, device services and recovery format. This fork adds the 5 GHz client data path, country-plan patch, network configuration, guided installer and recovery checks. The upstream design notes are preserved in [UPSTREAM.md](UPSTREAM.md).

The release contains English scripts and documentation. Credentials are entered during setup. Vendor radio calibration data is extracted from the official Mercusys firmware on your PC. See [LICENSE](LICENSE) and [COPYING](COPYING).
