#!/bin/sh
# Read-only preflight; applying a private profile to a RAM overlay loses it.
check_persistence() {
    local index available
    index=$(sed -n 's/^mtd\([0-9]*\):.*"rootfs_data".*$/\1/p' /proc/mtd)
    [ "$index" = 4 ] || return 1
    [ "$(cat /sys/class/mtd/mtd4/size)" = 5898240 ] || return 1
    [ "$(cat /sys/class/mtd/mtd4/offset)" = 6291456 ] || return 1
    awk '$1 == "/dev/mtdblock4" && $2 == "/overlay" && $3 == "jffs2" &&
         $4 ~ /(^|,)rw(,|$)/ {ok=1} END {exit !ok}' /proc/mounts || return 1
    awk '$2 == "/" && $3 == "overlay" && $4 ~ /(^|,)rw(,|$)/ &&
         $4 ~ /(^|,)upperdir=\/overlay\/upper(,|$)/ &&
         $4 ~ /(^|,)workdir=\/overlay\/work(,|$)/ {ok=1} END {exit !ok}' /proc/mounts || return 1
    [ "$(readlink /overlay/.fs_state)" = 2 ] || return 1
    available=$(df -k /overlay | awk 'END {print $4}')
    case "$available" in ''|*[!0-9]*) return 1;; esac
    [ "$available" -ge 512 ] || return 1
}
if ! check_persistence; then
    echo 'Persistent JFFS2 overlay is not ready or has less than 512 KiB free. No profile changes made.' >&2
    echo 'See docs/INSTALL.md under Storage. Leave the router powered and check again.' >&2
    return 1 2>/dev/null || exit 1
fi
