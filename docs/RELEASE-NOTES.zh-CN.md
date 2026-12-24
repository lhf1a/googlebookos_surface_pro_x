# 更新日志

预编译磁盘镜像（`*.img.gz`）、跨底包增量 OTA 包（`*-ota-super-delta-*.tar.gz`）、ESP OTA 升级包（`*-ota-esp-*.tar.gz`）与 `SHA256SUMS` 发布于 [GitHub Releases](https://github.com/lhf1a/googlebookos_surface_pro_x/releases)、[Google Drive](https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr) 与 [百度网盘](https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw)。

---

## v1.1.1 (2026-12-24)

- **修复 `v0.9.9`–`v1.0.5` 内置盘安装用户升级报 `super_partition_too_small`（`scripts/disk_image.py`、`scripts/build_ota_package.py`、`probe/ota/spx-internal-install`）**：
  - 根因：USB LiveCD「安装到内置硬盘」（`spx-internal-install`）此前按 `/etc/sq2-ssd-partitions` 中记录的紧缩载荷下界（`286.R2` / `v0.9.9`–`v1.0.5` 为 `3,460 MiB`）创建新盘 `super` 分区，未保留源盘 `4,096 MiB` 容量；而 `v1.1.0`（`301.R2`）按 `1 MiB` 对齐切片后 `super` 变为 `3,462 MiB`（多 2 MiB），导致 `super-delta` 与 `ota-full` 均报 `super_partition_too_small`。
  - 修复：将 `super` 内 `_a` EROFS 切片对齐改为 `4 KiB`（首个切片仍从 `1 MiB` 起，总大小按 `1 MiB` 向上取整），使 `301.R2` 紧缩 `super` 降至 **`3,460 MiB`（`3,628,072,960 B`）**，受影响的存量 `3,460 MiB` 用户无需重划分区或清数据即可直接升级。同时修复 `spx-internal-install`，保留源盘完整 `super` 容量（且对 `>= 1 GiB` 镜像保证至少 `4,096 MiB` 预留空间）。
  - `build_ota_package.py` 的 `super-delta` 现在同时输出 `1 MiB` 与 `4 KiB` 对齐的源切片候选偏移，并优先读取构建清单中的 `super_payload_bytes`，保证 `ota-full` 与 `ota-super-delta` 大小与 `super_sha256` 严格一致。
- **触控、SPI-HID 与输入响应优化（`ddaa52c`）**：合入 `spi-hid` RT 泵与 `read_approval` 缓存补丁（`0023`）、`19.2 MHz` TCXO DT 调整、`spx-event-wait` 为 `iptsd` 与 SPI 工作线程启用 `SCHED_FIFO` 优先级 1 + `uclamp.min=384`、`-O3` LTO 构建 `iptsd` 与校准工具、距离自适应 EMA 平滑、噪声/误触算法改进、`IPTSD_Virtual_*.idc` 映射及 SurfaceFlinger 触控时长调优。
- **修复 SQ1 机型芯片型号显示（`probe/test2/apply-device-info`）**：改为从 `/proc/device-tree/model` 动态识别 `Microsoft SQ1` / `Microsoft SQ2`，不再在 SQ1 上硬编码显示 `Microsoft SQ2`。
- **OTA UI 与 Windows ADB 脚本修复（`SurfaceAdvancedControl` `v10 / 2.8`、`tools/Upgrade-GooglebookViaAdb.ps1`）**：修复 `SystemUpdateActivity` 对 `super-delta` 基线不匹配时的误报与按钮未拦截问题，补充 `insufficient_data_space` / `unsupported_super_delta_runtime` 中英文提示；在 Windows `Upgrade-GooglebookViaAdb.ps1` 中补齐 `SUPER_MODE=delta` 解析、刷写 ESP 前源切片 SHA-256 校验及 `/data` 空间计算公式。
- **选包与升级说明**：
  - **`v0.9.9`–`v1.0.5`**（`286.R2`，含 `3,460 MiB` 内置盘安装用户）：请选择 **`surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.1.tar.gz`** 或 **`surface-pro-x-6.18-hybrid-ota-full-v1.1.1.tar.gz`** 并选择**保留用户数据**。
  - **`v1.1.0`** 或更早版本（`273.R1` / `v0.7.0`）：请选择 **`surface-pro-x-6.18-hybrid-ota-full-v1.1.1.tar.gz`** 并选择**保留用户数据**（因 `v1.1.1` 将 `301.R2` `super` 改为 `4 KiB` 紧排，`ota-esp-v1.1.1` 仅适用于已处于 `v1.1.1` 的设备）。
- **验证范围说明**：全部主机单元测试、`spx_ssc_test`（ASan/UBSan）、隐私与签名审计、以及全路径模拟保留数据升级均已通过（含用真实 `v1.0.5` OTA 运行时在 `3,460 MiB` `286.R2` `super` 上模拟 `ota-super-delta`、`ota-full` 与 `generic.img.gz` 零尾校验，以及 `v1.1.0 → v1.1.1` `ota-full` 升级）。已在实机 Surface Pro X SQ1（`poipu`）上完成 `v1.1.0 → v1.1.1`（`ota-full` 保留数据，总耗时约 10 分钟）冷启验证，确认 `ro.soc.model=Microsoft SQ1`、6 个 `4 KiB` 对齐 loop 切片、`SurfaceAdvancedControl 10 / 2.8`、`super_bytes=4294967296`、`last_status=OK`、`surfaceflinger`/`sq2-radio`/`iptsd` 正常及 `ota-esp-v1.1.1` 预检兼容。存量 `3,460 MiB` 物理机（`v0.9.9`–`v1.0.5`）的实机验证仍待社区反馈。
- **离线升级重要提示**：`ota-full` / `ota-super-delta` 离线刷写 + 首次开机缓存重建**总耗时约 10 分钟**。在没有屏幕 OTA 进度提示的旧版本上，期间可能长时间黑屏或静止无提示——**请务必接通电源耐心等待，切勿强制断电或长按关机**。

---

## v1.1.0 (2026-12-22)

- **上游底包更新**：Android 17 系统底包升级至 `CL3B.260622.301.R2 / 17068098`（安全补丁 `2026-12-01`），紧缩 `super` 为 `3,462 MiB`，继续兼容存量 5 分区与 39 分区布局；新增从 `286.R2`（`v1.0.0`–`v1.0.5`）直接升级的 `super-delta` 增量 OTA 包。
- **图形与显示性能优化**：系统、UI 与常规应用默认 Vulkan 后端切换为 QCOM（模拟器等仍保留 Turnip），HWUI 与 RenderEngine 启用 SkiaVK；新增 DPU 6 层 RGB 硬件合成与 VSync 去重以减轻 SurfaceFlinger GPU 合成开销；修复 Adreno 680/690 UBWC HBB 参数配置；同步 `sq2-game-opt` 策略至 `v1.0.2`。
- **调度、响应与休眠功耗优化**：接入 SQ2 专用 `powerhint` 与 `task_profiles`（交互提频与核组绑定）；降低唤醒期 USB 轮询开销、在系统就绪后再启用 USB 自动挂起，避免干扰触控与外设初始化；优化休眠功耗与唤醒稳定性。
- **传感器与 SLPI 稳定性修复**：重构传感器 SubHAL 的 SSC 配置确认与断流重建机制，新增 `rpcd` 异常退出监控及核心电源岛保护；加入 `glink` 断联快速中止与 `remoteproc` 崩溃子设备清理补丁，消除启动期 SLPI 崩溃与传感器失灵。
- **离线 OTA 终端进度与内置应用更新**：离线 OTA 升级阶段新增 `/dev/console` 分步状态与实时进度条；8 个内置应用及资源覆盖包沿用原有证书递增 `versionCode`。
- **实测范围说明**：综合构建已在单台 Surface Pro X SQ2 上实测冷启、4 路传感器、触控、eDP 2880x1920@60Hz 显示与连续 5 轮 `s2idle` 休眠唤醒（`5/5` 通过，含息屏约 6.5 分钟电源键唤醒，零 GDSC/显示/SLPI 报错）；发布包在主机端完成隐私、签名与全路径保留数据 OTA 模拟验收。SQ1 机型与整夜长时待机仍待进一步实测。

---

## v1.0.5 (2026-12-16)

- GNSS 改在已有外设等待结束后、原生 eSIM 服务之前部署。GPS 能力由系统实际声明决定，不强制标记支持。前后彩色摄像头共用 CCI 的机器会缩短该控制器的空闲等待，修复后摄切换前摄时的复位超时。
- LTE 机型支持 Android 原生 eSIM 管理。实体 SIM 与 eSIM 共用一个逻辑卡槽，不能同时启用。保留原有启动信任状态，修正保留数据升级后原密码可能无法解锁的问题。
- 8 个内置应用及资源覆盖包递增版本号。人脸资源覆盖包沿用高级设置固定签名。升级前备份重要数据，按系统底包匹配情况选择一种 OTA，不要将整盘写入作为保留数据升级。
- 这些修复已在一台 SPX 上分阶段验证；不代表全机型、实际卫星定位、运营商套餐激活或长期功耗验收。

---

## v1.0.3-pre2 (2026-12-12) *（预发布版 — 仅推荐无 LTE / Wi-Fi 版 Surface Pro X 更新）*

> **适用范围提示**：本预发布版**仅推荐无 LTE 的纯 Wi-Fi 版 Surface Pro X（Model 2010 / `Surface_Pro_X_2010`）**测试更新；**已在 `v1.0.2` 正常运行的 LTE 机型无需升级**。

- **修复无 LTE Model 2010 正常启动 Wi-Fi 初始化竞态（`probe/test2/spx-peripheral-boot`、`scripts/disk_image.py`）**：
  - 在 `v1.0.3-pre1` 中，`exec native-handoff /newroot` 前仅设置了 `8s` 的 `/run/spx-rmtfs-ready` 屏障；在 SQ1 / Model 2010 正常启动时，`wifi-services` + `rmtfs` + `ath10k_snoc` 尚未就绪即触发根挂载覆盖，导致 `rmtfs` 的 `libudev` 断言崩溃并引发 MPSS 致命错误及缺失 `wlan0`（而 `rescue -> start-android` 下 Wi-Fi 正常）。
  - 保持外设初始化与存储/GPU/staging 在 `spx-peripheral-boot` 中并行执行，并在 `wifi-services` 后确认 `pidof rmtfs` 与 `/sys/class/net/wlan0/phy80211` 就绪（最长 `20s`；若 MPSS/`rmtfs` 缺失或跳过 Wi-Fi 则立即快速退出），在 `exec native-handoff /newroot` 前等待 `/run/spx-peripheral-wifi-done`（上限 `35s`，Rescue 模式或无 MPSS 时 `0s` 跳过）。
- **修复 Windows 同盘双启动安装脚本写入报错（`tools/Install-GooglebookDualBoot.ps1`，`03bc36f`）**：
  - 改为先校验未分配空间并向 `\\.\PhysicalDriveN` 顺序写入全部分区，再原子提交 GPT 分区表，规避 Windows 11 ARM64 新建非 Windows GPT 分区后报 `The device is not ready.`（`ERROR_NOT_READY`），并在 `OpenDevice` 中增加瞬态 PnP 重试。
- **验证说明**：社区已在 **Surface Pro X SQ1 纯 Wi-Fi 版（Model 2010）** 实机确认 `v1.0.3-pre1` 可正常进桌面，且在切入 Android 前等待 `rmtfs` + `wlan0/phy80211` 就绪后正常开机 Wi-Fi 自动恢复并连网（约 21 秒）；全部主机单元测试（`33/33`）通过。

---

## v1.0.3-pre1 (2026-12-11) *（预发布版 — 仅推荐无 LTE / Wi-Fi 版 Surface Pro X 更新）*

> **适用范围提示**：本预发布版**仅推荐无 LTE 的纯 Wi-Fi 版 Surface Pro X（Model 2010 / `Surface_Pro_X_2010`）**或遭遇 `v1.0.2` 早期启动卡死的设备测试更新；**已在 `v1.0.2` 正常运行的 LTE 机型无需升级**。

- **兼容 Surface Pro X 纯 Wi-Fi 版（Model 2010 / `8180_CAS`）无 Modem MPSS 固件（`scripts/prepare-spx-wifi-mpss-fw.py`、`scripts/prepare-spx-wifi-mpss-efi.py`、`probe/virtualization/el2-rmtfs-start`、`probe/lte/lte-unit-guard`、`probe/lte/lte-framework-boot`、`probe/lte/radio-stage`、`probe/virtualization/spx-model-select.c`）**：
  - 在通用单镜像中并列打包微软官方 `8180_CAS` 无 Modem MPSS 固件（`qcmpss8180_nm.mbn`，`48 MiB` ELF 载荷跨度）至 `firmware/qcom/msft/surface/pro-x-cas/qcmpss8180.mbn`。
  - 在 UEFI `qebspilaa64.efi` 中加入带校验和验证的 SMBIOS Type 1 SKU 识别（`spx_guid_eq` + `spx_is_wifi_only_sku`）：检测到 `Surface_Pro_X_2010` 时自动路由至 `pro-x-cas/qcmpss8180.mbn`（`0x3000000`），SQ1/SQ2 LTE 机型维持原路径不变；同时在 `Surface_Pro_X_2010` 或 `*_nm.mbn` / `*/pro-x-cas/*` 下自动跳过 LTE FSG 采集与蜂窝服务拉起，并放行 `el2-rmtfs-start` 对 `qcmpss8180_nm.mbn` 的校验。
  - 改造 `qebspilaa64.efi` 为逐节点独立发布 `microsoft,el2-preboot-status`，仅对实际成功的 DSP 置位 `microsoft,el2-preboot-complete = 1`，任一可选外围 DSP 失败不再触发 UEFI 硬重启循环或连累其他正常 DSP。
- **非阻塞外设启动顺序与 Rescue 模式隔离加固（`probe/test2/spx-peripheral-boot`、`probe/test2/sq2-wifi-driver.c`、`probe/sensors/spx-sensors-{boot,stage}`、`probe/rescue/spx-rescue-{net,handoff}`、`scripts/disk_image.py`）**：
  - 将不影响进桌面的外设初始化（`cpu-frequency-start`、SPI-HID/电池/充电/RTC 模块与 `hwclock`、`touch-services`、`spx-sensors-boot` 以及并行 `wifi-services` + `ath10k_snoc`）统一迁入磁盘发现后的异步幂等脚本 `/bin/spx-peripheral-boot`，磁盘/Rescue shell 前仅同步加载 Type Cover 键盘；为 `spx-camera-boot` 增加 `10s` 上限、`spx-typec-early` 改为非致命，并在 `exec native-handoff /newroot` 前加入最长 `8s` 的非致命 `/run/spx-rmtfs-ready` 屏障（确保 `rmtfs` 在根覆盖前完成 `libudev` 初始化，同时绝不阻塞 Rescue 模式或桌面启动）。
  - 在 Android `WifiService` 工作线程的 `sq2-wifi-driver.c` 中加入最长 `15s` 的 `wait_for_wifi_driver()` 等待以消除异步 `ath10k_snoc` 探测期的冷启 `ENODEV` 竞态，并提供诊断期禁用 Wi-Fi 开关（`spx.nowifi=1`、`/media/esp/SPX-NO-WIFI-INIT`、`/media/esp/SPX-RESCUE-NOWIFI`、`sq2.rescue_nowifi=1`）。
- **实测范围说明**：已在 **SQ2 LTE（`Surface_Pro_X_H_1876`）** 完成实机验证：冷启动、4 个 UEFI 预启动 DSP（`adsp` / `cdsp` / `modem` / `slpi` 全部 `attached` 且 `microsoft,el2-preboot-complete = 1`）、`rmtfs` + Wi-Fi + LTE（`rmnet_data0`）、触屏（`iptsd`）、传感器（`spx-sensor-rpcd`）、摄像头、Type-C、CPU 调频及 `s2idle` `pm_test=devices` 挂起/唤醒（`success=1 fail=0`，用户态冻结 `0.086s`）；全部 93 项主机单元测试（含 ASan/UBSan C 测试）通过。**无 LTE 纯 Wi-Fi 版（`Surface_Pro_X_2010`）与 SQ1 实机尚待社区测试验证。**

---

## v1.0.2 (2026-12-09)

- **修复部分机型内置 eDP HPD 超时闪屏/黑屏并加固链路判定（`0020-spx-edp-2.7g-and-panel-timing.patch`、`scripts/prepare-spx-edp-dtb.py`、`patches/spx-dp-s2idle.patch`）**：
  - 在 SQ2（`android-el2.dtb`）与 SQ1（`android-sq1.dtb`）正常及救援 DTB 的 `aux-bus/panel` 节点加入 `no-hpd;`（配合既有 `hpd-absent-delay-ms = <200>;` 与 `link-frequencies = /bits/ 64 <2700000000>;`）。彻底解决部分 Surface Pro X 机器在 Linux `panel-edp` 探测阶段因 HPD 引脚保持低电平触发 `Prepare timeout after 5 tries (-110)`，进而连续开关面板供电 5 次导致闪屏后断电黑屏、`No display modes` 及 DPU `vblank timeout` 的故障。
  - 在 `drivers/gpu/drm/msm/dp/dp_aux.c`（同步覆盖 `kernel` 与 `external/edp-618` 双树）的 `msm_dp_aux_is_link_connected()` 中对 `aux->is_edp` 直接视为已连接，避免内置屏在 HPD=0 时跳过 AUX reset 或提前中止链路训练重试。
- **为 Rescue 模式与 `wifi-tui` 新增内置静态 ARM64 SFTP v3 服务端（`probe/rescue/spx-sftp-server.c`、`probe/rescue/spx-wifi-tui.c`、`scripts/full_image_rescue.py`）**：
  - 新增零外部依赖的静态 ARM64 SFTP v3 服务端并打包至 initramfs 的 `/usr/libexec/sftp-server`，完整支持常规文件/目录/软链接/属性操作及 OpenSSH 扩展（`posix-rename`、`hardlink`、`fsync`、`statvfs`/`fstatvfs`、`limits`），使 Dropbear SSH 在 Rescue 模式（以及正常开机启用 SSH 时）开箱支持 SFTP 客户端与现代默认 SFTP 模式的 `scp`。
  - 更新 `wifi-tui`（`spx-wifi-tui`）、`spx-rescue-ssh` 与 `spx-rescue-session`，自动检测 `/usr/libexec/sftp-server` 并展示 `SSH/SFTP` 连接提示与就绪状态（`sftp=ready`）。
- **修复 SQ2 扬声器播放断流并启用仅限扬声器的动态压缩（`scripts/prepare-sq2-primary-audio.py`、`probe/audio/DefaultDynamics.java`、`probe/audio/spx-speaker-dynamics.rc`）**：
  - 将物理主播放通路切换至同步 ALSA start/transfer 路径，消除缓冲定时器轻微延迟导致的 480-frame 静音丢帧与 ALSA underrun（保持麦克风采集时序不变）。
  - 仅为独占路由至内置扬声器的音频会话启用 Android `DynamicsProcessing` 动态压缩（让位给显式均衡器、保持 AudioFlinger 混音音量控制权避免重建音效时音量突跳、维持 RX7/RX8 `0 dB` 硬件增益）。
- **为 AppCast 启用跨屏显示兼容模式覆写（`probe/test2/spx-display-compat-boot`）**：
  - 在非救援模式下为已安装的 `com.google.ambient.streaming` 每套 userdata 一次性启用 Android 17 的 `OVERRIDE_ENABLE_DISPLAY_COMPAT_MODE`（`552173546`，尊重用户后续手动重置），避免在 `300dpi` 内置屏与不同逻辑密度的外接屏间拖动 `AppCastActivity` 时因 Activity 重建而断开投屏流。
- **实测范围与升级说明**：已在 **SQ2** 实机验证带 `no-hpd` 的新版 DTB 启动（`226 ms` 一次识别 `LGD LP129WT112684 (0x0555)`、`2880x1920@60Hz`、`rate = 270000`、`bw_code = 10`、零 `Prepare timeout`/`vblank timeout`）与多次息屏/亮屏切换、Dropbear `sftp` 与默认 SFTP 模式 `scp`（`26.5 MB/s` 字节校验一致）及 `wifi-tui --status`（`sftp=ready`）、10 分 15 秒零 underrun 同步扬声器播放与 `<0.02 dB` 音效重建音量稳定度，以及双屏（`300dpi <-> 223dpi`）AppCast 跨屏拖动；主机端 `qemu-aarch64` + OpenSSH `sftp -D` 端到端测试及全部单元测试通过（SQ1 复测与整夜长时待机仍待后续观察）。本版本 ESP OTA 升级包（`*-ota-esp-v1.0.2.tar.gz`）适用于 `v1.0.0` / `v1.0.1`（`286.R2` `super`）；`v1.0.0` 之前历史版本请使用完整镜像（`*-generic-v1.0.2.img.gz`）全量升级。

---

## v1.0.1 (2026-12-02)

- **锁定内置 eDP 2.7 Gbps 链路速率与放宽 LGD0555 面板时序（`0020-spx-edp-2.7g-and-panel-timing.patch`、`scripts/prepare-spx-edp-dtb.py`）**：为 SQ2（`android-el2.dtb`）与 SQ1（`android-sq1.dtb`）DTB 的 `mdss_edp`（`port@1/endpoint`）写入 `link-frequencies = /bits/ 64 <2700000000>`，将内置屏链路锁定在 4-lane HBR 2.7 Gbps（满足 `2880x1920@60Hz` 24bpp、`355.5 MHz` 像素时钟所需 `8.532 Gbps <= 8.64 Gbps`），为 `edp_panel` 增加兜底 `hpd-absent-delay-ms = <200>`，并将 `drivers/gpu/drm/panel/panel-edp.c` 中 `LGD 0x0555`（`LP129WT112684`）延时由 `delay_200_500_e50` 放宽为 `delay_200_500_e200_d200`，以规避部分机器在 HBR2 5.4 Gbps 下链路训练闪屏/黑屏问题。
- **彻底屏蔽首次启动向导与登录壳、修复 USB LiveCD 首启桥接权限与触摸校准弹窗**：
  - 在 `probe/test2/apply-single-user` 中于 Android `init` 启动前使用只读空目录 bind-mount 屏蔽 `product/priv-app/SetupWizard*`、`system_ext/priv-app/SetupWizard*` 与 `system_ext/priv-app/Login`（并写入 `ro.setupwizard.mode=DISABLED`、`setupwizard.feature.baseline_setupwizard_enabled=false`），在不改动 `super` 分区的前提下彻底消除向导与登录壳扫描、闪烁和抢占 HOME；`surface-first-boot` 仅负责置位 `device_provisioned=1` / `user_setup_complete=1` 并发布 `/run/spx-first-boot-ready`。
  - 移除 `power-input-boot`、`spx-advanced-control-boot`、`spx-ota-boot`、`touch-calibration-boot` 的 120s/240s 硬超时退出（并加固恢复钩子、将 `BridgeClient`/`OtaClient` 首屏握手放宽至 8s + 自动重试），彻底修复慢速 USB LiveCD 首次启动后「高级设置」与「系统更新 / 安装到内置硬盘」提示桥接未就绪（无权限）的问题。
  - 将 `SurfaceTouchCalibration.apk` 预装至 `/vendor/app/SurfaceTouchCalibration/`（免去 USB 首启高负载下的运行时 `pm install`），并让 `touch-calibration-boot` 显式等待 `/run/spx-first-boot-ready` 与 provisioned 就绪后再带重试拉起全屏校准窗口。
- **移除冗余的 `<12 GiB` 6 GiB 磁盘 `swapfile`（`probe/test2/surface-swap-boot`）**：Android 17 `mmd` 已原生提供 150% `zram0`（`lz4` + 重压缩）及 8 GiB NVMe 回写文件（`ro.config.ram_based_swap=true`）。移除 `<12 GiB` 内存创建与挂载 6 GiB `/data/.surface-swap/swapfile` 的逻辑（消除 8 GB 机型 SSD swapfile 优先级高于 `zram0` 与首启写盘耗时），保留 `grow-image-userdata` 并安全回收存量 8 GB 设备遗留的旧 6 GiB `swapfile`。
- **实测范围与升级说明**：已完成 **SQ1** 与 **SQ2** 双机 eDP 2.7 Gbps（`rate = 270000`、`bw_code = 10`、`lclk = 270000000`、0 DRM/AUX/GDSC/MMCX 报错）与 `s2idle` 休眠唤醒实测（SQ1 完成息屏/亮屏重训与 `pm_test=platform`；SQ2 完成约 4.5 分钟真实 `s2idle` 电源键一键唤醒 `success=1 fail=0`），并完成 **USB LiveCD 全新首启实测**（无向导/登录壳直进桌面、自动弹出触摸校准、高级设置桥接权限正常；整夜长时待机仍待后续观察）。本版本 ESP OTA 升级包（`*-ota-esp-v1.0.1.tar.gz`）仅面向 `v1.0.0`（`286.R2` `super`）；`v1.0.0` 之前历史版本请直接使用完整镜像（`*-generic-v1.0.1.img.gz`）全量升级。

---

## v1.0.0 (2026-11-27)

- **修复 SC8180X `mmcx` `s2idle` 唤醒黑屏问题（`0019-pmdomain-qcom-rpmhpd-skip-retention-mmcx.patch`）**：为 `drivers/pmdomain/qcom/rpmhpd.c` 中的 `mmcx` 与 `mmcx_ao` 启用 `.skip_retention_level = true`，使 `rpmhpd_update_level_mapping()` 将 `enable_corner` 对齐到 `cmd-db` 的硬件 `mmcx.mol = 0x40 (LOW_SVS)`（同时保留空闲时彻底掉电至 `corner = 0`）。彻底解决无外接 DP 时显示、Venus（5 秒自动释放）与相机同时 runtime-suspend 后，下次唤醒因向 `mmcx` 投出低于 `mmcx.mol` 的 `RETENTION (0x10)` 导致全部 7 个 MMCX GDSC 超时（`status stuck at 'off'`）、`ae00000.display-subsystem` 被永久置为 `runtime_status = error` 及唤醒黑屏/SystemUI ANR 的故障。
- **实机验证与文档清理**：通过源码重编配套 ESP OTA 包在 SQ2 无外接 DP 条件下实测连续 3 轮 `s2idle` 唤醒通过（`mmcx` 下电 12 次 / 85.6 秒，`mdss_gdsc` 下电 10 次 / 69.0 秒，0 GDSC/显示/HWC 报错；SQ1 复测与整夜长时待机仍待观察）；同步清理 [TODO.zh-CN.md](TODO.zh-CN.md) 中已过时的历史条目并修复 `tests/test_development_portability_policy.py` 以匹配双语文档结构。

---

## v0.9.10 (2026-11-25) *（面向 `v0.9.9` / `286.R2` 的 ESP 在线修复包）*

- **修复触摸校准静置检测倒计时卡住与归零后“服务无响应”**：为静态 ARM64 事件工具 `spx-event-wait`（`probe/test2/spx-event-wait.c`）新增多目录 `inotify` 监听（`--inotify-extra DIR`，兼容旧二进制回退），并更新 `touch-calibration-boot`：在 `noise-learn`/`noise-retest`/`noise-slide`/`tap-begin` 等请求回复 `OK` **前**立即同步发布 `noise-status`/`tap-status`，学习期间同时监听 `$files/request` 与 `/run/iptsd-noise/{status,tap-status}`（毫秒级响应，平时空闲仍保持 20 秒零轮询休眠）。彻底消除静置检测前 ~17–20 秒倒计时不动（跳至 28s 开始）及归零后因 20 秒睡眠错过 60 秒超时阈值的问题。
- **修复旧 5 分区（`3,481 MiB`）设备全量包升级兼容与全量更新 `dalvik-cache` 刷新**：为 `spx-ota-tool`、`spx-ota-stage`、`spx-ota-boot` 及双端 PC ADB 升级脚本（`tools/upgrade-googlebook-via-adb.{sh,ps1}`）新增 `inspect-super-used` 只读扫描与 `extract-stream` 尾部全零校验裁剪，允许有效载荷为 `3,460 MiB`、GPT 预留 `4,096 MiB`（尾部全 `0x00`）的全量镜像直接原地无损升级旧 `3,481 MiB` 5 分区设备（已在 SQ1 `3,481 MiB` 实机保留 `/data` 升级验收通过）；同步修复全量/manifest 刷写 `super` 时未清空完整 ART `dalvik-cache` 的问题、`build_ota_package.py --mode full` 紧凑裁剪尾部零填充，并将 ADB 脚本 ESP 备份门槛由 `350 MiB` 提升至 `650 MiB` 以避免 1 GiB ESP 原子复制空间不足。

---

## v0.9.9 (2026-11-24)

- **升级 Android 17 `mica 16833189`（`CL3B.260622.286.R2`）基线与 `SPXDLT01` 跨底包增量 OTA**：将 Android 17 底包由 `16471258`（`273.R1`）升级至 `16833189`（`286.R2`，安全补丁 `2026-11-01`，并继承蓝牙 HFP 软件数据通路与 A2DP offload 修复）。裁剪 `vendor` 时仅剔除 Dell 专用 `/vendor/etc/recovery/ota_recovery.img`（`119.42 MiB`）并无损保留全部原版 EROFS `uid/gid/mode` 与 SELinux/capability xattrs，使紧凑 `super`（`3,460 MiB`）可在既有 5 分区 `3,481 MiB` 与 39 分区 `12 GiB` 设备上不重分区、不清空数据原地升级，新 5 分区整盘镜像同步将 GPT `super` 预留提升至 `4,096 MiB`。新增零依赖 C11 `SPXDLT01` 4 KiB 块级增量引擎、`spx-ota-stage` 单次解包与同哈希跳过优化、全量 SHA-256 回读校验及非 Dell 硬件 `ota_recovery_updater.rc` 禁用（已在 SQ1 与 SQ2 两套实机完成端到端升级验证）。
- **SC8180X CPU EAS、PowerHint 调优与事件驱动去轮询**：向 SQ1/SQ2 设备树注入 SC8180X 动态功耗系数（小核 `140` / 大核 `440`）激活 Linux EAS 能量感知调度（`sched_energy_aware=1`），调优 `powerhint.sq2.json`，新增静态 ARM64 `spx-event-wait`（inotify/sysfs/uevent）全面替换输入/USB/触控/OTA/高级设置守护进程的定时轮询，并为 `sq2-game-opt` 加入自适应空闲退避与 64 槽位 PID LRU 缓存。
- **GPU、Mesa 与 DPU 性能优化**：合入异步 `msm_gem_close()`（`0001-drm-msm-async-gem-close.patch`）消除 RenderThread 同步等待卡顿、Adreno 680 GPU OPP 峰值 DDR 带宽投票（`0017` + `prepare-spx-gpu-bw-dtb.py`）、Mesa 26.2.4 UBWC/MSAA GMEM/二步式着色器缓存修复、安全 DPU RGB 硬件图层合成（`patches/sm8350-dpu-rgb-overlay.patch`），并启用 SurfaceFlinger 客户端合成缓存（`debug.sf.disable_client_composition_cache=0`）。
- **整机深度空闲功耗优化与 `s2idle` 唤醒风暴修复**：为 Venus 增加 5 秒空闲自动挂起（空闲时关闭 `venus_gdsc`/`vcodec0_gdsc`/`vcodec1_gdsc` 与 `videocc` 时钟），新增未使用 UFS GDSC 断电（`0018`）、NVMe APST（`25ms`）、USB Host 运行时挂起及 SLPI 传感器批处理；移除 `power-input-boot` 强制开启 `surface_aggregator` `wakeup=enabled` 的旧逻辑，消除 `0.43s` 周期 `s2idle` 频繁唤醒风暴（SQ2 实测连续无中断休眠 23 分 52 秒、0 次 BAT1 异常唤醒）。
- **首次触控校准一键跳过与关机/唤醒稳健性修复**：首次开机触控校准向导（`org.surface.touchcalibration.unified` v2/1.1）支持屏幕正常用户一键跳过并二次确认关闭防误触补丁，**高级设置**（`org.surface.advancedcontrol` v6/2.4）同步展示已停用状态及随时重开入口；修复关机外接 DP EDID 释放后使用竞争（`edid_lock` + 关机 HPD 保护）、`spx-tcs3430` 环境光传感器关机 `-ESHUTDOWN` 保护及 `spi-hid` 短休眠后触控自愈重试。

---

## v0.9.3 (2026-11-24)

- **GNSS / GPS XTRA3 PSDS 注入与 5 星座定位收敛修复**：新增 QMI LOC `0x00A7` XTRA3 PSDS 分片注入（`xtra3grcej.bin`，结合 `0x0038` UTC 注入与 `0x0037` 168 小时有效性校验）及 `/system/etc/gps_debug.conf` 高通 XTRA3 服务器挂载；补全 5 星座映射（GPS、GLONASS、Galileo、北斗 `system=6`、QZSS `system=7` 及 SBAS/NavIC）与 6 种信号类型，按 `(constellation, svid)` 准确追踪 `USED_IN_FIX`，并将 `IN_PROGRESS` 水平误差门槛收紧至 `<= 500 m` 且 `>= 4` 颗卫星。
- **下口 USB-C 自动角色切换与外接 DP `s2idle` 唤醒修复**：下口 USB-C 默认改为 `auto` 自动模式，新增事件驱动 `spx-lower-usb-watch`、**高级设置** 模式切换（自动 / 主机 / ADB）以及 `spx-typec` 角色串行化、`-ETIMEDOUT` 重试与 KMS 前 QMP mux 同步；通过 `patches/spx-dp-s2idle.patch` 保持链路/像素时钟并延迟 HPD 重训修复外接 DP 休眠唤醒卡顿；补全 `SurfaceDisplaySettings` 中英本地化，并将构建脚本默认并行度调整为 `max(1, nproc - 1)`。
- **SC8180X `s2idle` 防卡死与调度/中断性能优化**：合入 `0013`–`0016` 内核补丁（`mm0` 保活、GCC RPM、UCSI 休眠取消恢复队列、SPMI PDC 唤醒设备树补丁）；启用 `CONFIG_PREEMPT`、`CONFIG_NO_HZ_IDLE`、`CONFIG_HZ_250`、`CONFIG_UCLAMP_TASK`、`CONFIG_CPU_IDLE_GOV_TEO` 与 `CONFIG_QCOM_ICC_BWMON`；新增 `spx-irq-balance-boot` 将高频 GICv3 外设中断均衡分散至小核 `cpu1..cpu3`，并增强 `device_faker` LKM 跨内核 `vermagic` ABI 自动重载。
- **850nm 红外人脸实时预览录入 UI 与多方向解锁**：新增 Settings RRO `face_enrolling` 布局（`org.surface.face.overlay` v2），支持实时红外预览环、双语提示及保存 v3 模板前静默复验；新增基于重力传感器的 `SpxOrientationMonitor` 与多方向回退匹配（单次录入支持横屏 `0°`、音量键朝上竖屏 `270°` 与电源键朝上竖屏 `90°` 解锁），并升级侧边偏航与定向补光下的 NIR 检测、活体与对齐逻辑。
- **AVF 虚拟机宿主 VPN 共享与 OTA 保留数据 APK 缓存刷新**：新增空闲零开销 `NETLINK_ROUTE` 监听器（`spx-avf-vpn-watch`）与通用路由同步脚本（`spx-avf-vpn-reconcile`，支持 BusyBox awk DNS 解析、清理残留 `tc` 卸载并提升回包路由优先级），在 **高级设置** 中按需开关（默认关闭）；消除 `/vendor/app` 与 `/vendor/overlay` 打包时的 `1970-01-01` 时间戳，并在在线/离线保留数据 OTA 后自动清理 `/data/system/package_cache` 与过期 vendor `dalvik-cache`。
- **双语文档完善与仓库精简**：补全 `docs/` 下全部文档的 EN / ZH-CN 双语版本、修正 README 链接，并移除归档的 `reference/` 二进制文件。

---

## v0.9.0 (2026-11-21)

- **OV7251 850nm 红外人脸解锁（Class 2）与霍尔合盖休眠（`SW_LID`）**：新增 `IFace` AIDL V4 HAL（`android.hardware.biometrics.face-service.default`）及红外预览浮层（`spx-face-overlay.apk`），支持正脸录入与锁屏快速匹配；集成 TLMM GPIO 121 硬件霍尔 `SW_LID`（标记为 `Lid Switch` 适配 `touchpad-inhibitor`），联动 Type Cover 状态控制合盖休眠。
- **系统相册视频播放与硬件编码**：修复 `MediaCodec.setOutputSurface()` 因 `libgui.so` 中 `Surface::disconnect()` 清零 `mGenerationNumber` 引发的 `attachBuffer` 失败；合入 Codec2 AIDL V2 Venus 硬件编码服务、Venus OUTPUT 裁剪/NV12 对齐修复及 Gralloc5 `0x10303` 编码 Buffer 用途支持。
- **Wi-Fi 热点（SoftAP）**：实现 `nl80211` SoftAP、STA/AP 并发及 Android 17 Wi-Fi HAL 函数表 ABI。
- **GNSS / GPS（`IGnss` AIDL V4 + `SpxGnssPsds`）**：实现按需通过 `AF_QIPCRTR` 连接的 QMI LOC V4 HAL（空闲零轮询，不影响 `s2idle`），启动定位时自动清除 MPSS MI 引擎锁并过滤粗糙 CELLID 占位结果。
- **摄像头 / ISP / 传感器 / SLPI 加固**：整合 OV7251 850nm 补光、OV13858 翻转与 CAMSS 多 IFE、隐私指示灯计数、`spx-isp` 色温插值 3×3 CCM，以及 `mapper.quest2.so` 双目标同步安装修复；新增 `spx-tcs3430` 1x–64x 自动增益、SLPI LSM6DSO 陀螺仪 / AK0991x 磁力计支持，并通过 `DISABLE_REQ` 停流与复用空闲 QRTR socket 修复 SLPI 崩溃。
- **背光、显示、输入与系统卫生**：改用 0..511 线性 9-bit LPG PWM 表及 `0.006` 最低亮度下限，消除亮度条 21% 以下黑屏；合入 DPU CRTC 待决帧竞态修复、`spi-hid` 冷启鲁棒性、Slim Pen 2（MPP2）阈值、移除供体 OEM Dell/SupportAssist 残留应用及高频日志噪音收敛；内置硬盘安装关机改走标准 `zygote` 关机链路。
- **脚本目录整理**：将刷机、双启动与 PC ADB 升级等用户脚本迁至 [`tools/`](../tools/)，并移除 [`scripts/`](../scripts/) 下 209 个无引用遗留脚本。

---

## v0.8.0 (2026-11-20)

- **USB LiveCD -> 内置 NVMe 安装器**：支持从外置 5 分区 USB 桌面通过 **高级设置 -> 写入内置硬盘** 安装到内置 NVMe SSD（含 SHA-256 校验与独立 UEFI 引导）。
- **完整版高级设置**：新增 **触控**（停用触控、防误触开关、校准导入导出、无感迁移）、**调试**（LAN/VM IP 显示、网络 ADB `5555` + 下口桥接、initramfs Dropbear SSH `22` 及 `ssh-copy-id` `/root/.ssh` 持久化）、**系统更新** 与 **写入内置硬盘**。
- **设备端 OTA 与 PC ADB 一键升级**：新增 `SystemUpdateActivity`、`/bin/spx-ota-tool` 与双端升级脚本，默认保留 `/data`、校准与双系统 `grub.cfg`。
- **GRUB 救援模式、KernelSU 与 Type-C DP 4K@60Hz `s2idle`**：救援模式内置端口 `22` SSH、USB 有线网卡与 `/bin/spx-wifi-tui`；更新 KernelSU-Next `v3.4.2` + ZygiskNext `1.5.3` 与 `poipu` 标识；支持 DP 1.4 HBR3 `4K@60Hz` 与多次 `s2idle` 休眠唤醒恢复。

---

## v0.7.5 (2026-11-19)

- **高级设置（初版）**：Material You 风格应用支持系统/分应用 Vulkan 路由（保护系统与 `systemui` 留在 Mesa）及动态枚举/持久化 CPU 调度策略。
- **精简 5 分区布局与 Windows 同盘双启动**：整盘压缩至 8 GiB 5 分区 GPT（首次启动自动扩容 `userdata`），新增 Windows 同盘双启动脚本。
- **全应用 `VM_BIND` 与多媒体/引导修复**：面向全普通应用 UID 默认开启 QCOM `VM_BIND` + 缓存提交；修复 OMX 低延迟控制、48 kHz 扬声器缓冲节奏及通用便携启动/触控向导。

---

## v0.7.0 (2026-11-17)

- 基于 Android 17 `mica 16471258` + Linux `6.18.60` 构建 SQ1 / SQ2 统一 Hybrid 预览版，默认集成双 Type-C DP 输出、原生多屏设置磁贴与下口有线 USB ADB。
