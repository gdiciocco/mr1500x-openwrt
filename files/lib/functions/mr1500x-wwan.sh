#!/bin/sh
# The vendor driver pre-creates these STA interfaces. Never create them with iw.
mr1500x_wwan_radio() {
	case "$1" in
		wlan1-vxd) echo radio2g ;;
		wlan0-vxd) echo radio5g ;;
		*) return 1 ;;
	esac
}

mr1500x_wwan_completed() {
	# A visible BSSID does not prove that the WPA handshake has completed.
	# wpa_cli works across the two drivers without relying on 5 GHz WEXT output.
	local status
	status=$(wpa_cli -p /var/run/wpa_supplicant -i "$1" status 2>/dev/null) || return 1
	printf '%s\n' "$status" | grep -qx 'wpa_state=COMPLETED'
}

mr1500x_wwan_country() {
	local device="$1" country="$2" node readback
	[ "$device" = wlan0-vxd ] || return 0
	node=${3:-/proc/net/rtk_wifi6/wlan0/country_code}
	[ -w "$node" ] && [ -r "$node" ] || return 1
	printf '%s\n' "$country" > "$node" || return 1
	readback=$(cat "$node") || return 1
	[ -n "$readback" ] || return 1
	case "$readback" in *unspecified*) return 1 ;; esac
	# The vendor reader exposes the power domain, not the exact alpha2 code.
	case "$country" in
		IT|DE) printf '%s\n' "$readback" | grep -qw ETSI || return 1 ;;
	esac
}

# Match stock rtk_wlan_extend.sh / wifivapmac: VXD is slot 3, not the
# driver's placeholder 0e:00:00:00:00:00. Never write factory flash.
mr1500x_wwan_station_mac() {
	local primary="$1" first
	printf '%s\n' "$primary" | grep -Eq '^([0-9a-f]{2}:){5}[0-9a-f]{2}$' || return 1
	case "$primary" in 00:00:00:00:00:00|ff:ff:ff:ff:ff:ff) return 1 ;; esac
	first=${primary%%:*}
	[ $((0x$first & 1)) -eq 0 ] || return 1
	printf '%02x:%s\n' $(((0x$first + 16 * 3 + 2) & 255)) "${primary#*:}"
}

mr1500x_wwan_prepare_mac() {
	[ "$1" = wlan0-vxd ] || return 0
	local primary station pass pair device desired current flags
	[ -r /lib/functions/mr1500x-mac.sh ] || return 1
	. /lib/functions/mr1500x-mac.sh
	primary=$(mr1500x_wifi_mac wlan0) || return 1
	station=$(mr1500x_wwan_station_mac "$primary") || return 1
	# Provision only existing, inactive interfaces. Do not pre-up the radio:
	# wpa_supplicant opens it after the country plan has been configured.
	# Check both adapters before the first write, then recheck before each set.
	for pass in check write; do
		for pair in "wlan0=$primary" "wlan0-vxd=$station"; do
			device=${pair%%=*}; desired=${pair#*=}
			read current < "/sys/class/net/$device/address" || return 1
			[ "$current" != "$desired" ] || continue
			read flags < "/sys/class/net/$device/flags" || return 1
			[ $((flags & 1)) -eq 0 ] || return 1
			if [ "$device" = wlan0 ]; then
				read flags < /sys/class/net/wlan0-vxd/flags || return 1
				[ $((flags & 1)) -eq 0 ] || return 1
			fi
			[ "$pass" = write ] || continue
			ip link set dev "$device" address "$desired" || return 1
			read current < "/sys/class/net/$device/address" || return 1
			[ "$current" = "$desired" ] || return 1
		done
	done
}

mr1500x_wwan_ready() {
	local status up device
	status=$(ubus -t 3 call network.interface.wwan status 2>/dev/null) || return 1
	up=$(jsonfilter -s "$status" -e '@.up' 2>/dev/null)
	device=$(jsonfilter -s "$status" -e '@.l3_device' 2>/dev/null)
	[ "$up" = true ] && [ "$device" = "$1" ]
}

mr1500x_wwan_mutate() {
	[ ! -e /var/run/mr1500x-profile-staged ] || return 1
	ubus -t 3 call "$@" >/dev/null 2>&1
}

mr1500x_wwan_watch() {
	local device="$1" supplicant_pid="$2" reported=0
	# Keep retrying after a slow/DFS association or a temporary netifd failure.
	# This runs in the background and never delays the remaining boot services.
	while kill -0 "$supplicant_pid" 2>/dev/null; do
		if [ -e /var/run/mr1500x-profile-staged ]; then
			sleep 5
			continue
		fi
		if mr1500x_wwan_completed "$device"; then
			if mr1500x_wwan_ready "$device"; then
				if [ "$reported" = 0 ]; then
					logger -t mr1500x-wwan "authenticated and network ready on $device"
					mr1500x_wwan_mutate network.wireless down || :
					mr1500x_wwan_mutate network.wireless up || :
					reported=1
				fi
			else
				# /sbin/ifup reloads the WHOLE network and resets pending DHCP.
				# The per-interface up method is idempotent while setup is pending.
				if mr1500x_wwan_mutate network.interface.wwan add_device \
					"{\"name\":\"$device\"}"; then
					mr1500x_wwan_mutate network.interface.wwan up || :
				fi
				reported=0
			fi
		else
			if mr1500x_wwan_ready "$device"; then
				mr1500x_wwan_mutate network.interface.wwan down || :
				mr1500x_wwan_mutate network.interface.wwan remove_device \
					"{\"name\":\"$device\"}" || :
			fi
			reported=0
		fi
		sleep 5
	done
}
