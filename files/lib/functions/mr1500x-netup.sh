#!/bin/sh
# Keep emergency reachability on the configured LAN, not a hard-coded gateway IP.
mr1500x_valid_ipv4() {
	printf '%s\n' "$1" | awk -F. '
		NR != 1 || NF != 4 { bad=1; exit }
		{ for (i=1; i<=4; i++) if ($i !~ /^(0|[1-9][0-9]?[0-9]?)$/ || $i+0 > 255) { bad=1; exit } }
		END { exit (bad || NR != 1) }
	'
}

mr1500x_lan_settings() {
	local proto addr mask
	# A staged profile/restore must not become live before its explicit reboot.
	[ ! -e /var/run/mr1500x-profile-staged ] || return 1
	proto=$(uci -q get network.lan.proto 2>/dev/null)
	# Do not impose an address on an intentionally unnumbered or DHCP LAN.
	case "$proto" in static) ;; *) return 1 ;; esac
	addr=$(uci -q get network.lan.ipaddr 2>/dev/null)
	mask=$(uci -q get network.lan.netmask 2>/dev/null)
	mr1500x_valid_ipv4 "$addr" || return 1
	mr1500x_valid_ipv4 "$mask" || return 1
	[ ! -e /var/run/mr1500x-profile-staged ] || return 1
	printf '%s %s\n' "$addr" "$mask"
}

mr1500x_has_lan_ip() {
	local dev
	for dev in br-lan eth0.2; do
		ip -4 addr show dev "$dev" 2>/dev/null | awk -v want="$1" '
			$1 == "inet" { split($2,a,"/"); if (a[1] == want) found=1 }
			END { exit !found }
		' && return 0
	done
	return 1
}
