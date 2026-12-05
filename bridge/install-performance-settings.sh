#!/bin/sh
# Persist the measured RX mitigation and input backlog settings on an installed
# MR1500X bridge. This intentionally does not read or modify UCI profile files.
set -eu
umask 022

ROOT=${ROOT:-/}
if [ "$ROOT" = / ]; then
	[ "$(id -u)" = 0 ] || { echo "Run as root." >&2; exit 1; }
	[ "$(uname -r)" = 4.4.176 ] || { echo "Expected vendor kernel 4.4.176." >&2; exit 1; }
	grep -Fq ' (mr1500x@packet-recv-type) ' /proc/version && grep -q ' #3 ' /proc/version || {
		echo "Expected the hardware-tested packet-recv-type kernel #3." >&2; exit 1;
	}
	awk '$2 == "/overlay" && $3 == "jffs2" && $4 ~ /(^|,)rw(,|$)/ { ok=1 } END { exit !ok }' /proc/mounts || {
		echo "Persistent writable JFFS2 overlay is required." >&2; exit 1;
	}
	CMD=/proc/net/rtk_wifi6/wlan0/odm/phl_cmd
	[ -w "$CMD" ] || { echo "RTL8832BR mitigation command is unavailable." >&2; exit 1; }
else
	# ROOT is provided only for offline fixture checks; never execute target actions.
	CMD=$ROOT/proc/net/rtk_wifi6/wlan0/odm/phl_cmd
	[ -d "$ROOT/etc" ] || { echo "Invalid fixture root." >&2; exit 1; }
	grep -Fq ' (mr1500x@packet-recv-type) ' "$ROOT/proc/version" && grep -q ' #3 ' "$ROOT/proc/version" || {
		echo "Expected the hardware-tested packet-recv-type kernel #3." >&2; exit 1;
	}
	awk '$2 == "/overlay" && $3 == "jffs2" && $4 ~ /(^|,)rw(,|$)/ { ok=1 } END { exit !ok }' "$ROOT/proc/mounts" || {
		echo "Persistent writable JFFS2 overlay is required." >&2; exit 1;
	}
fi

if [ "$ROOT" = / ]; then
	echo 'phl phl_rx int_mit' > "$CMD" || { echo "Could not query RX mitigation mode." >&2; exit 1; }
	case "$(cat "$CMD")" in
		*'RX interrupt mitigation is dynamic!'*|*'RX interrupt mitigation is fixed!'*) ;;
		*) echo "Driver did not return a recognized mitigation mode." >&2; exit 1 ;;
	esac
fi

HOTPLUG=$ROOT/etc/hotplug.d/iface/95-mr1500x-rx-mit
SYSCTL=$ROOT/etc/sysctl.d/95-mr1500x-backlog.conf
install_owned_file() {
	dest=$1
	content=$2
	dir=$(dirname "$dest")
	mkdir -p "$dir"
	tmp=$dir/.$(basename "$dest").tmp.$$
	trap 'rm -f "$tmp"' EXIT HUP INT TERM
	printf '%s\n' "$content" > "$tmp"
	chmod 0644 "$tmp"
	if [ -f "$dest" ] && cmp -s "$tmp" "$dest"; then
		rm -f "$tmp"
	else
		mv -f "$tmp" "$dest"
	fi
	trap - EXIT HUP INT TERM
}

hook='#!/bin/sh
# Enable the vendor RX interrupt watchdog only for the 5 GHz client.
if [ "${ACTION:-}" = ifup ] && [ "${INTERFACE:-}" = wwan ] && [ "${DEVICE:-}" = wlan0-vxd ]; then
    (
        cmd=/proc/net/rtk_wifi6/wlan0/odm/phl_cmd
        [ -w "$cmd" ] || exit 0
        echo "phl phl_rx int_mit" > "$cmd" || exit 1
        case "$(cat "$cmd")" in
            *"RX interrupt mitigation is dynamic!"*) exit 0 ;;
            *"RX interrupt mitigation is fixed!"*)
                echo "phl phl_rx int_mit 1" > "$cmd" || exit 1
                echo "phl phl_rx int_mit" > "$cmd" || exit 1
                case "$(cat "$cmd")" in *"RX interrupt mitigation is dynamic!"*) exit 0 ;; esac
                ;;
            *) exit 0 ;;
        esac
        logger -t mr1500x-rx-mit "Driver did not confirm dynamic mode."
        exit 1
    )
fi'
install_owned_file "$HOTPLUG" "$hook"
install_owned_file "$SYSCTL" '# MR1500X 5 GHz relay ingress queue, measured at 100 Mbit/s.
net.core.netdev_max_backlog=2048'

if [ "$ROOT" = / ]; then
	/sbin/sysctl -p "$SYSCTL" >/dev/null
	actual=$(/sbin/sysctl -n net.core.netdev_max_backlog)
	[ "$actual" = 2048 ] || { echo "Backlog readback failed: $actual" >&2; exit 1; }
	ACTION=ifup INTERFACE=wwan DEVICE=wlan0-vxd /bin/sh "$HOTPLUG"
	echo 'phl phl_rx int_mit' > "$CMD"
	cat "$CMD" | grep -q 'RX interrupt mitigation is dynamic!' || {
		echo "Dynamic RX mitigation readback failed." >&2
		exit 1
	}
	printf 'Installed and verified RX mitigation and backlog settings.\n'
else
	printf 'Staged fixture files under %s; target actions were not run.\n' "$ROOT"
fi
