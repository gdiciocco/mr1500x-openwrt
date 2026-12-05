# Install the 5 GHz client bridge

## 1. Prepare while you still have Internet

Use an x86-64 PC, an Ethernet cable and the router's power supply. Read the label on the bottom and check the hardware page in the factory interface. Continue only for **Mercusys MR1500X EU Ver: 2.0**. The reference factory firmware is **1.1.3 Build 20250610**. Leave v2.20 and other models on their current firmware. Save the factory configuration from the Mercusys web interface if available. If you already run a modified image, back up your settings and read the [existing-install notes](AGENT-HANDOFF.md#existing-installations) first.

1. Download **mr1500x-bridge-v0.1.1.zip** and **SHA256SUMS.txt** from the [release](https://github.com/gdiciocco/mr1500x-openwrt/releases/tag/v0.1.1). In Windows, open PowerShell in Downloads and run `Get-FileHash .\mr1500x-bridge-v0.1.1.zip`. Match the full hash to the line for the ZIP. Right-click the ZIP, choose **Extract All** and open the extracted folder.
2. On Windows 10/11, install [Python 3.10 or later](https://www.python.org/downloads/windows/) with **Add python.exe to PATH**. Install **OpenSSH Client** under Windows Optional Features. In an administrator terminal run `wsl --install -d Ubuntu-22.04`. Restart Windows if prompted. Open **Ubuntu 22.04** once and create its Linux username and password. Check it shows version **2** in `wsl -l -v`. The Ubuntu password is used only for installing Linux build tools.
3. Keep at least **30 GB free** on the disk that holds Ubuntu. Double-click **START.cmd** and choose **1 – Prepare files while online**. On native Ubuntu 22.04 use `python3 start.py` from the extracted directory. The first build can take hours. The terminal prints the build directory and reuses downloaded files on subsequent runs. If a download or build stops, keep the directory, fix the reported error and choose **1** again.
4. Wait for **READY**. Choose **2 – Verify all prepared files offline**. Keep the entire folder, including `prepared`, on this PC. It contains both installation images, two official recovery images and the two relay packages. You can now disconnect from the Internet. Leave the firmware files in that folder.

## 2. Install OpenWrt

1. Unplug the router from the rest of the network. Connect the PC directly to a **LAN** port. Turn off the PC's Wi-Fi and detach other Ethernet or VPN routes to the same subnet. Write down the PC's original Ethernet IPv4 and DNS settings so you can restore them.
2. Open **Settings → Network & Internet → Ethernet → IP assignment → Edit**. Choose **Manual**, enable IPv4, enter **192.168.1.2**, prefix **24** (mask **255.255.255.0**), leave gateway and DNS blank, and **Save**. If Windows reports a bind error, reopen the adapter settings and confirm this address appears in `ipconfig`.
3. Power off the router. Hold **Reset**, power it on, keep holding for about ten seconds, then release. Open **http://192.168.1.1/**. You should see the Mercusys recovery page. Leave its upload control alone.
4. Choose **3 – Install OpenWrt root filesystem** in the installer and type the model confirmation. Leave power connected throughout the transfer and the following wait. When the installer says **Recovery is responding again**, power the router off and back on with **Reset released**.
5. Wait two minutes, then open **http://192.168.1.1/cgi-bin/luci/**. Set a root password under **System → Administration**. Choose **10 – Check installed system and storage**. Expect persistent JFFS2 storage. If it reports a RAM overlay, follow **Storage** below before continuing.

### Optional Italian DFS channels

If you are operating in Italy and your 5 GHz access point uses a DFS channel such as **100** or **124**, use **4 – Install optional Italy DFS kernel**. The stock Italian plan exposed only channels 36–48 on the tested unit. For a network using one of those channels, you can keep the stock kernel. Outside Italy, use your real country in setup and retain the vendor's country plan.

Enter recovery again as in steps 2–3. Choose **4**, complete the confirmations and leave power connected for at least three minutes. The kernel transfer normally triggers an automatic reboot. Choose **10** after LuCI returns and look for **Fork kernel marker present**. An acknowledged transfer alone cannot confirm which kernel booted. If the marker is absent, keep the working installation and consult the handoff before another transfer.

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
