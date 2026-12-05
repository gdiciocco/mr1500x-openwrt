#!/usr/bin/env python3
"""Guided MR1500X v2.0 installer. Run on the directly attached PC."""
import getpass
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import prepare_bundle as bundle
import portable_prepare
import tftp_handshake_check
import tftp_push
import tftp_wait_ready

PREPARED = ROOT / "prepared"
RECOVERY = "192.168.1.1"
PC = "192.168.1.2"
FALLBACK = "192.168.77.1"


def verified():
    manifest = json.loads((PREPARED / "images.json").read_text())
    upgrade = {"stock-root.bin", "stock-kernel.bin", "it-kernel.bin"}
    full = set(bundle.IMAGES) | set(bundle.PACKAGES)
    if not isinstance(manifest, dict) or set(manifest) not in (upgrade, full):
        raise ValueError("Incomplete preparation. Run Prepare while online.")
    for name in manifest:
        data = (PREPARED / name).read_bytes()
        if bundle.digest(data) != manifest[name]:
            raise ValueError(f"{name} has changed. Run Prepare again.")
        if name in bundle.IMAGES:
            bundle.validate(name, data)
        elif manifest[name] != bundle.PACKAGES[name][1]:
            raise ValueError("Unexpected offline package")
    if set(manifest) == upgrade and manifest["it-kernel.bin"] != portable_prepare.ITALIAN_KERNEL_SHA256:
        raise ValueError("The upgrade kit does not contain the tested kernel #3. Prepare the files again.")
    return manifest


def prepare(mode=None):
    if mode is None:
        print("1. Existing installation of this fork (keep settings).")
        print("2. First installation from Mercusys factory firmware.")
        mode = input("Choose 1 or 2: ").strip()
    if mode not in ("1", "2"):
        raise ValueError("Preparation cancelled.")
    donor = input("Press Enter to download the official firmware, or enter its ZIP / BIN path: ").strip().strip('"')
    print("Preparing and checking the images on this PC. The router may remain disconnected.", flush=True)
    portable_prepare.prepare_from_file(PREPARED, firmware_path=Path(donor) if donor else None,
                                       factory_data=ROOT / "release-data" if mode == "2" else None)
    verified()
    print("Ready. For an existing bridge use 4, then 11 after normal boot. For a first installation follow steps 3–5 in the guide.")


def confirm(prompt):
    if input(prompt + "\n> ").strip() != "MR1500X v2.0":
        raise ValueError("Cancelled. The confirmation must match the model and revision.")


def flash(name):
    manifest = verified()
    if name not in manifest:
        raise ValueError("This is an upgrade-only kit. Keep your existing root filesystem, or prepare a first-install kit.")
    print("Use only an MR1500X EU v2.0. Export any settings you need first.")
    print("Connect just the PC and a LAN port. Unplug other network paths. Set Ethernet to "
          "192.168.1.2 / 255.255.255.0 without a gateway. Save the settings.")
    print("Power off. Hold Reset while powering on, hold about 10 seconds, then release.")
    if name == "it-kernel.bin" and input("This changes the Italian radio plan. Type IT if operating in Italy: ") != "IT":
        return
    if name == "stock-root.bin":
        print("Restoring the stock filesystem overwrites the OpenWrt settings partition.")
    confirm(f"About to write {name}. Read the label and type MR1500X v2.0 to proceed.")
    ok, _ = tftp_handshake_check.verify_http(RECOVERY, PC)
    if not ok:
        raise ValueError("Mercusys recovery page not recognized. Check Reset, Ethernet and address.")
    rc = tftp_push.main(RECOVERY, str(PREPARED / name), source=PC, expected_sha256=manifest[name])
    if rc:
        raise ValueError("Transfer incomplete. Keep power connected. See Recovery in docs/INSTALL.md.")
    print("Transfer acknowledged. Leave power connected for at least three minutes.", flush=True)
    time.sleep(180)
    if "kernel" in name:
        print("The kernel normally reboots the router automatically. Verify the running kernel before continuing.")
        return True
    elif tftp_wait_ready.wait_for_ready(RECOVERY, 120) is not None:
        print("Recovery is responding again. Power off, then start normally with Reset released.")
        return True
    else:
        print("Readiness unconfirmed. Keep power connected and follow Recovery in docs/INSTALL.md.")


def ssh_options():
    directory = ROOT / ".bridge-ssh"
    directory.mkdir(mode=0o700, exist_ok=True)
    return ["-o", 'UserKnownHostsFile="' + (directory / "known_hosts").as_posix() + '"',
            "-o", "HostKeyAlias=mr1500x-local-unit", "-o", "ConnectTimeout=8"]


def target(default):
    addr = ipaddress.IPv4Address(input(f"Wired router address [{default}]: ").strip() or default)
    return f"root@{addr}"


def profile(ssid, password, country, address, gateway):
    ssid_bytes = ssid.encode("utf-8")
    if not 1 <= len(ssid_bytes) <= 32 or any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise ValueError("Enter a Wi-Fi name of 1 to 32 bytes without control characters.")
    if not re.fullmatch(r"[ -~]{8,63}", password):
        raise ValueError("WPA2 requires 8 to 63 printable ASCII characters.")
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("Enter your two-letter country code.")
    if "/" not in address:
        raise ValueError("Include the prefix length, for example /24.")
    iface = ipaddress.IPv4Interface(address)
    net = iface.network
    gw = ipaddress.IPv4Address(gateway)
    if (net.prefixlen >= 31 or gw not in net or iface.ip == gw or
            {gw, iface.ip} & {net.network_address, net.broadcast_address} or
            net.overlaps(ipaddress.IPv4Network(FALLBACK + "/24", strict=False))):
        raise ValueError("Select distinct usable addresses in the same uplink subnet, outside the fallback LAN.")
    key = hashlib.pbkdf2_hmac("sha1", password.encode("ascii"), ssid_bytes, 4096, 32).hex()
    return "\n".join([ssid, key, country, str(iface.ip), str(net.netmask), str(gw), ""]).encode("utf-8")


def configure():
    if not set(bundle.PACKAGES).issubset(verified()):
        raise ValueError("Use option 11 to keep the current profile. A new profile requires first-install preparation.")
    host = target(RECOVERY)
    print("Use a direct Ethernet cable. Unplug any second wired path to the upstream LAN.")
    if input("Type ISOLATED when only this PC is attached to the router: ") != "ISOLATED":
        return
    if not shutil.which("ssh"):
        raise ValueError("Install the OpenSSH client on the PC.")
    ssh = ["ssh", *ssh_options(), host]
    subprocess.run([*ssh, "test -x /etc/init.d/mr1500x-wwan && test -e /sys/class/net/wlan0-vxd "
                    "&& grep -q 'wireless PVID 0' /etc/init.d/mr1500x-wwan"], check=True)
    data = profile(input("Upstream 5 GHz WPA2 network name: "), getpass.getpass("Wi-Fi passphrase: "),
                   input("Your two-letter operating country: ").strip().upper(),
                   input("Reserved, unused management IPv4 with prefix (example 192.168.10.40/24): ").strip(),
                   input("Upstream IPv4 gateway (example 192.168.10.1): ").strip())
    remote = "/tmp/mr1500x-setup-" + secrets.token_hex(8)
    command = (f"umask 077 && mkdir {remote} && cd {remote} || exit 1; "
               f"trap 'rm -rf {remote}' EXIT; tar -xf - && sh bridge/apply-profile.sh 5g < profile")
    subprocess.run([*ssh, command], input=setup_archive(data), check=True)
    if input("Type REBOOT to start the saved profile now: ") != "REBOOT":
        print("Profile staged. Reboot when ready.")
        return False
    subprocess.run([*ssh, "sync && reboot"], check=False)
    print("After reboot set Ethernet to automatic IP/DNS. For wired fallback use 192.168.77.2/24.")
    return True


def setup_archive(profile_data):
    files = {"profile": profile_data}
    for name in ("apply-profile.sh", "restore-profile.sh", "check-persistence.sh"):
        files["bridge/" + name] = (ROOT / "bridge" / name).read_bytes()
    for name, (_, expected) in bundle.PACKAGES.items():
        package = (PREPARED / name).read_bytes()
        if bundle.digest(package) != expected:
            raise ValueError(f"Package changed before transmission: {name}")
        files["packages/" + name] = package
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for folder in ("bridge", "packages"):
            directory = tarfile.TarInfo(folder)
            directory.type = tarfile.DIRTYPE
            directory.mode = 0o700
            tar.addfile(directory)
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.mode = 0o600
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return buf.getvalue()


def status():
    host = target(FALLBACK)
    cmd = ("cat /proc/version; echo Backlog:; cat /proc/sys/net/core/netdev_max_backlog; "
           "wpa_cli -i wlan0-vxd status | grep -E '^(wpa_state|freq)='; "
           "ifstatus wwan | jsonfilter -e '@.up' -e '@.l3_device'; "
           "pidof relayd; gw=$(uci -q get network.wwan.gateway); "
           "test -n \"$gw\" && ping -c 3 -I wlan0-vxd \"$gw\"")
    subprocess.run(["ssh", *ssh_options(), host, cmd], check=True)


def system_check():
    host = target(RECOVERY)
    ssh = ["ssh", *ssh_options(), host]
    subprocess.run([*ssh, "cat /proc/version; if grep -q 'mr1500x@packet-recv-type.*#3 ' /proc/version; "
                    "then echo 'Performance kernel #3 is running'; else echo 'Different kernel is running'; fi; "
                    "test -x /etc/init.d/mr1500x-wwan"], check=True)
    check = (ROOT / "bridge/check-persistence.sh").read_bytes()
    subprocess.run([*ssh, "sh -s"], input=check, check=True)
    print("Persistent JFFS2 storage ready.")


def tune_existing(default=FALLBACK):
    host = target(default)
    script = (ROOT / "bridge/install-performance-settings.sh").read_bytes()
    subprocess.run(["ssh", *ssh_options(), host, "sh -s"], input=script, check=True)


def guided_upgrade():
    print("For an existing, working installation of this fork in Italy. Export your settings from LuCI first.")
    print("If the status already reports kernel #3, use option 11 directly.")
    prepare("1")
    if input("Ready to put the router in wired recovery now? [y/N] ").strip().lower() != "y":
        return
    if not flash("it-kernel.bin"):
        return
    print("Wait for normal boot, then restore the PC's previous Ethernet management address.")
    if input("Can you reach this router's LuCI again? [y/N] ").strip().lower() == "y":
        tune_existing()


def guided_factory():
    print("For a factory MR1500X EU v2.0. Export any settings you need from the factory interface.")
    prepare("2")
    if input("Ready to put the router in wired recovery now? [y/N] ").strip().lower() != "y":
        return
    if not flash("openwrt-root.bin"):
        return
    print("After normal boot, open LuCI at 192.168.1.1 and set the root password under System > Administration.")
    if input("Is LuCI ready with the new password? [y/N] ").strip().lower() != "y":
        return
    system_check()
    performance = input("Operating in Italy and ready to enter recovery again for kernel #3? [y/N] ").strip().lower() == "y"
    if performance:
        if not flash("it-kernel.bin"):
            return
        if input("Has the router rebooted normally and is LuCI reachable? [y/N] ").strip().lower() != "y":
            return
    if input("Configure the 5 GHz bridge now? [y/N] ").strip().lower() == "y":
        rebooting = configure()
        if performance and rebooting:
            print("Wait for the bridge to return. Use its configured management IP, or the wired fallback.")
            if input("Is the bridge reachable and ready for performance tuning? [y/N] ").strip().lower() == "y":
                tune_existing()


def repair_storage():
    print("Use this only after a factory installation reports a RAM overlay and settings disappear.")
    print("Wait two minutes after normal boot. This checks the running kernel, ROM tools, partition "
          "boundaries, mount state and the exact JFFS2 failure before permitting a repair.")
    host = target(RECOVERY)
    opts = ssh_options()
    ssh = ["ssh", *opts, host]
    nonce = secrets.token_hex(8)
    remote = "/tmp/mercusys-overlay-repair-" + nonce
    subprocess.run([*ssh, f"umask 077 && mkdir {remote}"], check=True)
    script = remote + "/repair.sh"
    subprocess.run([*ssh, "umask 077 && cat > " + script],
                   input=(ROOT / "bridge/repair-overlay.sh").read_bytes(), check=True)
    subprocess.run([*ssh, "sh " + script + " check"], check=True)
    backup = subprocess.check_output([*ssh, "sh " + script + " backup"], text=True)
    local = ROOT / "private-backups" / nonce
    local.mkdir(mode=0o700, parents=True)
    hashes = {}
    for name, size in (("rootfs_data-before.bin", 5898240), ("factory-tail-before.bin", 327680),
                       ("ART-before.bin", 65536)):
        match = re.search(r"^BACKUP_SHA256 ([a-f0-9]{64}) " + str(size) + " " + re.escape(name) + "$",
                          backup, re.MULTILINE)
        if not match:
            raise ValueError("Missing router backup digest")
        with (local / name).open("xb") as file:
            subprocess.run([*ssh, "cat " + remote + "/" + name], stdout=file, check=True)
        data = (local / name).read_bytes()
        if len(data) != size or bundle.digest(data) != match[1]:
            raise ValueError("Backup size or checksum mismatch")
        hashes[name] = match[1]
    print("Verified private backups:", local)
    if input("Type ERASE SETTINGS to erase only the checked settings partition: ") != "ERASE SETTINGS":
        return
    subprocess.run([*ssh, "sh " + script + " erase " + hashes["rootfs_data-before.bin"]], check=True)
    print("Reboot normally, wait two minutes, then set the root password in LuCI again.")


def main():
    print("Mercusys MR1500X EU v2.0 | 5 GHz IPv4 client bridge\nRead docs/INSTALL.md before writing firmware.")
    actions = [("Prepare files while online", prepare),
               ("Verify all prepared files offline", verified),
               ("Install OpenWrt root filesystem", lambda: flash("openwrt-root.bin")),
               ("Install performance kernel #3 (Italy)", lambda: flash("it-kernel.bin")),
               ("Configure the wireless bridge", configure),
               ("Check the running bridge", status),
               ("Restore official kernel", lambda: flash("stock-kernel.bin")),
               ("Restore official filesystem (erases OpenWrt settings)", lambda: flash("stock-root.bin")),
               ("Repair the specific first-boot storage failure", repair_storage),
               ("Check installed system and storage", system_check),
               ("Apply performance settings to the installed #3 kernel (keep network profile)", tune_existing)]
    while True:
        print("\nU. Guided update of a working bridge (preserves Wi-Fi and Ethernet settings)")
        print("F. Guided first installation from factory firmware")
        for n, (label, _) in enumerate(actions, 1):
            print(f"{n}. {label}")
        choice = input("Choose U, F, a number, or Q to quit: ").strip().upper()
        if choice == "Q":
            return
        if choice not in ("U", "F") and choice not in {str(n) for n in range(1, len(actions) + 1)}:
            continue
        try:
            if choice == "U":
                guided_upgrade()
            elif choice == "F":
                guided_factory()
            else:
                actions[int(choice) - 1][1]()
            print("Step finished.")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Stopped: {error}\nSee docs/INSTALL.md before retrying.")


if __name__ == "__main__":
    main()
