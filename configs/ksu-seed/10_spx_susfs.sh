#!/system/bin/sh
# Load SPX KernelSU-Next susfs_guard_lkm and apply standard runtime visibility rules.
MOD_KO=/data/adb/susfs/susfs_guard_lkm.ko
CTL=/data/adb/susfs/spx-susfs-ctl
KSUD=/data/adb/ksud
[ -x "$KSUD" ] || KSUD=/data/adb/ksu/bin/ksud

if [ ! -d /sys/module/susfs_guard_lkm ] && [ -f "$MOD_KO" ] && [ -x "$KSUD" ]; then
    "$KSUD" insmod "$MOD_KO" >/dev/null 2>&1 || true
fi

if [ -x "$CTL" ] && "$CTL" version >/dev/null 2>&1; then
    for p in \
        /dev/__properties__/u:object_r:qemu_sf_lcd_density_prop:s0 \
        /dev/__properties__/u:object_r:qemu_hw_prop:s0; do
        [ -e "$p" ] && "$CTL" add_sus_map "$p" >/dev/null 2>&1 || true
    done

    "$CTL" add_sus_path /data/adb >/dev/null 2>&1 || true
    "$CTL" hide_sus_mnts 1 >/dev/null 2>&1 || true
    "$CTL" avc_spoof 1 >/dev/null 2>&1 || true
    "$CTL" enable_log 0 >/dev/null 2>&1 || true

    if [ -w /proc/susfs_hide_modules ] && [ -d /sys/module/df_gpu_vfs ]; then
        echo "add df_gpu_vfs" > /proc/susfs_hide_modules 2>/dev/null || true
    fi

    if [ -r /proc/version ] && grep -qE '\([^)@]*@[^)]*\)' /proc/version 2>/dev/null; then
        if ! grep -q '(build-user@build-host)' /proc/version 2>/dev/null; then
            FAKE_VER=/data/adb/susfs/fake_proc_version
            sed 's/([^)@]*@[^)]*)/(build-user)/' /proc/version > "$FAKE_VER"
            chmod 0644 "$FAKE_VER"
            chcon u:object_r:system_file:s0 "$FAKE_VER" 2>/dev/null || true
            "$CTL" add_open_redirect /proc/version "$FAKE_VER" 3 >/dev/null 2>&1 || true
        fi
    fi
fi
