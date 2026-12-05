#!/bin/sh
# Explicit one-time repair for this kit and the measured MR1500X v2 layout.
# No mount, pivot, firmware write, firstboot, or automatic reboot.
set -eu
umask 077
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH LC_ALL=C
fail() { echo "STOP: $*" >&2; exit 1; }
equal() { [ "$1" = "$2" ] || fail "$3 (got $1, expected $2)"; }
hash() { sha256sum "$1" | awk '{print $1}'; }
bytes() { wc -c < "$1" | tr -d ' \n'; }
BASE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$BASE" in /tmp/mercusys-overlay-repair-*) ;; *) fail 'Unexpected working directory';; esac
MODE=${1:-check}
BOOT=$(cat /proc/sys/kernel/random/boot_id)
MODULE_SHA=723b7a8604d563ecb99398dc3e4bedd58060952b4e52c824f3fa31bfd69c9a2c
MTD_SHA=8633eeaad2b7b365f9f8dacd0ab1b2cc31bd9954758b02ef0e493d870d957b8b
FF_SHA=48b4fbdcb598dd3f7ba6e03008e60f8429e5132a2fd3147d285e5871d58fb7d4

node() {
    n=$1; expected_minor=$2
    [ -c "/dev/$n" ] && [ ! -L "/dev/$n" ] || fail "Not a direct character node: $n"
    equal "$(ls -ln "/dev/$n" | awk '{print $5 $6}')" "90,$expected_minor" "Device number for $n"
}
attr() { equal "$(cat "/sys/class/mtd/mtd$1/$2")" "$3" "mtd$1/$2"; }
guards() {
    equal "$(id -u)" 0 'Root required'
    equal "$(uname -r)" 4.4.176 'Kernel'
    equal "$(hash /rom/lib/modules/4.4.176/rootfs_data_part.ko)" "$MODULE_SHA" 'ROM module'
    equal "$(hash /lib/modules/4.4.176/rootfs_data_part.ko)" "$MODULE_SHA" 'Module file'
    equal "$(hash /rom/sbin/mtd)" "$MTD_SHA" 'ROM erase utility'
    grep -q '^rootfs_data_part ' /proc/modules || fail 'Bounded partition module not loaded'
    for pair in master:rootfs offset:6291456 size:5898240 name:rootfs_data; do
        key=${pair%%:*}; value=${pair#*:}
        equal "$(cat "/sys/module/rootfs_data_part/parameters/$key")" "$value" "Module $key"
    done
    equal "$(sed -n 's/^mtd\([0-9]*\):.*"rootfs_data".*$/\1/p' /proc/mtd)" 4 'Unique child partition'
    attr 2 name rootfs; attr 2 size 12517376; attr 2 offset 4194304; attr 2 erasesize 65536
    attr 3 name ART; attr 3 size 65536; attr 3 offset 16711680; attr 3 erasesize 65536
    attr 4 name rootfs_data; attr 4 size 5898240; attr 4 offset 6291456; attr 4 erasesize 65536
    attr 4 flags 0xc00; attr 4 dev 90:8
    node mtd4 8; node mtd4ro 9; node mtd2ro 5; node mtd3ro 7
    # 0x400000 + 0x600000 + 0x5a0000 = 0xfa0000 (factory tail starts here).
    equal "$((4194304 + 6291456 + 5898240))" 16384000 'Factory boundary'
    awk '$1 == "overlayfs:/tmp/root" && $2 == "/" && $3 == "overlay" &&
         $4 ~ /(^|,)upperdir=\/tmp\/root\/upper(,|$)/ {ok=1} END {exit !ok}' /proc/mounts || fail 'Root is not the expected RAM overlay'
    if grep -Eq '^/dev/mtd(block)?4(ro)? |^[^ ]+ /overlay ' /proc/mounts; then
        fail 'Child or overlay is mounted; repair not applicable'
    fi
    [ -r /proc/self/mountinfo ] || fail 'Cannot verify mounted device numbers'
    if awk '$3 == "31:4" {found=1} END {exit !found}' /proc/self/mountinfo; then
        fail 'Child device 31:4 is mounted (possibly through an alias)'
    fi
    [ ! -e /tmp/.failsafe ] || fail 'Failsafe mode is not supported'
    # S95done must have finished its first mount attempt before any erase.
    [ "$(cut -d. -f1 /proc/uptime)" -ge 120 ] || fail 'Wait two minutes after boot'
    if pidof mount_root >/dev/null; then fail 'mount_root is still running'; fi
    dmesg | grep -Fq 'Cowardly refusing to erase blocks on filesystem with no valid JFFS2 nodes' || fail 'Current boot lacks the confirmed JFFS2 fault; collect diagnostics again'
    dmesg | grep -Eq 'jffs2: empty_blocks [0-9]+, bad_blocks 0, c->nr_blocks 90$' || fail 'Unexpected JFFS2 block scan; collect diagnostics again'
    logread | grep -Fq 'mount -t jffs2 /dev/mtdblock4 /rom/overlay: I/O error' || fail 'Current boot lacks the expected mount failure; collect diagnostics again'
    [ "$(hash /dev/mtd4ro)" != "$FF_SHA" ] || fail 'Child is already erased; reboot and check persistence instead'
}

copy_flash() {
    dd if=/dev/mtd4ro of="$BASE/rootfs_data-before.bin" bs=65536 count=90
    dd if=/dev/mtd2ro of="$BASE/factory-tail-before.bin" bs=65536 skip=186 count=5
    dd if=/dev/mtd3ro of="$BASE/ART-before.bin" bs=65536 count=1
    equal "$(bytes "$BASE/rootfs_data-before.bin")" 5898240 'Child backup length'
    equal "$(bytes "$BASE/factory-tail-before.bin")" 327680 'Factory tail backup length'
    equal "$(bytes "$BASE/ART-before.bin")" 65536 'ART backup length'
    equal "$(hash /dev/mtd4ro)" "$(hash "$BASE/rootfs_data-before.bin")" 'Child backup readback'
    verify_factory before
}
verify_factory() {
    phase=$1
    dd if=/dev/mtd2ro of="$BASE/tail-$phase.bin" bs=65536 skip=186 count=5
    equal "$(bytes "$BASE/tail-$phase.bin")" 327680 'Factory readback length'
    equal "$(hash "$BASE/tail-$phase.bin")" "$(hash "$BASE/factory-tail-before.bin")" 'Factory tail unchanged'
    equal "$(hash /dev/mtd3ro)" "$(hash "$BASE/ART-before.bin")" 'ART unchanged'
}

guards
case "$MODE" in
    check) echo 'CHECK_OK: bounded unmounted child [0xa00000,0xfa0000), RAM root';;
    backup)
        [ ! -e "$BASE/boot-id" ] || fail 'Backup already exists; start a new local run'
        copy_flash
        cat /proc/mtd > "$BASE/layout.txt"
        cat /proc/mounts > "$BASE/mounts-before.txt"
        printf '%s\n' "$BOOT" > "$BASE/boot-id"
        hash "$0" > "$BASE/script-sha256"
        for file in rootfs_data-before.bin factory-tail-before.bin ART-before.bin; do
            echo "BACKUP_SHA256 $(hash "$BASE/$file") $(bytes "$BASE/$file") $file"
        done
        echo 'BACKUP_READY';;
    erase)
        [ "$#" = 2 ] || fail 'PC-verified child backup hash required'
        equal "$(cat "$BASE/boot-id")" "$BOOT" 'Boot changed since backup'
        equal "$(cat "$BASE/script-sha256")" "$(hash "$0")" 'Repair script changed'
        equal "$2" "$(hash "$BASE/rootfs_data-before.bin")" 'PC backup confirmation'
        equal "$(hash /dev/mtd4ro)" "$2" 'Child changed since backup'
        verify_factory pre-erase
        guards
        echo 'ERASING_ONLY_CHILD: /dev/mtd4, 90 blocks, 5898240 bytes'
        /rom/sbin/mtd erase /dev/mtd4 2>&1
        sync
        dd if=/dev/mtd4ro of="$BASE/erased-readback.bin" bs=65536 count=90
        equal "$(bytes "$BASE/erased-readback.bin")" 5898240 'Erased readback length'
        equal "$(hash "$BASE/erased-readback.bin")" "$FF_SHA" 'All 90 blocks must be erased'
        verify_factory post-erase
        echo 'ERASE_VERIFIED: all-FF child; factory tail and ART unchanged'
        echo 'Reboot manually, then wait two minutes before checking persistence.';;
    *) fail 'Use check, backup, or erase';;
esac
