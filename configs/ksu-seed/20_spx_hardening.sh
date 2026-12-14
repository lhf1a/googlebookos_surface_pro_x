#!/system/bin/sh
# SPX boot-property coherence and standard Android /proc hidepid alignment.
KSUD=/data/adb/ksud
[ -x "$KSUD" ] || KSUD=/data/adb/ksu/bin/ksud

if [ -w /proc/cmdline ] && grep -qE 'androidboot\.(verifiedbootstate=orange|vbmeta\.device_state=unlocked|selinux=permissive)' /proc/cmdline 2>/dev/null; then
    NEW_CMDLINE=$(sed \
        -e 's/androidboot\.verifiedbootstate=orange/androidboot.verifiedbootstate=green/g' \
        -e 's/androidboot\.vbmeta\.device_state=unlocked/androidboot.vbmeta.device_state=locked/g' \
        -e 's/ androidboot\.selinux=permissive//g' \
        -e 's/androidboot\.selinux=permissive //g' \
        /proc/cmdline)
    printf '%s\n' "$NEW_CMDLINE" > /proc/cmdline 2>/dev/null || true
fi

if [ -x "$KSUD" ]; then
    "$KSUD" resetprop -n ro.boot.verifiedbootstate green 2>/dev/null || true
    "$KSUD" resetprop -n ro.boot.vbmeta.device_state locked 2>/dev/null || true
    "$KSUD" resetprop -n ro.boot.flash.locked 1 2>/dev/null || true
    if [ "$(getprop ro.boot.selinux 2>/dev/null || true)" = "permissive" ]; then
        "$KSUD" resetprop -n --delete ro.boot.selinux 2>/dev/null || true
    fi
    if [ -s /data/adb/boot_hash ]; then
        BH=$(tr -d '\r\n ' < /data/adb/boot_hash)
        [ -n "$BH" ] && "$KSUD" resetprop -n ro.boot.vbmeta.digest "$BH" 2>/dev/null || true
    fi
    "$KSUD" resetprop -c 2>/dev/null || true
fi

mount -o remount,hidepid=invisible,gid=3009 /proc 2>/dev/null || \
    mount -o remount,hidepid=2,gid=3009 /proc 2>/dev/null || true
