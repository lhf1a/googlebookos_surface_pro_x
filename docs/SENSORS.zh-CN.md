# Surface 自动亮度与自动旋转

共同组件指纹记录在 `configs/sensors-baseline.json`。SLPI 闭源固件、型号配置和默认光学校准可在 SQ1/SQ2 设备间共用，无需逐机提取。

## 默认构建

`build.py full-image` 必须提供传感器输入（默认 `PRIVATE_ROOT/sensors`，或通过 `--sensor-inputs` 指定）。总流程见 [STANDARD-BUILD](STANDARD-BUILD.zh-CN.md)。

```sh
python3 scripts/build.py full-image --graphics hybrid \
  --private-root /path/to/private-inputs --sensor-inputs /path/to/sensors \
  --camera-inputs /path/to/camera --output out/new-full-image --esp-only
```

`source` 内核模式下会针对当前内核重编 TCS3430、SLPI PAS 与 FastRPC 模块；`prebuilt` 模式核验 ARM64 架构与内核 ABI。SLPI 固件安装至 ESP firmware 树，带 PAS12 的 `qebspil` 与对应 DT 成对安装。

打包传感器输入前先构建源码产物并准备共用 OEM 资料：

```sh
bash scripts/build-spx-sensors.sh KERNEL_SOURCE MATCHING_BUILD NEW_ALS_OUTPUT
python3 scripts/build-spx-slpi.py KERNEL_SOURCE MATCHING_BUILD NEW_SLPI_OUTPUT
python3 scripts/build-spx-sensor-hal.py AOSP_INTERFACES TOOLCHAINS MATCHING_LIBRARIES NEW_HAL_OUTPUT
python3 scripts/build-spx-sensor-overlay.py TOOLCHAINS NEW_OVERLAY_OUTPUT
python3 scripts/extract-spx-light-calibration.py SurfaceLightSensor.sys GOLDEN_OUTPUT
python3 scripts/prepare-spx-slpi-efi.py MATCHING_EFI_SOURCE NEW_EFI_SOURCE
```

HAL 使用 AOSP sensors 2.1 SubHal 接口及匹配平台的 HIDL/libc++ ABI；RPC 文件服务使用 `linux-msm/hexagonrpc`（`da7a3742ab8d5273a281b70ee11f16fb2cb6a690`）的 ARM64 静态构建。生成私有输入清单：

```sh
python3 scripts/build-spx-sensor-bundle.py \
  --modules MODULE_DIR --hal HAL_DIR/sensors.spx.so \
  --overlay OVERLAY_DIR/spx-sensors-overlay.apk --rpc HEXAGONRPCD \
  --config OEM_MODEL_CONFIG_DIR --calibration GOLDEN_OUTPUT \
  --firmware qcslpi8180.mbn --efi qebspilaa64.efi \
  --output private/build-inputs/sensors
```

仅导入型号 JSON/`config_list`、型号固件和默认光学校准，禁止导入其他设备的 registry、persist 或身份数据。

## 运行机制与修复

- **ALS 与 SLPI**：TCS3430 位于 I2C `0x888000`/`0x39`，输出同一积分帧的 XYZ/IR 并按模型默认校准换算 lux。SLPI 通过 EFI PAS12 启动，保留 `0x99000000`/20MiB SCSS 内存边界，不侵占 ADSP。
- **HAL 与 QRTR**：加速度 HAL 动态发现 SSC 服务及 accel SUID，不执行全量 `qsh` 枚举；QRTR 先执行 `getsockname` 再 `bind`。
- **旋转覆盖**：开启 `config_supportAutoRotation` 并设置 `config.override_forced_orient=true`，同时保留用户旋转锁。
- **SLPI SSC 停流握手（`probe/sensors/spx-ssc.{h,cpp}`、`spx-sensors-subhal.cpp`）**：
  - `SscSensor::disable(250)` 发送 `kSscMsgClientDisableReq (10)`，等待匹配的 QMI 应答（`ctl_flag=2, msg_id=0x20, txn`）并执行 `drain(15)` 后再关闭。
  - `disable()` 成功后复用已打开的 QRTR socket 与已解析 SUID，仅在显式关闭、`DISABLE_REQ` 失败或收到 `QRTR_TYPE_BYE` / `QRTR_TYPE_DEL_SERVER` 时释放句柄。
  - `SscSensor::rate()` 对连续流下发 `kSscDeliveryNoWakeup (1)`；`SurfaceSensors::work()` 在阻塞调用 `disable()`/`close()` 前解锁 `mutex`，并通过 `slpiAlive()` 检查 `/sys/class/remoteproc/<slpi>/state`（`attached` 或 `running`）再执行 `sendto()`。
- **禁用 SLPI 岛模式与 SSC `batch_spec` + 流自愈（issue #9）**：
  - `scripts/full_image_sensors.py` 默认安装 `probe/sensors/spx_power_island.json`（`power.island -> enable_island = "0"`，`owner: "power_sensor"`）到 `etc/spx-sensors/rpc-root/sensors/config/`，根治 `qcslpi8180.mbn` 在进入岛模式（无论 2 s 批处理间隙还是真 `s2idle`）时触发 `EX:kernel:0x0:SNS_SEE_P_*:0xc1:PC=0xb0040408` 的崩溃。SQ2 实机 6.5 分钟真 `s2idle` 休眠验证（2026-12-22，`suspend_stats/success = 1, fail = 0`）：唤醒后 4 个 DSP（含 `slpi`）全部保持 `attached`，无报错，加速度计与 `WindowOrientationListener` 立即恢复连续输出。
  - `computeSscBatchUs()` 固定返回 `0`，且 accel/gyro/mag 的 `fifoReservedEventCount`/`fifoMaxEventCount` 均为 `0`。SQ2 实机抓包（2026-12-22）证实：`qcslpi8180.mbn` 会在 0 ms 内对 `sns_std_request.batch_spec`（`batch_period=2000000us, flush_period=2000000us`）返回 `QMI_RESULT_SUCCESS`，但在 2.025 s 后硬件批处理定时器触发时发生致命崩溃 `EX:kernel:0x0:SNS_SEE_P_*:0xc1:PC=0xb0040408`（由 `FaceDownDetector` 的 `200ms / 2000ms` 请求稳定复现）。禁用 `batch_spec` 改为连续非批处理流后，SLPI 保持 `attached` 且加速度计与 `WindowOrientationListener` 持续正常输出。
  - `SscSensor::configure()` 现在校验 QMI ACK 结果 TLV（`classifyQmiClientResponse()` 立即拒绝 `QMI_RESULT_FAILURE_V01` 及截断 TLV），并在 `send()` 成功后立即置位 `streaming = true`，确保超时或延迟生效的配置在 `close()` 时仍会发送 `DISABLE_REQ`（避免裸 `close(fd)` 触发 SLPI 崩溃）。所有内部超时（`awaitQmiAck()`、`receive()`、`openInternal()`）及 8 秒 `kSscStreamStallNs` 断流检测改用 `CLOCK_MONOTONIC`（仅 Android 样本时间戳保留 `CLOCK_BOOTTIME`），避免 `s2idle` 休眠时长在唤醒后造成误超时或误拆流；worker 在判定断流时排除挂起的 `wakeFd` 控制唤醒，并在每次拆流/重建时重置 `lastSent`。
- **SLPI 关机快速中止与崩溃子设备拆除（issue #7）**：在内核层根治，移除 `spx-sensors-boot`/`spx-sensors-stage` 中的 1 Hz `getprop sys.powerctl` 轮询守护并直接拉起 `spx-sensor-rpcd`：
  - `patches/spx-portable-boot/0021-rpmsg-qcom-glink-fast-abort-on-shutdown.patch`：在 `qcom_glink_native.c` 注册 `reboot_nb`，进入关机/重启（`SYS_RESTART`/`SYS_HALT`/`SYS_POWER_OFF` 或 `system_state > SYSTEM_RUNNING`）后将 `qcom_glink_tx()` 与 `qcom_glink_request_intent()` 等待缩短为 `HZ / 2`（不主动中止健康 DSP）；关机期间一旦超时即调用 `qcom_glink_abort_edge()`，让排队的 `qrtr_release()`/`ath10k_snoc_shutdown`/`ipa_remove`/`fastrpc` 立即返回，不再拖到看门狗强制重启。
  - `patches/spx-portable-boot/0022-remoteproc-stop-subdevs-on-readonly-crash.patch`：当不可变预启动 DSP（`recovery_disabled && sysfs_read_only`，如 SLPI）在 `rproc_crash_handler_work()` 中进入崩溃状态时立即停止并 unprepare 子设备，同时在 `rproc_shutdown()` 中避免重复 `rproc_stop()`，并在 `qcom_common.c` 的 `glink_subdev_stop`/`smd_subdev_stop` 中增加空 `edge` 保护。

## 验证

```sh
python3 -m unittest discover -s tests -p 'test_full_image*.py'
python3 -m unittest discover -s tests -p 'test_spx_als.py'
python3 -m unittest discover -s tests -p 'test_spx_slpi.py'
g++ -std=c++17 -fsanitize=address,undefined tests/spx_ssc_test.cpp -o /tmp/spx-ssc-test
/tmp/spx-ssc-test
```
