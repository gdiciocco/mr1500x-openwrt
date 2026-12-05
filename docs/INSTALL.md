# Install or update the MR1500X bridge

## 1. Prepare while you still have Internet

Allow **150 MB of free disk space** for the extracted kit, portable runtime, temporary encoder files and prepared images. Check the label for **MR1500X EU, Ver: 2.0**. The tested starting point is factory **1.1.3 Build 20250610**. Keep the 2.20 revision and other models on their current firmware. Save your current settings and note your PC's Ethernet configuration.

1. Download **mr1500x-bridge-v0.2.0.zip** and **SHA256SUMS.txt** from the [release](https://github.com/gdiciocco/mr1500x-openwrt/releases/tag/v0.2.0). In Windows, compare `Get-FileHash .\mr1500x-bridge-v0.2.0.zip` with the published SHA-256. Right-click the ZIP, select **Extract All**, then double-click **START.cmd**. Use the named release ZIP, which includes the assembly data.
2. On Windows x64, START uses Python 3.10+ if installed, or fetches a checksum-verified portable runtime on first use. Windows **OpenSSH Client** is needed to configure and verify the router. A compiler, Linux installation and WSL are unnecessary.
3. Press **U** for a working bridge or **F** for a first installation. For preparation only, choose **1** and select your starting point. Press **Enter** to download the official donor, or enter the path to the exact official ZIP or BIN. The wizard creates the install and stock recovery files in `prepared`. Choose **2** to verify them offline. Keep the whole extracted folder.

### Update an existing bridge

Use this route if the fork's Wi-Fi-to-Ethernet bridge already works. Record the current wired management address and export your configuration from LuCI. If the **#3** performance kernel is already running, skip the flash and go directly to **11**.

1. Select **Existing installation** during preparation. The kit contains a candidate kernel and both factory recovery files. The root filesystem and network profile stay in place.
2. Follow the Ethernet and Reset instructions in steps 1–3 below. In Italy choose **4 – Install performance kernel #3**. Leave the router powered through flash and automatic reboot. The last TFTP ACK acknowledges delivery to RAM; it can precede the flash write by minutes.
3. Return your Ethernet adapter to its previous management subnet. Choose **11** and enter the bridge's **current** wired management address. The wizard checks the running kernel and persistent overlay, selects dynamic RX moderation and reads back the backlog of 2048. If it reports the previous kernel, keep the router powered and diagnose before another write.
4. Choose **6** and check connectivity from a wired device. The relay profile installed by this fork enables DHCP and broadcast forwarding. If you previously customized either, upgrade preserves your choice.

## 2. Install OpenWrt

1. Unplug the router from the rest of the network. Connect the PC directly to a **LAN** port. Turn off the PC's Wi-Fi and detach other Ethernet or VPN routes to the same subnet. Write down the PC's original Ethernet IPv4 and DNS settings so you can restore them.
2. Open **Settings → Network & Internet → Ethernet → IP assignment → Edit**. Choose **Manual**, enable IPv4, enter **192.168.1.2**, prefix **24** (mask **255.255.255.0**), leave gateway and DNS blank, and **Save**. If Windows reports a bind error, reopen the adapter settings and confirm this address appears in `ipconfig`.
3. Power off the router. Hold **Reset**, power it on, keep holding for about ten seconds, then release. Open **http://192.168.1.1/**. You should see the Mercusys recovery page. Leave its upload control alone.
4. Choose **3 – Install OpenWrt root filesystem** in the installer and type the model confirmation. Leave power connected throughout the transfer and the following wait. When the installer says **Recovery is responding again**, power the router off and back on with **Reset released**.
5. Wait two minutes, then open **http://192.168.1.1/cgi-bin/luci/**. Set a root password under **System → Administration**. Choose **10 – Check installed system and storage**. Expect persistent JFFS2 storage. If it reports a RAM overlay, follow **Storage** below before continuing.

### Optional Italian performance kernel

If operating in Italy, repeat the recovery connection and choose **4** to transfer kernel #3. Leave the router powered for at least three minutes and wait for its automatic reboot. On normal boot choose **10** to check for **Performance kernel #3 is running**. Continue to network setup and then use **11** at the configured management address to apply the tested runtime settings. Outside Italy retain the stock kernel and enter your actual operating country during bridge setup.

## 3. Connect the wireless bridge

1. Reserve an unused IPv4 address in your upstream router, outside its dynamic DHCP pool. Find its prefix and gateway. For example, on a network with gateway `192.168.10.1`, a reserved address could be `192.168.10.40/24`. Use your own values. The separate wired management network `192.168.77.0/24` must be free.
2. Keep the PC directly attached. A second cable from this bridge to the upstream LAN can create a network loop. Choose **5 – Configure the wireless bridge**. Confirm the SSH fingerprint for the directly connected unit and enter its root password when prompted. Enter your **5 GHz WPA2-Personal SSID**, Wi-Fi passphrase, actual two-letter country code, reserved address/prefix and gateway. The wizard derives a WPA2 key locally and passes it over SSH. It saves a configuration backup on the router.
3. Type **REBOOT** when ready. Return the PC's Ethernet settings to **automatic IP and DNS** if that was its previous configuration. Leave other connections off during this test. The PC should obtain an address, gateway and DNS from the upstream network. Open the upstream gateway and try an Internet site from the wired PC.
4. For diagnostics, set Ethernet temporarily to **192.168.77.2/24**, no gateway, and choose **6 – Check the running bridge**. Expect `wpa_state=COMPLETED`, a 5 GHz frequency, WWAN `true` on `wlan0-vxd`, a relay process ID and gateway ping replies. Restore the PC's original settings afterward. The bridge's normal management address is the upstream address you reserved. Its wired fallback is **192.168.77.1**.

## Storage, recovery and common stops

| What you see | Next action |
| --- | --- |
| **No ACK(0)** but the recovery page opens | Confirm the PC address and cable. Allow the selected Python executable through the Windows firewall for the isolated adapter. Check local or VPN routing. Re-enter recovery before a new attempt. |
| Transfer stalls after data blocks | Keep power on for at least three minutes. Check whether normal LuCI or the recovery page returns. Avoid an immediate second write. |
| Password disappears after reboot, or zero space on overlay | Boot normally, wait two minutes, set a temporary root password and choose **9**. The tool handles one specific factory-to-OpenWrt JFFS2 failure. It checks the ROM tools and partition layout and downloads three private, checksum-verified backups. Only the explicit **ERASE SETTINGS** confirmation permits erasing the bounded settings area. If any check fails, stop and retain the error. After a successful repair reboot, set the root password again and repeat **10**. Keep `private-backups` offline. |
| SSH warns that the host key has changed | Check which unit and port you are connected to. Confirm a known reinstallation or loss of persistent storage before replacing the local trust entry in `.bridge-ssh/known_hosts`. |
| WPA stays in SCANNING or the handshake repeats | Check the SSID, WPA2-Personal mode, country and channel. Use the wired fallback and the read-only commands in the agent handoff. The AP mode switches in LuCI can remain disabled during client operation. |
| Wi-Fi connects but the PC receives no IP | Disconnect other upstream cables, return Ethernet to DHCP and renew the lease. Verify WWAN, relayd and the upstream DHCP server. |
| Wrong profile or lost upstream link | Connect directly via the wired fallback. Run the exact restore command printed when the profile was staged, then reboot. This restores the saved settings and service enablement. |

### Return to factory firmware

Keep the PC at **192.168.1.2/24** and the router isolated. If you installed the optional kernel, enter recovery and choose **7 – Restore official kernel** first. Wait for the automatic reboot and the full wait period. Enter recovery again and choose **8 – Restore official filesystem**. This overwrites OpenWrt settings. Wait for the recovery-ready message and reboot normally. Open the factory interface and restore your original PC network settings. Both images come from the pinned official firmware during preparation. A failed transfer or a production router with a different layout warrants individual diagnosis.
