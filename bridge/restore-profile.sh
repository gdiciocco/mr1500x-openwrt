#!/bin/sh
# Run the copy stored in /root/mercusys-before-profile-.../ after an apply.
set -e
umask 077
BASE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "Root required" >&2; exit 1; }
[ -d "$BASE/config" ] && [ -f "$BASE/services" ] || {
	echo "Run the restore script from the backup directory on the router." >&2
	exit 1
}
# UCI deltas survive copying /etc/config; clear only the packages we modified.
printf '%s\n' "$BASE" > /var/run/mr1500x-profile-staged
for config in network dhcp firewall mr1500x-wifi wireless mr1500x-hw; do
	uci -q revert "$config" || :
	cp -a "$BASE/config/$config" "/etc/config/$config"
	uci -q revert "$config" || :
done
while read -r service state; do
	[ -x "/etc/init.d/$service" ] || continue
	case "$state" in
		enabled) "/etc/init.d/$service" enable ;;
		disabled|absent) "/etc/init.d/$service" disable ;;
	esac
done < "$BASE/services"
echo "Previous configuration and service enablement restored; reboot to apply."
