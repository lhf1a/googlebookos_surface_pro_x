# Release Notes

Prebuilt disk images (`*.img.gz`), super-delta OTA packages (`*-ota-super-delta-*.tar.gz`), ESP OTA packages (`*-ota-esp-*.tar.gz`), and `SHA256SUMS` are published under [GitHub Releases](https://github.com/lhf1a/googlebookos_surface_pro_x/releases), [Google Drive](https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr), and [Baidu Netdisk](https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw).

---

## v1.1.1 (2026-12-24)

- **Fix `super_partition_too_small` on `v0.9.9`–`v1.0.5` Internal-Disk Installs (`scripts/disk_image.py`, `scripts/build_ota_package.py`, `probe/ota/spx-internal-install`)**:
  - Previously, USB LiveCD "Install to Internal Disk" (`spx-internal-install`) sized the new internal GPT `super` partition from the compacted payload floor recorded in `/etc/sq2-ssd-partitions` (`3,460 MiB` on `286.R2` / `v0.9.9`–`v1.0.5`) instead of keeping the USB disk's full `4,096 MiB` `super` partition. When `v1.1.0` (`301.R2`) aligned slices at `1 MiB`, `super` grew to `3,462 MiB`, triggering `super_partition_too_small` on both `super-delta` and `ota-full`.
  - `_a` EROFS slices inside `super` are now packed on `4 KiB` boundaries (starting at `1 MiB`, final `super` rounded up to `1 MiB`), reducing `301.R2` compacted `super` to `3,460 MiB` (`3,628,072,960 B`) so affected `3,460 MiB` devices upgrade directly in-place without repartitioning or wiping data. `spx-internal-install` now preserves the source disk's full `super` capacity (with a `4,096 MiB` minimum headroom floor on `>= 1 GiB` system images).
  - `build_ota_package.py` emits both `1 MiB`-aligned and `4 KiB`-aligned candidate source offsets for `super-delta`, and reads `super_payload_bytes` from fresh build manifests so `--mode full` matches `super_sha256` and `ota-super-delta` identically.
- **Touch, SPI-HID & Input Latency Optimization (`ddaa52c`)**: Added `spi-hid` RT pump and `read_approval` caching patch (`0023`), `19.2 MHz` TCXO step DT tuning, `SCHED_FIFO` prio 1 + `uclamp.min=384` for `iptsd` and SPI workers via `spx-event-wait`, `-O3` LTO builds for `iptsd` and touch-calibration tools, distance-adaptive EMA smoothing, adaptive noise/tap refinements, `IPTSD_Virtual_*.idc` device mappings, and SurfaceFlinger touch duration tuning.
- **SQ1 SoC Label Fix (`probe/test2/apply-device-info`)**: Detects `Microsoft SQ1` vs `Microsoft SQ2` from `/proc/device-tree/model` instead of hardcoding `ro.soc.model=Microsoft SQ2` on SQ1 units.
- **OTA UI & Windows ADB Tooling (`SurfaceAdvancedControl` `v10 / 2.8`, `tools/Upgrade-GooglebookViaAdb.ps1`)**: Fixed `super-delta` baseline mismatch warning and install button blocking in `SystemUpdateActivity`, added localized `insufficient_data_space` / `unsupported_super_delta_runtime` messages, and synced `SUPER_MODE=delta` parsing, pre-flight slice SHA-256 checks, and `/data` space calculations into `Upgrade-GooglebookViaAdb.ps1`.
- **Upgrade Guide**:
  - From `v0.9.9`–`v1.0.5` (`286.R2`, including `3,460 MiB` internal-disk installs): use **`surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.1.tar.gz`** or **`surface-pro-x-6.18-hybrid-ota-full-v1.1.1.tar.gz`** with **Keep user data**.
  - From **`v1.1.0`** or pre-`v0.9.9` (`273.R1` / `v0.7.0`): use **`surface-pro-x-6.18-hybrid-ota-full-v1.1.1.tar.gz`** with **Keep user data** (note: `v1.1.1` changes the `301.R2` `super` layout to `4 KiB` slice packing, so `ota-esp-v1.1.1` only matches devices already on `v1.1.1`).
- **Verification Scope**: Host unit tests, ASan/UBSan `spx_ssc_test`, privacy/signing audits, and simulated keep-data upgrades passed (including real `v1.0.5` OTA runtime upgrading a `3,460 MiB` `286.R2` `super` via `ota-super-delta`, `ota-full`, and zero-tail `generic.img.gz`, plus `v1.1.0 -> v1.1.1` via `ota-full`). Live SQ1 (`poipu`) keep-data upgrade `v1.1.0 -> v1.1.1` via `ota-full-v1.1.1` succeeded on hardware (~10 min total including offline flashing and first boot), verifying `ro.soc.model=Microsoft SQ1`, all 6 `4 KiB`-aligned loop slices, `SurfaceAdvancedControl 10 / 2.8`, `super_bytes=4294967296`, `last_status=OK`, `surfaceflinger`/`sq2-radio`/`iptsd` running, and `ota-esp-v1.1.1` dry-run compatibility. Physical upgrade on a `3,460 MiB` `v0.9.9`–`v1.0.5` unit remains pending community confirmation.
- **Important Offline OTA Notice**: Offline `ota-full` / `ota-super-delta` installation takes **~10 minutes total** (decompressing/writing `super` and refreshing first-boot caches). On older builds without an on-screen OTA progress prompt, the screen may appear idle or dark — **keep power connected and do NOT force power off or interrupt**.

---

## v1.1.0 (2026-12-22)

- **Upstream Base Update**: Upgraded the Android 17 base to `CL3B.260622.301.R2 / 17068098` (security patch `2026-12-01`). The compacted `super` image is `3,462 MiB`, preserving compatibility with legacy 5-partition and 39-partition layouts. Includes a `super-delta` OTA package for direct incremental upgrades from `286.R2` (`v1.0.0`–`v1.0.5`).
- **Graphics & Display Performance**: Switched the default Vulkan backend for system, UI, and general apps to QCOM (keeping Turnip for emulators/Vulkan 1.3 workloads), and enabled SkiaVK for HWUI and RenderEngine. Enabled 6-layer DPU RGB hardware overlay composition with VSync deduplication, fixed Adreno 680/690 UBWC HBB configuration, and updated `sq2-game-opt` to `v1.0.2`.
- **Scheduling, Responsiveness & Suspend Hygiene**: Added SQ2-specific `powerhint` and `task_profiles` for interaction boost and core-group placement, reduced wake-time USB overhead, deferred USB autosuspend until system boot completes, and tightened `s2idle` power hygiene.
- **Sensors & SLPI Stability**: Reworked sensor SubHAL SSC configuration ACK verification and stream-stall recovery, added `rpcd` shutdown watching and power-island config, and added kernel patches for `glink` fast-abort on shutdown and `remoteproc` read-only crash subdev cleanup to eliminate boot-time SLPI crashes.
- **Offline OTA Console Progress & Built-In Apps**: Added live `/dev/console` step status and progress bars during offline OTA staging. Incremented `versionCode` across all 8 built-in apps and overlays using their existing signing certificates.
- **Verification Scope**: The integrated build was hardware-verified on one Surface Pro X SQ2 across boot, all 4 sensors, touch, `2880x1920@60Hz` eDP display, and 5 consecutive `s2idle` suspend/resume cycles (`5/5` passed, including a ~6.5-minute screen-off sleep with power-button wake and zero GDSC/display/SLPI errors). Final release artifacts passed host privacy, signing, and simulated keep-data OTA checks (`full`, `super-delta`, `esp`). SQ1 units and overnight standby remain to be verified.

---

## v1.0.5 (2026-12-16)

- GNSS now waits for peripheral initialization before native eSIM staging. GPS availability follows hardware declarations rather than a fixed override. On devices where the two color cameras share a CCI controller, shorten that controller's idle delay to prevent front-camera reset timeouts after rear-camera use.
- Native Android eSIM management on compatible LTE units. The physical SIM and eSIM share one logical slot; only one can be active. Preserve the original boot identity to keep existing lock-screen credentials usable across data-preserving upgrades.
- Increment version codes for eight apps and overlays. The face overlay uses the existing Advanced Control signing identity. Back up before installing and choose one compatible OTA. Direct disk imaging is not a data-preserving upgrade.
- The changes were exercised in stages on one SPX. This is not validation across all models, satellite fixes, carrier activation or long-term power consumption.

---

## v1.0.3-pre2 (2026-12-12) *(Pre-release — Recommended ONLY for non-LTE / Wi-Fi-only Surface Pro X)*

> **Audience**: This pre-release is intended **only for non-LTE (Wi-Fi-only, Model 2010 / `Surface_Pro_X_2010`) Surface Pro X devices**. **LTE devices already running `v1.0.2` cleanly do not need to update.**

- **Fix Normal-Boot Wi-Fi Initialization Race on Non-LTE Model 2010 (`probe/test2/spx-peripheral-boot`, `scripts/disk_image.py`)**:
  - In `v1.0.3-pre1`, the `8s` pre-`native-handoff` `/run/spx-rmtfs-ready` barrier could expire on slower SQ1 / Model 2010 boots before `rmtfs` finished `libudev` initialization and `ath10k_snoc` exposed `wlan0/phy80211`, causing `rmtfs` to abort after `/` over-mount (`path_is_absolute`) followed by an MPSS fatal error and missing `wlan0` (whereas `rescue -> start-android` worked normally).
  - Keeps non-desktop peripheral bring-up parallel with storage/GPU/staging inside `spx-peripheral-boot`, verifies `pidof rmtfs` and `/sys/class/net/wlan0/phy80211` (up to `20s`, fast-exiting immediately if `rmtfs`/MPSS is absent or Wi-Fi init is skipped), and waits for `/run/spx-peripheral-wifi-done` (bounded to `35s`, `0s` in Rescue Mode or when Wi-Fi is skipped/MPSS absent) before `exec native-handoff /newroot`.
- **Windows Same-Disk Dual-Boot Installer Fix (`tools/Install-GooglebookDualBoot.ps1`, `03bc36f`)**:
  - Streams partition payloads into the verified unallocated gap on `\\.\PhysicalDriveN` before committing new GPT entries via `SetDriveLayout`, avoiding Windows 11 ARM64 `ERROR_NOT_READY` ("The device is not ready.") on newly created non-Windows GPT partition handles, and adds transient PnP retries in `OpenDevice`.
- **Verification Scope**: Community-verified on **Surface Pro X SQ1 Wi-Fi-only (Model 2010)** that `v1.0.3-pre1` boots cleanly and that waiting for `rmtfs` + `wlan0/phy80211` prior to Android handoff restores normal-boot Wi-Fi (~21s); all host unit tests pass (`33/33`). Final normal-boot validation of the unified `v1.0.3-pre2` package on Model 2010 & SQ2 LTE is ready for testing.

---

## v1.0.3-pre1 (2026-12-11) *(Pre-release — Recommended ONLY for non-LTE / Wi-Fi-only Surface Pro X)*

> **Audience**: This pre-release is intended **only for non-LTE (Wi-Fi-only, Model 2010 / `Surface_Pro_X_2010`) Surface Pro X devices** (or users hitting early boot stalls on `v1.0.2`). **LTE devices already running `v1.0.2` cleanly do not need to update.**

- **Surface Pro X Wi-Fi (Model 2010 / `8180_CAS`) No-Modem MPSS Compatibility (`scripts/prepare-spx-wifi-mpss-fw.py`, `scripts/prepare-spx-wifi-mpss-efi.py`, `probe/virtualization/el2-rmtfs-start`, `probe/lte/lte-unit-guard`, `probe/lte/lte-framework-boot`, `probe/lte/radio-stage`, `probe/virtualization/spx-model-select.c`)**:
  - Bundles Microsoft's official `8180_CAS` APQ no-modem MPSS firmware (`qcmpss8180_nm.mbn`, `48 MiB` ELF load span) at `firmware/qcom/msft/surface/pro-x-cas/qcmpss8180.mbn` alongside existing LTE firmware in the single universal image.
  - Adds checksum-validated SMBIOS Type 1 SKU detection (`Surface_Pro_X_2010`) in `qebspilaa64.efi` (`spx_guid_eq` + `spx_is_wifi_only_sku`) to route Wi-Fi-only units to `pro-x-cas/qcmpss8180.mbn` (`0x3000000` span) while preserving LTE routing for SQ1/SQ2 LTE models; skips LTE FSG/radio staging automatically on `Surface_Pro_X_2010` and `*_nm.mbn` / `*/pro-x-cas/*` builds, and accepts `qcmpss8180_nm.mbn` in `el2-rmtfs-start`.
  - Makes UEFI `qebspilaa64.efi` publish each remoteproc's `microsoft,el2-preboot-status` independently and set `microsoft,el2-preboot-complete = 1` only for DSPs that succeeded, without forcing a UEFI reboot loop or invalidating healthy DSPs when an optional peripheral DSP fails.
- **Non-Blocking Peripheral & Safe Rescue Boot Order (`probe/test2/spx-peripheral-boot`, `probe/test2/sq2-wifi-driver.c`, `probe/sensors/spx-sensors-{boot,stage}`, `probe/rescue/spx-rescue-{net,handoff}`, `scripts/disk_image.py`)**:
  - Moves non-desktop peripheral bring-up (`cpu-frequency-start`, SPI-HID/battery/charger/RTC modules + `hwclock`, `touch-services`, `spx-sensors-boot`, and `wifi-services` + `ath10k_snoc`) into asynchronous, idempotent `/bin/spx-peripheral-boot` after boot-source disk discovery, keeping only Type Cover keyboard synchronous before storage/Rescue shell; bounds `spx-camera-boot` to `10s`, makes `spx-typec-early` non-fatal, and adds a bounded `8s` pre-handoff `/run/spx-rmtfs-ready` barrier before `native-handoff` so `rmtfs` finishes `libudev` initialization before `/` over-mount while never blocking Rescue Mode or desktop startup.
  - Adds a bounded `15s` `wait_for_wifi_driver()` wait inside Android `WifiService`'s worker thread (`sq2-wifi-driver.c`) to eliminate cold-boot `ENODEV` races while `ath10k_snoc` probes asynchronously, and adds diagnostic Wi-Fi skip switches (`spx.nowifi=1`, `/media/esp/SPX-NO-WIFI-INIT`, `/media/esp/SPX-RESCUE-NOWIFI`, `sq2.rescue_nowifi=1`).
- **Verification Scope**: Hardware-verified on **SQ2 LTE (`Surface_Pro_X_H_1876`)** across cold boot, all 4 UEFI-prebooted DSPs (`adsp`, `cdsp`, `modem`, `slpi` all `attached`, `microsoft,el2-preboot-complete = 1`), `rmtfs` + Wi-Fi + LTE (`rmnet_data0`), touch (`iptsd`), sensors (`spx-sensor-rpcd`), camera, Type-C, CPUFreq, and `s2idle` `pm_test=devices` suspend/resume (`success=1 fail=0`, `0.086s` userspace freeze); all 93 host unit tests (including ASan/UBSan C harness for SMBIOS SKU routing and per-node FDT publish) pass. **Hardware validation on non-LTE Wi-Fi-only (`Surface_Pro_X_2010`) and SQ1 units is pending community testing.**

---

## v1.0.2 (2026-12-09)

- **Internal eDP `no-hpd` Fix & Link-Check Hardening (`0020-spx-edp-2.7g-and-panel-timing.patch`, `scripts/prepare-spx-edp-dtb.py`, `patches/spx-dp-s2idle.patch`)**:
  - Adds `no-hpd;` alongside `hpd-absent-delay-ms = <200>;` and `link-frequencies = /bits/ 64 <2700000000>;` on `aux-bus/panel` in both SQ2 (`android-el2.dtb`) and SQ1 (`android-sq1.dtb`) normal & rescue DTBs. Fixes Surface Pro X units whose eDP HPD signal stays low during Linux `panel-edp` probe (which previously caused `Prepare timeout after 5 tries (-110)`, 5× power-cycle flicker, a powered-off black screen, `No display modes`, and endless DPU `vblank timeout`).
  - Hardens `msm_dp_aux_is_link_connected()` in `drivers/gpu/drm/msm/dp/dp_aux.c` (synced across both `kernel` and `external/edp-618`) to treat `aux->is_edp` as physically attached so internal eDP AUX resets and link-training retries never abort early when HPD is low.
- **Built-In Static ARM64 SFTP v3 Server for Rescue Mode & `wifi-tui` (`probe/rescue/spx-sftp-server.c`, `probe/rescue/spx-wifi-tui.c`, `scripts/full_image_rescue.py`)**:
  - Adds a self-contained, zero-dependency static ARM64 SFTP v3 server (supporting standard file/directory/symlink/stat/chmod operations plus OpenSSH extensions `posix-rename`, `hardlink`, `fsync`, `statvfs`/`fstatvfs`, and `limits`) installed to `/usr/libexec/sftp-server` in the initramfs so Dropbear SSH supports SFTP and modern SFTP-mode `scp` out of the box in Rescue mode (and normal SSH when enabled).
  - Updates `wifi-tui` (`spx-wifi-tui`), `spx-rescue-ssh`, and `spx-rescue-session` to detect `/usr/libexec/sftp-server` and display `SSH/SFTP` connection & readiness status (`sftp=ready`).
- **SQ2 Speaker Dropout Fix & Speaker-Only Dynamics Compression (`scripts/prepare-sq2-primary-audio.py`, `probe/audio/DefaultDynamics.java`, `probe/audio/spx-speaker-dynamics.rc`)**:
  - Routes physical primary speaker playback through the donor's synchronous ALSA start/transfer path (eliminating silent 480-frame drops/underruns under the buffered emulator timer while keeping original microphone capture timing).
  - Enables Android `DynamicsProcessing` compression only on sessions routed exclusively to the built-in speakers (yielding to explicit equalizers, preserving AudioFlinger mixer volume ownership across effect rebuilds, and keeping `0 dB` RX7/RX8 hardware gains).
- **AppCast Cross-Display Compat Mode Override (`probe/test2/spx-display-compat-boot`)**:
  - Enables Android 17's `OVERRIDE_ENABLE_DISPLAY_COMPAT_MODE` (`552173546`) once per userdata for `com.google.ambient.streaming` (when installed and not in rescue mode, respecting subsequent user resets) so dragging `AppCastActivity` between the `300dpi` internal screen and an external display with different logical density no longer recreates the activity or tears down the active stream.
- **Verification & Upgrade Policy**: Hardware-verified on **SQ2** across eDP `no-hpd` boot (`Detected LGD LP129WT112684 (0x0555)` in `226 ms`, `2880x1920@60Hz`, `rate = 270000`, `bw_code = 10`, zero `Prepare timeout`/`vblank timeout`) + sleep/wake cycles, live Dropbear `sftp` / SFTP-mode `scp` (`26.5 MB/s`) + `wifi-tui --status` (`sftp=ready`), 10m15s zero-underrun synchronous speaker playback & `<0.02 dB` volume stability on effect rebuild, and live dual-display (`300dpi <-> 223dpi`) AppCast drag; host `qemu-aarch64` OpenSSH `sftp -D` end-to-end tests and all unit tests pass (SQ1 re-verification and multi-hour overnight standby remain to be observed). The ESP OTA package (`*-ota-esp-v1.0.2.tar.gz`) targets `v1.0.0` / `v1.0.1` (`286.R2` `super`); devices on pre-`v1.0.0` bases should upgrade using the full disk image (`*-generic-v1.0.2.img.gz`).

---

## v1.0.1 (2026-12-02)

- **eDP 2.7 Gbps Link Rate Cap & LGD0555 Panel Timing Hardening (`0020-spx-edp-2.7g-and-panel-timing.patch`, `scripts/prepare-spx-edp-dtb.py`)**: Caps the internal SC8180X eDP controller (`mdss_edp` `port@1/endpoint`) to 4-lane HBR 2.7 Gbps (`link-frequencies = /bits/ 64 <2700000000>`, sufficient for `2880x1920@60Hz` 24bpp at `355.5 MHz` pixel clock = `8.532 Gbps <= 8.64 Gbps`), adds `hpd-absent-delay-ms = <200>` fallback to `edp_panel` in both SQ2 (`android-el2.dtb`) and SQ1 (`android-sq1.dtb`) DTBs, and relaxes `LGD 0x0555` (`LP129WT112684`) panel timings in `drivers/gpu/drm/panel/panel-edp.c` from `delay_200_500_e50` to `delay_200_500_e200_d200` to mitigate HBR2 5.4 Gbps link-training flicker/black-screen issues across panel/unit variations.
- **Pre-Init SetupWizard & Login Masking, USB LiveCD First-Boot Bridge & Touch Calibration Fixes**:
  - Masks `product/priv-app/SetupWizard*`, `system_ext/priv-app/SetupWizard*`, and `system_ext/priv-app/Login` with an empty read-only directory before Android `init` starts in `probe/test2/apply-single-user` (alongside `ro.setupwizard.mode=DISABLED` and `setupwizard.feature.baseline_setupwizard_enabled=false`), keeping `super` bit-exact while eliminating OOBE/LoginLauncher scans, dexopt, screen flashes, and HOME hijacking; `surface-first-boot` marks `device_provisioned=1` / `user_setup_complete=1` and publishes `/run/spx-first-boot-ready`.
  - Removes the 120s/240s hard-exit timeouts in `power-input-boot`, `spx-advanced-control-boot`, `spx-ota-boot`, and `touch-calibration-boot` (plus guards boot restore hooks and extends `BridgeClient`/`OtaClient` first-handshake timeouts to 8s with retry) so slow USB LiveCD first boot never kills the Advanced Settings or OTA/Internal-Disk-Install root bridges.
  - Pre-stages `SurfaceTouchCalibration.apk` into `/vendor/app/SurfaceTouchCalibration/` (eliminating high-I/O runtime `pm install` on USB LiveCD first boot) and gates the initial calibration launch on `/run/spx-first-boot-ready` + `device_provisioned`/`user_setup_complete` with retries.
- **Remove Redundant `<12 GiB` 6 GiB Disk Swapfile (`probe/test2/surface-swap-boot`)**: Android 17 `mmd` natively manages 150% `zram0` (`lz4` + recompression) plus an 8 GiB NVMe writeback backing device (`ro.config.ram_based_swap=true`). Removes `<12 GiB` `/data/.surface-swap/swapfile` creation/activation (which previously took higher priority `-2` than `zram0` `-3` and wasted 6 GiB + first-boot `dd conv=fsync` I/O), while preserving `grow-image-userdata` and safely reclaiming legacy 6 GiB swapfiles on upgraded 8 GiB units.
- **Verification & Upgrade Policy**: Hardware-verified eDP 2.7 Gbps (`rate = 270000`, `bw_code = 10`, `lclk = 270000000`, zero DRM/AUX/GDSC/MMCX errors) and `s2idle` suspend/resume on both **SQ1** and **SQ2** (SQ1 DPMS off/on + `pm_test=platform`; SQ2 ~4.5 min real `s2idle` power-button wake `success=1 fail=0`), and hardware-verified USB LiveCD fresh first boot (no SetupWizard/Login, direct desktop, auto touch calibration popup, and working Advanced Settings root bridge); multi-hour overnight standby remains to be observed. The ESP OTA package (`*-ota-esp-v1.0.1.tar.gz`) targets `v1.0.0` (`286.R2` `super`); devices on older pre-`v1.0.0` bases should upgrade using the full disk image (`*-generic-v1.0.1.img.gz`).

---

## v1.0.0 (2026-11-27)

- **SC8180X `mmcx` `s2idle` Black-Screen Wake Fix (`0019-pmdomain-qcom-rpmhpd-skip-retention-mmcx.patch`)**: Set `.skip_retention_level = true` on `mmcx` and `mmcx_ao` in `drivers/pmdomain/qcom/rpmhpd.c` so `rpmhpd_update_level_mapping()` aligns `enable_corner` with hardware `mmcx.mol = 0x40 (LOW_SVS)` from `cmd-db` while retaining full power-off (`corner = 0`) when idle. Fixes the post-sleep black-screen / SystemUI ANR failure where all 7 MMCX GDSCs (`mdss_gdsc`, `titan_top_gdsc`, `ife_{0,1}_gdsc`, `venus_gdsc`, `vcodec{0,1}_gdsc`) timed out (`status stuck at 'off'`) and poisoned `ae00000.display-subsystem` (`runtime_status = error`) whenever display, Venus (5s autosuspend), and camera all runtime-suspended simultaneously with no external DP monitor attached.
- **Verification & Documentation Hygiene**: Hardware-verified via source-built paired ESP OTA across 3 consecutive `s2idle` cycles on SQ2 with external DP disconnected (`mmcx` `off-0` 12 cycles / 85.6 s, `mdss_gdsc` `off-0` 10 cycles / 69.0 s, zero GDSC/display/HWC errors; SQ1 re-verification and multi-hour overnight standby remain to be observed); cleaned up stale `TODO` items and fixed `tests/test_development_portability_policy.py` for the bilingual `docs/` layout.

---

## v0.9.10 (2026-11-25) *(ESP-Only Hotfix OTA for `v0.9.9` / `286.R2`)*

- **Touch Calibration Idle Scan & Multi-Directory `spx-event-wait` Fix**: Added repeatable `--inotify` / `--inotify-extra DIR` support to static AArch64 `spx-event-wait` (`probe/test2/spx-event-wait.c`) and updated `touch-calibration-boot` to publish `/run/iptsd-noise/{status,tap-status}` immediately before replying `OK` to `noise-learn`/`noise-retest`/`noise-slide`/`tap-begin` while watching both `$files/request` and `/run/iptsd-noise` during active calibration (zero idle polling preserved when inactive). Eliminates the ~17–20s frozen countdown startup (jumping to 28s) and post-0s "service not responding" timeout caused by the previous single-directory 20s `inotify` wait.
- **Zero-Tail Full-Image OTA Compatibility & Full `dalvik-cache` Refresh**: Added `inspect-super-used` and zero-tail-verified `extract-stream` truncation to `spx-ota-tool`, `spx-ota-stage`, `spx-ota-boot`, and PC ADB scripts (`tools/upgrade-googlebook-via-adb.{sh,ps1}`), allowing `4,096 MiB` GPT full disk images whose trailing `super` padding is all zeros (`3,460 MiB` compacted payload) to upgrade legacy `3,481 MiB` 5-partition devices in-place after read-only zero-tail verification (hardware-verified on SQ1 `3,481 MiB` `super` keeping `/data`). Also clears full ART `dalvik-cache` on all `super`-updating full/manifest OTAs, trims trailing zero padding in `build_ota_package.py --mode full`, and raises the ADB ESP backup free-space gate from `350 MiB` to `650 MiB` to prevent 1 GiB ESP `ENOSPC` during atomic `.spxtmp` copies.

---

## v0.9.9 (2026-11-24)

- **Android 17 `mica 16833189` (`CL3B.260622.286.R2`) Base & `SPXDLT01` Incremental `super-delta` OTA**: Upgraded the Android 17 system baseline from `16471258` (`273.R1`) to `16833189` (`286.R2`, security patch `2026-11-01`, Bluetooth HFP software datapath & A2DP offload fixes). Trims only Dell-specific `/vendor/etc/recovery/ota_recovery.img` (`119.42 MiB`) while preserving exact stock EROFS `uid/gid/mode` and SELinux/capability xattrs so compacted `super` (`3,460 MiB`) upgrades existing 5-partition `3,481 MiB` and 39-partition `12 GiB` devices in-place without repartitioning or wiping data, while fresh 5-partition images reserve `4,096 MiB` GPT `super` headroom. Adds the zero-dependency C11 `SPXDLT01` 4 KiB block-delta engine with single-pass `spx-ota-stage` unpacking, SHA-256 readback verification, and non-Dell `ota_recovery_updater.rc` gating (hardware-verified end-to-end on both SQ1 and SQ2).
- **SC8180X CPU EAS, PowerHint & Zero-Polling Event Watchers**: Injected SC8180X dynamic power coefficients (`Silver 140 / Gold 440`) into SQ1/SQ2 DTBs to activate Linux Energy Aware Scheduling (`sched_energy_aware=1`), tuned `powerhint.sq2.json`, replaced periodic shell polling loops across input/USB/touch/OTA/advanced-control daemons with static AArch64 `spx-event-wait` (inotify/sysfs/uevent), and added adaptive idle backoff + 64-slot PID LRU cache to `sq2-game-opt`.
- **GPU, Mesa & DPU Performance**: Added deferred async `msm_gem_close()` (`0001-drm-msm-async-gem-close.patch`), Adreno 680 GPU OPP peak DDR bandwidth voting (`0017` + `prepare-spx-gpu-bw-dtb.py`), Mesa 26.2.4 UBWC/MSAA GMEM/two-step shader blob-cache fixes, safe DPU RGB hardware overlay (`patches/sm8350-dpu-rgb-overlay.patch`), and enabled SurfaceFlinger client composition cache (`debug.sf.disable_client_composition_cache=0`).
- **Deep Idle Power & `s2idle` Reliability**: Added Venus 5s idle runtime PM autosuspend (dropping `venus_gdsc`/`vcodec0_gdsc`/`vcodec1_gdsc` and `videocc` clocks when idle), unused UFS GDSC power-off (`0018`), NVMe APST (`25ms`), USB host runtime PM, and SLPI sensor batching; removed legacy `power-input-boot` forcing of `surface_aggregator` `wakeup=enabled` to eliminate `0.43s` `s2idle` bounce storms (hardware-verified 23m52s uninterrupted sleep on SQ2 with 0 BAT1 aborts).
- **First-Boot Touch Calibration Skip & Shutdown/Resume Hardening**: Added one-click healthy-screen skip with secondary confirmation on first-boot touch calibration (`org.surface.touchcalibration.unified` v2/1.1) that cleanly disables the ghost-touch patch and reflects Disabled state in **Advanced Settings** (`org.surface.advancedcontrol` v6/2.4); fixed shutdown external DP EDID UAF (`edid_lock` + shutdown HPD guard), `spx-tcs3430` ALS shutdown `-ESHUTDOWN` guard, and SPI-HID post-`s2idle` touch recovery retries.

---

## v0.9.3 (2026-11-24)

- **GNSS / GPS XTRA3 PSDS Injection & 5-Constellation Convergence**: Added QMI LOC `0x00A7` XTRA3 PSDS chunk injection (`xtra3grcej.bin`, 168h validity via `0x0037` + UTC injection via `0x0038`) and Qualcomm XTRA3 server config bind-mount; mapped all 5 constellations (GPS, GLONASS, Galileo, BeiDou `system=6`, QZSS `system=7`, plus SBAS/NavIC) across 6 signal types, tracked `USED_IN_FIX` per `(constellation, svid)`, and tightened `IN_PROGRESS` horizontal uncertainty filtering to `<= 500 m` with `>= 4` SVs.
- **Auto Lower USB-C Role Switching & External DP `s2idle` Resume**: Set lower USB-C default to `auto` with event-driven `spx-lower-usb-watch` (automatic host/ADB gadget switching), Advanced Settings controls (`Auto` / `Host` / `ADB`), and `spx-typec` role serialization / `-ETIMEDOUT` retry / pre-KMS QMP mux sync; fixed external DisplayPort post-`s2idle` resume stalls in `patches/spx-dp-s2idle.patch` with deferred HPD retraining; localized `SurfaceDisplaySettings` (EN/ZH) and defaulted build parallelism to `max(1, nproc - 1)`.
- **SC8180X `s2idle` Hang Prevention & Scheduler/IRQ Performance**: Added kernel patches `0013`–`0016` (`mm0` keepalive, GCC RPM, UCSI suspend work cancel, SPMI PDC wake DT patching); enabled `CONFIG_PREEMPT`, `CONFIG_NO_HZ_IDLE`, `CONFIG_HZ_250`, `CONFIG_UCLAMP_TASK`, `CONFIG_CPU_IDLE_GOV_TEO`, and `CONFIG_QCOM_ICC_BWMON`; added portable `spx-irq-balance-boot` spreading high-rate GICv3 IRQs across little cores `cpu1..cpu3` and `vermagic` ABI detection for bundled `device_faker` LKM across kernel upgrades.
- **IR Face Unlock Live Enroll UI & Multi-Orientation Unlock**: Added Settings RRO `face_enrolling` layout (`org.surface.face.overlay` v2) with live IR preview ring, bilingual copy, and silent post-collection template verification; added gravity-backed `SpxOrientationMonitor` + multi-orientation fallback (single enrollment unlocks across Landscape `0°`, Volume-at-TOP `270°`, and Power-at-TOP `90°`) with improved side-bezel yaw/lighting NIR detection and liveness checks.
- **AVF VM Host VPN Sharing & OTA Keep-Data APK Cache Refresh**: Added zero-idle-overhead `NETLINK_ROUTE` watcher (`spx-avf-vpn-watch`) and generic reconciler (`spx-avf-vpn-reconcile`) to route AVF VM traffic through any active host VPN (default off in Advanced Settings, with BusyBox awk DNS parsing, stale `tc` offload detach, and high-priority return rules); avoided `1970-01-01` APK staging timestamps and cleared `/data/system/package_cache` + stale vendor APK/overlay `dalvik-cache` on both online and offline keep-data OTA updates.
- **Bilingual Docs & Repo Cleanup**: Completed full EN / ZH-CN documentation under `docs/`, fixed README links, and removed archived `reference/` binaries.

---

## v0.9.0 (2026-11-21)

- **OV7251 850nm IR Face Unlock (Class 2) & Hardware Hall `SW_LID`**: Added `IFace` AIDL V4 HAL (`android.hardware.biometrics.face-service.default`) with HAL-side IR preview overlay (`spx-face-overlay.apk`) for frontal capture and fast lock-screen matching; wired TLMM GPIO 121 Hall `SW_LID` (`Lid Switch` for `touchpad-inhibitor`) alongside Type Cover state.
- **Gallery Video Playback & Hardware Encoding**: Fixed `MediaCodec.setOutputSurface()` `attachBuffer` failure by preserving `Surface::mGenerationNumber` across `Surface::disconnect()` in `libgui.so`; added Codec2 AIDL V2 Venus encoder HAL, Venus OUTPUT crop/NV12 alignment fixes, and Gralloc5 `0x10303` encoder usage.
- **Wi-Fi SoftAP Hotspot**: Implemented `nl80211` SoftAP, STA/AP concurrency, and Android 17 Wi-Fi HAL table ABI.
- **GNSS / GPS (`IGnss` AIDL V4 + `SpxGnssPsds`)**: Lazy QMI LOC V4 HAL over `AF_QIPCRTR` (zero idle polling for `s2idle`), auto-clearing MPSS MI engine lock on fix start and filtering coarse CELLID placeholders.
- **Camera, ISP, Sensors & SLPI Stability**: Added OV7251 850nm IR strobe, OV13858 HFLIP/VFLIP, multi-IFE CAMSS, refcounted privacy LEDs, CT-interpolated 3×3 CCM in `spx-isp`, dual-copy `mapper.quest2.so` install fix, `spx-tcs3430` 1x–64x auto-gain, SLPI gyro/mag (LSM6DSO/AK0991x), and SLPI crash fix (`DISABLE_REQ` + idle QRTR socket reuse).
- **Backlight, Display, Input & Hygiene**: Linear 0..511 9-bit LPG PWM table + `0.006` minimum brightness floor (eliminates blackout below 21%), DPU CRTC pending-frame race fix, `spi-hid` cold-boot hardening, Slim Pen 2 (MPP2) thresholds, Dell/SupportAssist donor cleanup, standard `zygote` shutdown path for internal-disk poweroff, and high-frequency log hygiene.
- **Directory Cleanup**: Moved user flashing/dual-boot/ADB-upgrade tools into [`tools/`](../tools/) and removed 209 unused legacy scripts from [`scripts/`](../scripts/).

---

## v0.8.0 (2026-11-20)

- **USB LiveCD -> Internal NVMe Installer**: Boot from an external 5-partition USB desktop and install to the internal NVMe SSD via **Advanced Settings -> Install to Internal Disk** (with SHA-256 verification and standalone UEFI boot).
- **Expanded Advanced Settings**: Added **Touch** (disable touchscreen, ghost-touch toggle, calibration import/export, seamless migration), **Debugging** (LAN/VM IP display, network ADB `5555` + lower-port bridge, initramfs Dropbear SSH `22` & `ssh-copy-id` `/root/.ssh` persistence), **System update**, and **Install to Internal Disk**.
- **On-Device OTA & PC ADB One-Click Upgrade**: Added `SystemUpdateActivity`, `/bin/spx-ota-tool`, and cross-platform upgrade scripts, preserving `/data`, calibration, and dual-boot `grub.cfg` by default.
- **GRUB Rescue Mode, KernelSU & Type-C DP 4K@60Hz `s2idle`**: Rescue Mode includes port `22` SSH, USB Ethernet, and `/bin/spx-wifi-tui`; updated KernelSU-Next `v3.4.2` + ZygiskNext `1.5.3` with `poipu` identity; enabled DP 1.4 HBR3 `4K@60Hz` and multi-cycle `s2idle` suspend/resume recovery.

---

## v0.7.5 (2026-11-19)

- **Advanced Settings (Initial)**: Material You app with system/per-app Turnip vs. QCOM Vulkan routing (protecting system and `systemui` on Mesa) and dynamically enumerated, persistent CPU governor selector.
- **Slim 5-Partition Layout & Windows Same-Disk Dual-Boot**: Compressed full disk image to 8 GiB 5-partition GPT (auto-expanding `userdata` on first boot) and added Windows same-disk dual-boot installer.
- **All-App `VM_BIND` & Media/Boot Fixes**: Enabled QCOM `VM_BIND` + cached submission by default for regular app UIDs; fixed OMX low-latency control, 48 kHz speaker buffer cadence, and generic portable boot/touch wizard.

---

## v0.7.0 (2026-11-17)

- Initial unified SQ1 / SQ2 Hybrid preview on Android 17 `mica 16471258` + Linux `6.18.60` with dual Type-C DP output, native multi-display settings tile, and lower-port wired USB ADB.
