#!/bin/sh
# Apply only after installing this kit's custom image and setting a root password.
# No network restart: review the result, then reboot explicitly from the wired PC.
set -e
umask 077

BASE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BAND=${1:-5g}
case "$BAND" in
	5g) STA=wlan0-vxd; RADIO=radio1 ;;
	2g) STA=wlan1-vxd; RADIO=radio0 ;;
	*) echo "Usage: sh apply-profile.sh [5g|2g]" >&2; exit 2 ;;
esac

[ "$(id -u)" = 0 ] || { echo "Root required" >&2; exit 1; }
[ "$(uname -r)" = 4.4.176 ] || { echo "Unexpected kernel" >&2; exit 1; }
[ -f "$BASE/check-persistence.sh" ] || { echo 'Persistence preflight missing; copy the updated config directory.' >&2; exit 1; }
. "$BASE/check-persistence.sh"
root_hash=$(awk -F: '$1 == "root" { print $2; exit }' /etc/shadow)
case "$root_hash" in
	''|'!'*|'*'*) echo "Set an unlocked root password in LuCI before applying the private profile." >&2; exit 1 ;;
esac
unset root_hash
STAGING_MARKER=/var/run/mr1500x-profile-staged
[ ! -e "$STAGING_MARKER" ] || {
	echo "A profile or restore is already staged; reboot before another apply." >&2
	exit 1
}
for path in /etc/init.d/mr1500x-wwan /lib/functions/mr1500x-wwan.sh /lib/functions/mr1500x-netup.sh /usr/sbin/wpa_cli; do
	[ -f "$path" ] || { echo "Custom image prerequisite missing: $path" >&2; exit 1; }
done
[ -d "/sys/class/net/$STA" ] || {
	echo "$STA is not exposed by the vendor driver; no configuration changed." >&2
	exit 1
}
[ -d /sys/class/net/eth1.1 ] || { echo "Ethernet VLAN eth1.1 missing" >&2; exit 1; }
# The desktop wizard sends six lines over authenticated SSH stdin.
IFS= read -r SSID && IFS= read -r PSK && IFS= read -r COUNTRY &&
IFS= read -r ADDRESS && IFS= read -r MASK && IFS= read -r GATEWAY || exit 2
[ -n "$SSID" ] && [ "${#SSID}" -le 32 ] || exit 2
[ "${#PSK}" = 64 ] && printf '%s' "$PSK" | grep -Eq '^[0-9a-f]{64}$' || exit 2
case "$COUNTRY" in [A-Z][A-Z]) ;; *) exit 2 ;; esac
. /lib/functions/mr1500x-netup.sh
for ip in "$ADDRESS" "$MASK" "$GATEWAY"; do mr1500x_valid_ipv4 "$ip" || exit 2; done

. /lib/functions.sh
BRIDGE_SECTION=
find_bridge() {
	local name
	config_get name "$1" name
	[ "$name" != br-lan ] || BRIDGE_SECTION=$1
	return 0
}
config_load network
config_foreach find_bridge device
[ -n "$BRIDGE_SECTION" ] || { echo "br-lan device configuration missing" >&2; exit 1; }

# Refuse to discard edits staged by another session during rollback.
for config in network dhcp firewall mr1500x-wifi wireless mr1500x-hw; do
	changes=$(uci changes "$config") || exit 1
	[ -z "$changes" ] || {
		echo "Pending UCI changes in $config; commit or revert them first." >&2
		exit 1
	}
done

BACKUP=/root/mercusys-before-profile-$(date +%Y%m%d-%H%M%S)
[ ! -e "$BACKUP" ] || { echo "Backup path already exists" >&2; exit 1; }
mkdir -p "$BACKUP"
cp -a /etc/config "$BACKUP/config"
for service in dnsmasq odhcpd relayd mr1500x-wwan; do
	if [ -x "/etc/init.d/$service" ]; then
		if "/etc/init.d/$service" enabled; then state=enabled; else state=disabled; fi
	else
		state=absent
	fi
	printf '%s %s\n' "$service" "$state" >> "$BACKUP/services"
done
cp "$BASE/restore-profile.sh" "$BACKUP/restore-profile.sh"
# Once the backup is complete, any failure restores files and boot enablement.
# Installed IPKs remain available; rollback never restarts a running service.
rollback() {
	local result=$?
	trap - EXIT HUP INT TERM
	if [ "$result" != 0 ]; then
		echo "Apply failed; restoring backup $BACKUP" >&2
		sh "$BACKUP/restore-profile.sh" || echo "Automatic restore failed; retain $BACKUP for recovery." >&2
	fi
	exit "$result"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
printf '%s\n' "$BACKUP" > "$STAGING_MARKER"

# All dependencies are already part of the image except these two local IPKs.
# No opkg update and no Internet access are required.
IPKG_NO_SCRIPT=1 opkg install "$BASE/../packages/relayd_2020-04-25-f4d759be-1_mipsel_24kc.ipk" \
	"$BASE/../packages/luci-proto-relay_git-19.307.61018-284918b_all.ipk"

# The derived WPA2 key stays on this unit.
for section in mr1500x-wifi.wwan wireless.wwan; do
    uci set "$section.ssid=$SSID"
    uci set "$section.key=$PSK"
    uci set "$section.encryption=psk2"
done
unset PSK
uci set mr1500x-wifi.wwan.device="$STA"
uci set mr1500x-wifi.wwan.enabled=1
uci set mr1500x-wifi.radio2g.enabled=0
uci set mr1500x-wifi.radio5g.enabled=0
uci set mr1500x-wifi.radio2g.country="$COUNTRY"
uci set mr1500x-wifi.radio5g.country="$COUNTRY"
uci set wireless.wwan.device="$RADIO"
uci set wireless.wwan.ifname="$STA"
uci set wireless.wwan.disabled=0
uci set wireless.radio0.disabled=1
uci set wireless.radio1.disabled=1
uci set wireless.radio0.country="$COUNTRY"
uci set wireless.radio1.country="$COUNTRY"

# Join every physical Ethernet port to the local bridge, including the WAN port.
uci -q delete "network.$BRIDGE_SECTION.ports" || :
uci add_list "network.$BRIDGE_SECTION.ports=eth0.2"
uci add_list "network.$BRIDGE_SECTION.ports=eth1.1"
uci -q delete network.wan || :
uci -q delete network.wan6 || :
uci set network.lan.proto=static
uci set network.lan.ipaddr=192.168.77.1
uci set network.lan.netmask=255.255.255.0
uci set network.lan.delegate=0
uci -q delete network.lan.gateway || :
uci -q delete network.lan.dns || :
uci -q delete network.lan.ip6assign || :
uci set network.wwan=interface
uci set network.wwan.device="$STA"
uci set network.wwan.proto=static
uci set network.wwan.auto=0
uci set network.wwan.ipaddr=$ADDRESS
uci set network.wwan.netmask="$MASK"
uci set network.wwan.gateway=$GATEWAY
uci set network.wwan.dns=$GATEWAY
uci set network.wwan.delegate=0
uci set network.stabridge=interface
uci set network.stabridge.proto=relay
uci set network.stabridge.network='lan wwan'
uci set network.stabridge.ipaddr=$ADDRESS
uci set network.stabridge.gateway=$GATEWAY
uci set network.stabridge.forward_bcast=1
uci set network.stabridge.forward_dhcp=1

uci set dhcp.lan.ignore=1
uci set dhcp.wwan.ignore=1
uci set dhcp.lan.ra=disabled
uci set dhcp.lan.dhcpv6=disabled
uci set dhcp.lan.ndp=disabled

LAN_ZONE=
configure_zone() {
	local name
	config_get name "$1" name
	uci -q del_list "firewall.$1.network=wwan" || :
	uci -q del_list "firewall.$1.network=stabridge" || :
	if [ "$name" = lan ]; then
		uci set "firewall.$1.masq=0"
		LAN_ZONE=$1
		uci add_list "firewall.$1.network=wwan"
		uci add_list "firewall.$1.network=stabridge"
		uci set "firewall.$1.input=ACCEPT"
		uci set "firewall.$1.output=ACCEPT"
		uci set "firewall.$1.forward=ACCEPT"
	fi
	return 0
}
config_load firewall
config_foreach configure_zone zone
[ -n "$LAN_ZONE" ] || { echo "LAN firewall zone missing; restore $BACKUP" >&2; exit 1; }
# Keep the hardware routing/NAT accelerator out of the relayd policy routes.
uci set mr1500x-hw.hwnat.enabled=0
uci set mr1500x-hw.hwnat.mode=0
for config in network dhcp firewall mr1500x-wifi wireless mr1500x-hw; do
	uci commit "$config"
done
chmod 600 /etc/config/mr1500x-wifi /etc/config/wireless

/etc/init.d/dnsmasq disable
[ ! -x /etc/init.d/odhcpd ] || /etc/init.d/odhcpd disable
/etc/init.d/relayd enable
/etc/init.d/mr1500x-wwan enable

trap - EXIT HUP INT TERM

echo "Profile staged for $BAND ($STA). No network restart performed."
echo "After reboot: management $ADDRESS; wired fallback 192.168.77.1/24."
echo "DHCP server disabled; Ethernet clients use the upstream DHCP through relayd."
echo "Backup: $BACKUP (restore: sh $BACKUP/restore-profile.sh)."
echo "Radio country: $COUNTRY"
echo "Review the configuration, then reboot from the wired connection."
