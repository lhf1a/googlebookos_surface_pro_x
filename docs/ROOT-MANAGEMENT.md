# KernelSU Next / Zygisk / Bundled Modules

Integration targets the unified Linux `6.18.60-sq2-android1` LTS source tree without migrating to GKI or phone prebuilt kernels.

## Kernel Integration

- Baseline: **KernelSU-Next** `v3.4.2` (`versionCode` `33355`, or latest stable release resolved by `scripts/build_ksu_next.py`; override via `--ksu-next-src` or `--skip-ksu-upgrade`).
- `scripts/build_ksu_next.py` stages `drivers/kernelsu/` into the `6.18.60` kernel tree, stamps `KSU_VERSION_FALLBACK` and `KSU_VERSION_TAG_FALLBACK` in `drivers/kernelsu/Kbuild`, and builds the ABI-matched `susfs_guard_lkm.ko` module (`kernel/susfs`).
- `probe/test2/storage-ready-stage` preserves the `init.rc` basename across bind mounts so KernelSU's `is_init_rc()` hook triggers module lifecycle stages without modifying the stock `super` image.

## Userspace Bootstrap and Manager

`probe/test2/ksu-framework-boot` runs asynchronously after `sys.boot_completed=1` on normal single-user (`user 0`) boots and exits immediately when `sq2.rescue=1` or `sq2.ksu=0` is present on `/proc/cmdline`:

- Verifies `/etc/sq2-ksu/expected-version` against `ksud debug version`, installs or upgrades `/data/adb/ksud`, and records `/data/adb/.sq2-ksu-version`.
- Installs or upgrades the official `com.rifsxd.ksunext` Manager APK across `user 0` and active Android users without downgrading newer user-installed versions.

## Bundled Modules and Hardening Seeds

`scripts/build_ksu_modules.py` and `probe/test2/sq2-ksu-modules-boot` provision `/etc/sq2-ksu-modules/*.zip` in deterministic numeric order after `ksud` is ready (automatically upgrading on higher `versionCode`, LKM `vermagic` ABI changes, or daemon binary updates):

- **`10-zygisk-next.zip`**: `Dr-TSNG/ZygiskNext` (`1.5.3` / latest stable release, `id=zygisksu`).
- **`20-sq2-game-opt.zip`**: `sq2-game-opt` (`v1.0.2`, CPU/GPU scheduler boost, thread placement, and Vulkan/EGL optimizer).
- **`30-device_faker.zip`**: `lhf1a/device_faker_gfx` (`main` branch with optional `lkm/df_gpu_vfs.ko` per-app model/GPU isolation, keeping global device identity and DPI untouched).
- Optional modules (`40-oh_my_keymint.zip`, `50-hma_oss.zip`, `60-fusehide.zip`) and `/etc/sq2-ksu-seed/` hooks (`selinux_hide`, `shell_su_adb_only`, `spx-susfs-ctl`, `susfs_guard_lkm.ko`, and per-device random `boot_hash`) are seeded non-destructively when staged.
