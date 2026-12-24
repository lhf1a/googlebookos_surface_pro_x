# OTA 与 ADB 一键升级系统架构说明

## 1. 核心架构与文件清单

### 1.1 设备端 OTA 运行时（initramfs）
- `probe/ota/spx-ota-tool.c`：零依赖 C11 工具，静态编译为 ARM64 ELF，提供：
  - `sha256`（文件 / stdin）
  - `detect`（识别 `full-img` / `gzip` / `manifest`）
  - `inspect-gpt`（解析完整磁盘镜像 GPT，`super` 与 `SQ2PROBE` 偏移与大小）
  - `extract-stream`（单遍流式解压/提取并计算 `super` 与 `esp.fat` 的 SHA-256）
  - `capabilities`、`slice-sha256`、`extract-slice`（精确偏移/长度提取切片并计算 SHA-256）、`apply-delta`（`SPXDLT01` 4 KiB 块增量还原）、`assemble-super`（多切片回读校验刷写 `super`）及基于 `SPX_OTA_CONSOLE` 的节流终端进度条（`console-progress`）
- `/bin/hpatchz`（静态 ARM64 HDiffPatch 还原器，712 KB，ZSTD 支持）：当宿主机 `out/hdiffpatch-bin/aarch64/hpatchz` 或 `SPX_HPATCHZ_ARM64` 存在时由 `scripts/full_image_ota.py` 自动打入 initramfs，使用 `-s-64m` 流式控内存还原 `HPATCH` / `HPATCH_GZ` / `super-hpatch` 差分。
- `probe/ota/spx-ota-stage`：initramfs 早期离线升级器，在 `prepare-native-ssd` 发现磁盘与挂载 `/media/esp` 之后、`sq2-loop-slice` 挂载 `super` 之前执行，救援模式 `sq2.rescue=1` 下自动跳过：
  - 消费 `/media/esp/SPX-OTA-PENDING` 并原子重命名为 `SPX-OTA-INPROGRESS`，防止重启死循环
  - 支持增量/全量 `manifest` `.tar.gz`（含 `SUPER_MODE=delta` 按切片块增量）、`SCHEMA=2` `hpatch-delta`（含 `SUPER_MODE=hpatch` / `COPY` 与 `HPATCH_GZ` / `HPATCH` / `COPY_ESP` ESP 差分还原）与完整 `.img` / `.img.gz`
  - 校验包体与源切片 SHA-256、在 `/data/ota/super-stage/` 安全重构并回读校验 `super`、同步 ESP、`APPLY_SUPER=1` 时刷新全量 `dalvik-cache` 与 `package_cache`、写入 `SPX-OTA-RESULT.txt` 与 `SPX-OTA-LAST.log`
  - 通过 `/dev/console`（或 `SPX_OTA_CONSOLE`）向屏幕实时输出纯 ASCII 升级横幅、`[Step 1/5]`~`[Step 5/5]` 分步状态、字节/百分比/吞吐进度条及失败提示，同时保持 `/logs/spx-ota-stage.txt` 与 `SPX-OTA-LAST.log` 无控制字符干扰
  - 支持 `WIPE_DATA=0`（默认保留 `userdata` 与触控校准）或 `WIPE_DATA=1`（全新安装：清空 `userdata`、`metadata`、`misc`）
- `probe/ota/spx-ota-boot`：Android 启动后后台 root OTA 桥接守护进程：
  - 接管 `android.settings.SYSTEM_UPDATE_SETTINGS`，启用 `org.surface.advancedcontrol/.SystemUpdateActivity` 并停用冲突更新页
  - 当 `/bin/hpatchz` 可执行时上报 `ota_bridge_version=2` 与 `ota_capabilities=spxdlt01,hpatchz,esp-hpatch,super-hpatch`（否则上报 `ota_bridge_version=1`）
  - 处理 `ota-refresh` / `ota-inspect` / `ota-install` / `ota-cancel` / `ota-clear-result` / `ota-reboot`
  - `manifest` 或 `hpatch-delta` 且 `super` 未变化且 `WIPE_DATA=0` 时走在线 ESP 原子更新；其余情况暂存 `/data/ota/pending.pkg` 并写入 `SPX-OTA-PENDING` 走重启离线更新
- `scripts/full_image_ota.py`：交叉编译 `spx-ota-tool`，自动探测并打包 `/bin/hpatchz`（ARM64 静态二进制），写入 `/bin/spx-ota-{tool,stage,boot}`、`/etc/spx-ota-info`（含当前 `super` SHA-256），并 patch `/init`。
- `probe/test2/prepare-image-ssd`：将非 `userdata` 分区大小校验放宽为 `<`，兼容旧 39 分区布局在升级后引导 5 分区通用 initramfs。

### 1.2 系统更新 UI（`SurfaceAdvancedControl.apk` v2.9 / `versionCode 11`）
- `probe/advanced-control/SystemUpdateActivity.java`、`OtaClient.java`、`OtaPolicy.java`、`OnlineOtaCatalog.java`、`OnlineOtaClient.java`
- `probe/advanced-control/AndroidManifest.xml`：声明 `android.settings.SYSTEM_UPDATE_SETTINGS`（`priority="999"`）与 `INTERNET` 权限
- `probe/advanced-control/MainActivity.java`、`SettingsTheme.java`、`Strings.java`、`res/values*/strings.xml`：提供在线差分检查更新（拉取 `ota-delta/ota-index.json`、镜像加速 `gh-proxy.com` 开关、HTTP Range 断点续传与下载后 SHA-256 校验，不强制 RSA 验签）、本地包更新、中英双语支持及保留数据/全新安装选择与二次确认。
- **存量设备独立升级**：`SurfaceAdvancedControl-v2.9.apk` 复用 `private/advanced-control/signing.keystore`（与 `v1.1.1` 内置版签名证书 SHA-256 一致），可在 `v1.0.0`–`v1.1.1` 上直接覆盖安装；在旧版 `ota_bridge_version=1` 上自动匹配兼容过渡包（`super-delta` / `ota-esp`），在集成 `hpatchz` 的新版 `ota_bridge_version=2` 上自动匹配 **HDiffPatch 极简差分包**。

### 1.3 构建与 OTA 打包集成
- `scripts/build_ota_package.py`：支持 `--mode auto|delta|esp|full|super-delta`。全量构建自动生成 OTA 包；`super` 未变化时仅打包变更的 ESP 文件与清单；使用 `--mode super-delta` 时生成按 6 个 `_a` 分区切片的 `SPXDLT01` 块增量包（`ota-super-delta.tsv` + `payload/super-delta/*.spxdlt`），同时包含 `1 MiB` 与 `4 KiB` 候选源偏移，兼容 `3,460 MiB` 内置盘布局、存量 5 分区（`3,481 MiB`）、新 5 分区（`>= 4,096 MiB`）与 39 分区布局。
- `scripts/build_ota_delta_catalog.py`：使用工作站多线程 `hdiffz`（`-c-zstd-19-24 -p-64`）计算 `ESP + super` 方案 B（`SCHEMA=2` `hpatch-delta`）全量差分图（顺序链 + 直达最新版本边，并缓存跨 `mica` 底包的 `super` 切片差分）及旧版兼容 `SPXDLT01` 过渡包；生成后强制使用宿主机 `hpatchz -s-64m` 对全部输出文件与切片执行逐字节往返 SHA-256 校验，并输出 `ota-delta/ota-index.json`、`ota-index.json.sig`（RSA-4096）、`DELTA-REPORT.md` 与 `SHA256SUMS`。
- `scripts/track_mica_ota.py` & `scripts/prepare_mica_ota_base.py` & `configs/mica-ota-chain.json`：追踪官方 `mica` OTA 链（当前锁定 `16471258/273.R1 → 16693588/276.R5 → 16833189/286.R2 → 17068098/301.R2`），离线还原并校验原版 6 分区、裁剪 Dell 专属 `/vendor/etc/recovery/ota_recovery.img`（`301.R2` 为 119.7 MiB），并按 `4 KiB` 对齐紧排切片（首个切片从 `1 MiB` 起），使 `301.R2` 紧缩 `super` 为 `3,460 MiB <= 3,460 MiB`，导出 `desktop-services.jar`、`services.jar` 与 `vendor_build.prop` 供 `scripts/build.py full-image --mica-ota-base <dir>` 使用。
- `scripts/full_image.py` & `scripts/build-lts.py`：`build.py full-image` 默认生成 `ota/` 产物，传入 `--mica-ota-base <dir>` 时自动重打锁定目标（`301.R2`）JAR/属性补丁、为新镜像预留 `4,096 MiB` `super`（同时在构建清单和 `/etc/sq2-ssd-partitions` 记录实际紧缩大小 `super_payload_bytes` `3,460 MiB`；`spx-internal-install` 保留源盘完整容量并保证 `>= 4,096 MiB` 下界）并生成 `super-delta` 增量 OTA 包；也可单独执行 `python3 scripts/build.py ota --mode super-delta ...`。

### 1.4 PC 端 Root ADB 一键升级脚本
- Windows PowerShell：`tools/Upgrade-GooglebookViaAdb.ps1` + 启动器 `tools/Upgrade-GooglebookViaAdb.cmd`
- Linux POSIX sh：`tools/upgrade-googlebook-via-adb.sh`
- 能力：
  - 支持 `.img.gz` / `.img` / `.tar.gz`，自动识别包类型并解析 GPT / manifest
  - 支持保留数据或全新安装（`-WipeData` / `--wipe-data`）
  - 校验目标设备 `super` 容量与 `/data` 剩余空间；旧版无 `/etc/spx-ota-info` 时拒绝仅含 ESP 的 delta 包
  - 复用设备端已校验的 `/data/ota/pending.pkg`，命中 `check-staged-pkg` 时跳过重复 `adb push`
  - **双系统安全的 GRUB 修复（`ensure_grub_boots_sq2nat`）**：备份并清理残留 `EFI/BOOT/grubenv`；检测到含 `bootmgfw.efi` 的 Windows 双系统菜单时完整保留 Windows 入口并补全 `/EFI/SQ2Nat/start.efi`；单系统旧菜单自动备份为 `EFI/BOOT/grub.cfg.ota-bak` 并更新为标准 `/EFI/SQ2Nat/start.efi` 菜单。

---

## 2. 版本发布与在线差分更新流程

系统采用 **「大版本全量 + 小版本差分」** 发布策略，所有差分索引存放于仓库 `ota-delta/`，二进制差分包与独立升级 APK 统一托管在 GitHub Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store)。

### 2.1 大版本 / 底包锚点发布（`1.x.0` 或上游 `mica` `super` 变更）
1. 执行完整构建：`python3 scripts/build.py full-image --mica-ota-base <dir> ...`，产出 `generic.img.gz`、`ota-full`、`ota-super-delta`、`ota-esp`、`BUILD-INFO.json` 与 `SHA256SUMS`。
2. 在该版本 GitHub Release 与网盘（Google Drive / 百度网盘）发布全量包（`.img.gz` / `ota-full` 超过 GitHub 2 GiB 单文件限制，仅走网盘）。
3. 在 `scripts/build_ota_delta_catalog.py` 的 `VERSIONS_META`、`MICA_BASE_DIRS` 与 `DELTA_EDGES` 中登记新版本及迁移边（保留上一个大版本锚点及活跃小版本直达新版本的边）。
4. 运行工作站 64 线程差分计算与往返校验：
   ```sh
   python3 scripts/build_ota_delta_catalog.py --threads 64
   ```
   若同步更新了 `SurfaceAdvancedControl.apk`，额外传入 `--standalone-apk <path>`。
5. 将新生成的 `surface-pro-x-6.18-hybrid-hpatch-*.tar.gz`、`SHA256SUMS`（及如有更新的 `SurfaceAdvancedControl-*.apk`）上传至 Release `ota-delta-store`（注意勿上传 `.idsig`，且确保 Release 为正式发布状态而非 Draft）。
6. 仅暂存并提交 `ota-delta/` 与对应代码改动，推送至 `main`。

### 2.2 小版本 / 补丁发布（`1.x.y`，`y > 0`，`super` 未变）
1. 无需重新发布 3.5 GiB 整盘镜像或 3.2 GiB `ota-full`；只需构建更新后的 `ota-esp-<version>.tar.gz`（包含新 `Image`、`initramfs.cpio.gz` 等，确保 `bin/hpatchz` 已集成）。
2. 在 `scripts/build_ota_delta_catalog.py` 的 `VERSIONS_META` 中新增版本记录，并在 `DELTA_EDGES` 添加相邻边与同大版本直达边。
3. 运行 `python3 scripts/build_ota_delta_catalog.py --threads 64`，脚本自动生成极简 HDiffPatch 差分包（通常数 MB～数十 MB）、执行宿主机 `hpatchz -s-64m` 逐字节校验、刷新 `ota-delta/ota-index.json` 并用 RSA-4096 私钥重签 `ota-index.json.sig`。
4. 仅将新增差分包与更新后的 `SHA256SUMS` 上传至 Release `ota-delta-store`（使用 `--clobber` 更新 `SHA256SUMS`）。
5. 仅提交 `ota-delta/`（及本次代码改动）并推送至 `main`；用户即可在「高级设置 → 系统更新」直接在线检测并下载更新。

### 2.3 发布前核对清单
- 单测回归：`python3 -m unittest tests/test_ota_system.py tests/test_advanced_control.py tests/test_ota_delta_online.py` 全部通过。
- 在线索引解析：用宿主机 `javac`/`java` 运行 `OnlineOtaCatalog` 对真实 `ota-delta/ota-index.json` 核验所有历史版本在 `bridge v1` 与 `bridge v2 + hpatchz` 下的解析结果。
- 线上状态：`gh release view ota-delta-store --json isDraft` 确认 `isDraft=false`，全部资产状态为 `uploaded` 且字节数与 `ota-index.json` 一致；对 `raw.githubusercontent.com/.../ota-delta/ota-index.json` 与新上传资产发起 HTTP 检查确认 `200`/`206`（避免 Draft 或 CDN 负缓存）。
- 若涉及 `SurfaceAdvancedControl.apk` 独立升级：按 `AGENTS.md` 约定递增 `versionCode`/`versionName`，并用 `apksigner verify --print-certs` 确认签名证书 SHA-256 与内置版一致。

### 2.4 密钥与私钥备份约定
- `private/ota-signing/ota-rsa-{private,public}.pem` 与全部应用 `.keystore`/`.jks` 仅保存在 Git 忽略的 `private/` 中，严禁提交到仓库。
- 全部密钥对已私有备份至 Google Drive `surface_pro_x_gbos_private_keys`（仅 owner 可访问）与百度网盘 `/surface_pro_x_gbos_private_keys`（无外链分享）；新增或轮换密钥后须同步更新两处私有备份。

---

## 3. 关键构建提示

- `--boot-gnu-efi` 须指向兼容修订 `aeee48d838d40e8ef787748d5dc066ea2fb99dbe`，避免旧 `gnu-efi` 触发 PE32+ shim 魔数报错。
- 保持 Turnip 运行库干净（`vulkan.freedreno.so`、`libdrm.so`），并传入签名密钥与完整相机/传感器输入目录。
- 制作内置 `hpatchz` 的完整镜像前，确认 `out/hdiffpatch-bin/aarch64/hpatchz`（或 `SPX_HPATCHZ_ARM64` 环境变量）为静态 ARM64 ELF。
