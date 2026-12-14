#!/system/bin/sh
# Late service sync for susfs_guard_lkm module visibility, sus_map, and boot hash alignment.
sleep 5
if [ -w /proc/susfs_hide_modules ]; then
    if [ -d /sys/module/df_gpu_vfs ]; then
        echo "susfs_guard_lkm df_gpu_vfs" > /proc/susfs_hide_modules 2>/dev/null || true
    else
        echo "susfs_guard_lkm" > /proc/susfs_hide_modules 2>/dev/null || true
    fi
fi
CTL=/data/adb/susfs/spx-susfs-ctl
if [ -x "$CTL" ] && "$CTL" version >/dev/null 2>&1; then
    for p in \
        /dev/__properties__/u:object_r:qemu_sf_lcd_density_prop:s0 \
        /dev/__properties__/u:object_r:qemu_hw_prop:s0; do
        [ -e "$p" ] && "$CTL" add_sus_map "$p" >/dev/null 2>&1 || true
    done
fi
KSUD=/data/adb/ksud
[ -x "$KSUD" ] || KSUD=/data/adb/ksu/bin/ksud
if [ -s /data/adb/boot_hash ] && [ -x "$KSUD" ]; then
    BH=$(tr -d '\r\n ' < /data/adb/boot_hash)
    CUR=$(getprop ro.boot.vbmeta.digest 2>/dev/null || true)
    if [ -n "$BH" ] && [ "$CUR" != "$BH" ]; then
        "$KSUD" resetprop -n ro.boot.vbmeta.digest "$BH" >/dev/null 2>&1 || true
        "$KSUD" resetprop -c >/dev/null 2>&1 || true
    fi
fi
