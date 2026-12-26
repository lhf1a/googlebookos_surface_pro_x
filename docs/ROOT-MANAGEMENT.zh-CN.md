# KernelSU Next / Zygisk / 默认模块集成

集成基于统一的 Linux `6.18.60-sq2-android1` LTS 内核源码树，不迁移 GKI 或使用手机预编译内核。

## 内核集成

- 基线：**KernelSU-Next** `v3.4.2`（版本号 `33355`，或由 `scripts/build_ksu_next.py` 自动拉取最新稳定版；可通过 `--ksu-next-src` 指定源码或 `--skip-ksu-upgrade` 跳过升级）。
- `scripts/build_ksu_next.py` 将 `drivers/kernelsu/` 同步至 `6.18.60` 内核树，向 `drivers/kernelsu/Kbuild` 写入准确的 `KSU_VERSION_FALLBACK` 与 `KSU_VERSION_TAG_FALLBACK`，并编译 ABI 匹配的 `susfs_guard_lkm.ko`（`kernel/susfs`）。
- `probe/test2/storage-ready-stage` 在 bind-mount 时保留 `init.rc` 文件名，确保 KernelSU `is_init_rc()` 正常触发模块生命周期，无需改动只读 `super` 分区。

## 用户态自举与管理器

`probe/test2/ksu-framework-boot` 在正常单用户（`user 0`）启动完成（`sys.boot_completed=1`）后异步执行；当内核命令行包含 `sq2.rescue=1`（救援模式）或 `sq2.ksu=0` 时自动跳过：

- 校验 `/etc/sq2-ksu/expected-version` 与 `ksud debug version` 内核版本一致后，安装或升级 `/data/adb/ksud` 并记录 `/data/adb/.sq2-ksu-version`。
- 为 `user 0` 及当前活动用户安装或随内核配对升级官方 `com.rifsxd.ksunext` 管理器，且不会降级用户自行更新的高版本包。

## 内置模块与加固初始化

`scripts/build_ksu_modules.py` 与 `probe/test2/sq2-ksu-modules-boot` 在 `ksud` 就绪后按编号顺序自动安装并启用 `/etc/sq2-ksu-modules/*.zip`（当 `versionCode` 递增、LKM `vermagic` ABI 变化或守护进程二进制更新时自动覆盖重装）：

- **`10-zygisk-next.zip`**：`Dr-TSNG/ZygiskNext`（`1.5.3` / 最新稳定版，`id=zygisksu`）。
- **`20-sq2-game-opt.zip`**：`sq2-game-opt`（`v1.0.2`，CPU/GPU 调度提频、线程绑核与 Vulkan/EGL 优化模块）。
- **`30-device_faker.zip`**：`lhf1a/device_faker_gfx`（跟踪 `main` 分支，支持随内核编译 `lkm/df_gpu_vfs.ko`，按应用进程隔离伪装机型与 GPU，不修改全局机型或系统 DPI）。
- 当构建目录提供可选模块（`40-oh_my_keymint.zip`、`50-hma_oss.zip`、`60-fusehide.zip`）与 `/etc/sq2-ksu-seed/` 种子文件时，首启非破坏性写入 `selinux_hide`、`shell_su_adb_only`、`spx-susfs-ctl`、`susfs_guard_lkm.ko` 及每机独立随机 `boot_hash`。
