<div align="center">
  <img src="assets/logo.png" alt="Googlebook OS on Surface Pro X" width="128" />

  <h1>Googlebook OS on Surface Pro X</h1>
  <p>
    Android 17 + Linux 6.18.60 hybrid port for Microsoft Surface Pro X SQ1 / SQ2
  </p>

  <p>
    <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
    &nbsp;·&nbsp; <a href="#overview-and-architecture">Overview</a>
    &nbsp;·&nbsp; <a href="#device-compatibility-and-feature-matrix">Status</a>
    &nbsp;·&nbsp; <a href="#performance-benchmarks">Benchmarks</a>
    &nbsp;·&nbsp; <a href="#real-device-deployment-guide">Install</a>
    &nbsp;·&nbsp; <a href="#debugging-and-development">Debug</a>
    &nbsp;·&nbsp; <a href="#building-from-source">Build</a>
    &nbsp;·&nbsp; <a href="#documentation-index">Docs</a>
  </p>

  <p>
    <a href="https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1"><img src="https://img.shields.io/badge/Release-v1.1.1-2EA043?style=flat-square" alt="Release: v1.1.1" /></a>
    <img src="https://img.shields.io/badge/Target-Surface_Pro_X_SQ1%2FSQ2-0078D4?style=flat-square" alt="Target: Surface Pro X SQ1/SQ2" />
    <img src="https://img.shields.io/badge/Arch-ARM64-blueviolet?style=flat-square" alt="Arch: ARM64" />
    <img src="https://img.shields.io/badge/Baseline-Android_17_mica_17068098_(301.R2)-3DDC84?style=flat-square" alt="Baseline: Android 17 mica 17068098 (301.R2)" />
    <img src="https://img.shields.io/badge/Kernel-Linux_6.18.60-FCC624?style=flat-square" alt="Kernel: Linux 6.18.60" />
    <img src="https://img.shields.io/badge/Graphics-Hybrid_Mesa_%2B_QTI-orange?style=flat-square" alt="Graphics: Hybrid Mesa + QTI" />
    <img src="https://img.shields.io/badge/License-MIT_%2F_Multi--SPDX-blue?style=flat-square" alt="License: MIT / Multi-SPDX" />
  </p>

  <p>
    <a href="https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr"><img src="https://img.shields.io/badge/Google_Drive-Image_Downloads-4285F4?style=flat-square&logo=googledrive&logoColor=white" alt="Google Drive: Image Downloads" /></a>
    <a href="https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw"><img src="https://img.shields.io/badge/Baidu_Netdisk-Image_Downloads-06A7FF?style=flat-square&logo=baidu&logoColor=white" alt="Baidu Netdisk: Image Downloads" /></a>
    <a href="https://t.me/spx_porting"><img src="https://img.shields.io/badge/Telegram-Community-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram: spx_porting" /></a>
  </p>
</div>

---

## Overview and Architecture

**Googlebook OS on Surface Pro X** is an ARM64 port of Android 17 desktop Googlebook OS based on `mica 17068098` (`CL3B.260622.301.R2`, security patch `2026-12-01`) and Linux `6.18.60` (latest release: [`v1.1.1`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1)) for Microsoft Surface Pro X SQ1 and SQ2 (both LTE and non-LTE Wi-Fi-only `Model 2010` SKUs).

The project maintains a single unified image shared across SQ1 and SQ2:

- **Unified Boot & Device Routing**: Both SQ1 and SQ2 share the same kernel, modules, and initramfs. UEFI loads a custom GRUB bootloader and dispatches the corresponding EL2 boot payload, device tree, and LTE / no-modem Wi-Fi-only (`8180_CAS`) MPSS firmware based on SMBIOS detection, with runtime `Microsoft SQ1` / `Microsoft SQ2` SoC identification.
- **Hybrid Graphics & Display Stack**: System, UI, and general apps default to QTI native Vulkan (`VM_BIND`) with SkiaVK enabled for HWUI and RenderEngine, while a per-app dual-Vulkan router retains Mesa Freedreno / Turnip for EGL / GLES and Vulkan 1.3 / emulator workloads. Display composition runs on QTI Display / HWC / SDM + Gralloc with 6-layer DPU RGB hardware overlays, VSync deduplication, and `2.7 Gbps` `no-hpd` internal eDP hardening.
- **Multimedia, Biometrics & Hardware**: Integrates OMX and Venus hardware video decode/encode, synchronous speaker playback + dynamics, V4L2/CAMSS + software ISP cameras, SLPI sensors (with SSC ACK/stall recovery), RT-tuned `spi-hid` / `iptsd` touch & stylus, dual Type-C DP multi-display, Wi-Fi SoftAP, LTE + native Android eSIM (LTE SKUs), QMI LOC GNSS, Hall lid sleep, OV7251 850nm IR Face Unlock, Rescue SFTP v3, online HDiffPatch delta OTA, and [Advanced Settings](docs/ADVANCED-SETTINGS.md).

### Prebuilt Image Downloads

- **Release Notes & Changelogs**: [docs/RELEASE-NOTES.md](docs/RELEASE-NOTES.md) · [GitHub Releases](https://github.com/lhf1a/googlebookos_surface_pro_x/releases)
- **Google Drive**: [surface_pro_x_gbos_images](https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr)
- **Baidu Netdisk**: https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw
- **Telegram**: https://t.me/spx_porting

```mermaid
flowchart LR
    A["Windows Drivers & Firmware"] --> B["Private Build Inputs"]
    C["Public Sources & Upstream"] --> D["Image Build Pipeline"]
    B --> D
    D --> E["8 GiB GPT Disk Image"]
    E --> F["USB Drive / Internal NVMe"]
    F --> G["Surface Pro X Android 17"]
```

---

## Device Compatibility and Feature Matrix

### Target Devices

| Device | SoC | SKUs Covered | Boot Mode | Max GPU Clock | Build Profile |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Surface Pro X Gen 1** | Microsoft SQ1 | LTE & Wi-Fi-only (`Model 2010`) | EL2 | 661 MHz | hybrid |
| **Surface Pro X Gen 2** | Microsoft SQ2 | LTE & Wi-Fi-only (`Model 2010`) | EL2 | 700 MHz | hybrid |

### Feature Support Matrix

Legend: `✅ Available` · `🟡 Partially Available` · `❌ Unavailable`

| Subsystem | SQ1 | SQ2 |
| :--- | :---: | :---: |
| **UEFI / NVMe / USB Boot & Storage** | ✅ Available | ✅ Available |
| **Audio: Speakers / Mic / USB-C** | ✅ Available | ✅ Available |
| **Root / KernelSU (`KernelSU-Next v3.4.2`)** | ✅ Available | ✅ Available |
| **Android Desktop & Graphics: GLES / QCOM & Turnip Vulkan / SkiaVK** | 🟡 Partially Available | 🟡 Partially Available |
| **Video Decode & Encode: OMX / Venus** | ✅ Available | ✅ Available |
| **Camera: Front / Rear** | ✅ Available | ✅ Available |
| **Touchscreen & Stylus (RT `spi-hid` / `iptsd`)** | ✅ Available | ✅ Available |
| **Sensors: 4 DSPs (`slpi`) / Auto-Brightness / Rotation** | ✅ Available | ✅ Available |
| **Suspend `s2idle` & Power** | 🟡 Partially Available | 🟡 Partially Available |
| **Lid Sleep (Hall `SW_LID` & KIP Posture)** | ✅ Available | ✅ Available |
| **LTE Mobile Data & Native eSIM (LTE SKUs)** | ✅ Available | ✅ Available |
| **Wi-Fi / Hotspot / Bluetooth / SSH & SFTP** | ✅ Available | ✅ Available |
| **GNSS / GPS (QMI LOC AIDL V4)** | 🟡 Partially Available | 🟡 Partially Available |
| **USB Storage / Type Cover / Buttons** | ✅ Available | ✅ Available |
| **USB-C DP / Native Multi-Display Settings** | ✅ Available | ✅ Available |
| **Lower-Port USB ADB (`Auto` / `Host` / `ADB`)** | ✅ Available | ✅ Available |
| **Advanced Settings & Online Delta OTA** ([Guide](docs/ADVANCED-SETTINGS.md)) | ✅ Available | ✅ Available |
| **IR Face Unlock (Class 2, OV7251)** | 🟡 Partially Available | ✅ Available |
| **SMS, Hibernate** | ❌ Unavailable | ❌ Unavailable |

> [!NOTE]
> **SQ1 Real-Device Verification Notes ([Issue #13](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/13), [Issue #5](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/5), [`v1.1.1`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1))**:
> - **Confirmed working on SQ1 hardware**: All 4 EFI-started DSPs (`modem`, `cdsp`, `adsp`, `slpi`) attached; all 5 hardware sensors running (`spx-tcs3430` ALS, `LSM6DSO` accel/gyro, `AK0991X` mag) with auto-brightness and auto-rotation; Hall `SW_LID` sleep & `WAKE_REASON_LID` wake; `s2idle` lid sleep/wake (`success=1, fail=0`, zero `mmcx`/`mdss_gdsc`/`SNS_SEE_P` errors); `v1.1.0 → v1.1.1` keep-data `ota-full` upgrade with `ro.soc.model=Microsoft SQ1` and `4 KiB`-aligned `super` slices; and non-LTE SQ1 Wi-Fi-only (`Model 2010`) normal boot + automatic Wi-Fi reconnect.
> - **Remaining SQ1 boundaries**: On SQ1, `ov7251` (`0x60`) hardware probe, `IFace/default` AIDL HAL, and `spx-face-overlay.apk` initialize with 0 crashes, while end-to-end face enrollment/unlock remains to be verified; multi-hour overnight standby power draw, carrier eSIM activation, and physical upgrades on legacy `3,460 MiB` `v0.9.9`–`v1.0.5` internal-disk installs remain pending broader community confirmation.

---

## Performance Benchmarks

### SQ2 @ GPU 700 MHz: Googlebook OS vs Windows 11

| Benchmark | Windows 11 ARM64 | Googlebook OS | Relative Gain |
| :--- | :--- | :--- | :---: |
| **3DMark Wild Life** | Pending | **6308** score | Pending |
| **Geekbench 6 CPU Single-Core** | **1041.4** | **1098** · [Report](https://browser.geekbench.com/v6/cpu/19492201) | **+5.4%** |
| **Geekbench 6 CPU Multi-Core** | **3509.4** | **3387** · [Report](https://browser.geekbench.com/v6/cpu/19492201) | `-3.5%` |
| **Geekbench 6 GPU Vulkan** | **5791** | **5923** · [Report](https://browser.geekbench.com/v6/compute/6978708) | **+2.3%** |

### Additional Observed Metrics

| Category | Workload | Observed Result |
| :--- | :--- | :--- |
| **Display / HWC** | `2880×1920@60` (`no-hpd`, 2.7 Gbps) | **20/20** RGB readback pass, **0** plane disables; `226 ms` panel probe (`v1.0.2`) |
| **Video Decode** | OMX H.264 / HEVC | H.264 `1080p@60` **562** frames / `9981 ms`, `320×240@30` **293** frames / `9961 ms` |
| **Camera** | Native JPEG & sw-ISP video | Rear **4224×3136**, Front **2592×1944**; 480p / 720p / 1080p |
| **CPU & Thermal** | 8-core 20s load (SQ2) | Little **300–1766.4 MHz**, Big **825.6–3148.8 MHz**, peak **53.3 °C** |
| **Suspend `s2idle` (SQ2)** | `v1.1.0` multi-cycle sleep | **5/5** pass (incl. ~6.5 min screen-off wake), **0** GDSC / display / SLPI errors |
| **SQ1 Bring-Up & `s2idle`** | `v1.1.0` / `v1.1.1` ([Issue #13](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/13)) | **4/4** DSPs (`slpi` incl.), **5/5** sensors, Hall lid + `s2idle` `success=1, fail=0` (`0.011s` freeze, **0** `mmcx`/`mdss_gdsc`/`SNS_SEE_P` errors); `v1.1.1` keep-data OTA & `ro.soc.model=Microsoft SQ1` verified |

---

## Real-Device Deployment Guide

Download the prebuilt 8 GiB compressed disk image or build it from source. On first normal boot, `userdata` automatically expands to fill the target disk.

> [!CAUTION]
> **Back up Windows & BitLocker recovery keys before starting.**
> - To keep Windows, use the Windows same-disk dual-boot script below or flash to an external USB SSD / NVMe enclosure.
> - **Avoid slow USB flash drives**: low random I/O can cause boot timeouts or system component ANRs; flashing directly to an internal 2230 NVMe SSD, using same-disk dual-boot, or booting from an external USB SSD is strongly recommended.
> - Ensure only one flashed disk is connected when booting.

### 1. Prerequisites

1. Verify the image archive and checksums:
   ```sh
   sha256sum -c SHA256SUMS
   gzip -t disk/surface-pro-x-6.18-hybrid-generic.img.gz
   ```
2. Disable **Secure Boot** in Surface UEFI, and enable **USB Storage** if booting externally.

### 2. Flashing & Installation

#### Option A: balenaEtcher
Select `surface-pro-x-6.18-hybrid-generic.img.gz` or the extracted `.img`, choose your external USB drive, and click **Flash!**.

#### Option B: Rufus
Decompress the `.img` file first and write it to your external USB drive in **DD Image** mode.

#### Option C: Linux USB-NVMe Installer
```sh
python3 tools/deploy-experimental-usb.py --manifest MANIFEST --layout LAYOUT --image IMAGE
```

#### Option D: Windows Same-Disk Dual-Boot Script
Run `tools/Install-GooglebookDualBoot.cmd` as Administrator, or execute in an elevated PowerShell prompt:

```powershell
# Check disk, BitLocker, and dual-boot status
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action Status

# Install same-disk dual-boot (keeps GRUB first in UEFI; checks BitLocker and Event ID 259 shrink blockers)
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action Install -ImagePath D:\surface-pro-x-6.18-hybrid-generic.img.gz -TargetDiskNumber 0 -ShrinkOSVolumeGB 32

# Switch default countdown OS in GRUB (add -UefiBootOrder DirectWindows only to bypass GRUB into Windows Boot Manager)
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action SwitchDefault -DefaultOS Windows
```

- **BitLocker & Shrink Notes**: Disabling Secure Boot triggers Windows' 48-digit BitLocker recovery lock if `C:` is encrypted—decrypt first with `manage-bde -off C:` (or back up the recovery key and pass `-SkipBitLockerCheck`). If `C:` cannot shrink enough, the script automatically queries `Microsoft-Windows-Defrag` Event ID `259` to identify the unmovable tail file and remediation command.

#### Option E: LiveCD USB Boot -> Install to Internal NVMe SSD
Boot from USB, complete Touch Calibration, connect AC power, and open **Advanced Settings -> Install to Internal Disk** ([ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.md)). Confirm the target NVMe disk—this erases all internal partitions including Windows and does not migrate USB `userdata`—wait for the 5-partition GPT copy, SHA-256 verification, and UEFI setup, then tap **Shut down now**, **unplug the USB drive**, and power on.

### 3. Booting & First-Boot Setup

1. Hold **Volume Down** and press **Power** to boot from USB, or adjust the boot order in Surface UEFI.
2. The GRUB menu boots the Android 17 desktop by default, with options for rescue mode or power off.
3. First boot skips Android OOBE and launches the Touch Calibration Wizard; reaching the desktop may take up to 15 minutes, so keep the device powered.

### 4. Upgrading Existing Installations (Online Delta OTA, Local Package & ADB)

- **Online delta OTA (recommended)**: On `v1.0.0`–`v1.1.1`, install `SurfaceAdvancedControl-v2.9.apk` from Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store) over the existing app (same signature, no uninstall), then open **Settings -> System update** (or **Advanced Settings -> System update**) and tap **Check updates** (`ota_bridge_version=1` auto-selects compatible `super-delta`/`ota-esp` bootstrap packages; `ota_bridge_version=2` with built-in `hpatchz` downloads compact HDiffPatch deltas); see [ota-delta/](ota-delta/README.md).
- **Local on-device OTA (`v1.1.1` package selection)**: Pick one `.tar.gz` OTA archive (the three OTA types are alternatives, not split volumes) or full `.img` / `.img.gz` in System update, and choose **Keep user data** (preserves `/data`, calibration, settings, and `grub.cfg`) or **Clean install**:
  - From **`v0.9.9`–`v1.0.5`** (`286.R2`, including legacy `3,460 MiB` internal-disk installs — now directly supported via `v1.1.1`'s `4 KiB` slice packing): use `*-ota-super-delta-v1.1.1.tar.gz` or `*-ota-full-v1.1.1.tar.gz`.
  - From **`v1.1.0`** or pre-`v0.9.9`: use `*-ota-full-v1.1.1.tar.gz` (`v1.1.1` repacks `301.R2` slices to `4 KiB`, so `*-ota-esp-v1.1.1.tar.gz` only matches devices already on `v1.1.1`).
  - **Offline OTA duration (~10 min)**: Offline `ota-full` / `ota-super-delta` flashing plus first-boot cache rebuild takes ~10 minutes total (`v1.1.0+` renders live `/dev/console` progress; older builds may appear dark/idle — keep AC power connected and do not force power off).
- **PC ADB One-Click Upgrade**: Run `tools/Upgrade-GooglebookViaAdb.cmd` / `tools/Upgrade-GooglebookViaAdb.ps1` (Windows) or `tools/upgrade-googlebook-via-adb.sh` (Linux/macOS). See [OTA-HANDOFF](docs/OTA-HANDOFF.md).

---

## Debugging and Development

**Advanced Settings** (`SurfaceAdvancedControl.apk`) provides built-in hardware controls and debugging with no manual KernelSU root grant required (see [ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.md)):

- **Live IPs & Network ADB (`TCP 5555`)**: Shows LAN / VM IPs and toggles persistent TCP `5555` (`adb connect <LAN_IP>:5555`, RSA-authenticated via `ro.adb.secure=1`), while keeping `tcp:localhost:5555` active for lower-port `adb-usb-bridge`.
- **Initramfs `root` SSH & SFTP (`TCP 22`)**: Toggles early-boot Dropbear SSH (`root` password locked by default) with a built-in static ARM64 SFTP v3 server (`/usr/libexec/sftp-server`), in-app password/key management, and `/root/.ssh` symlink persistence so `ssh-copy-id root@<LAN_IP>`, `sftp`, and modern `scp` work across reboots.
- **Lower-Port USB ADB & GRUB Rescue Mode**: Lower Type-C port supports `Auto` / `Host` / `ADB` switching for wired `adb devices` ([TYPEC](docs/TYPEC.md)). For pre-Android recovery, select **Rescue Mode** (`spx-rescue` / `sq2.rescue=1`) in GRUB for port `22` SSH/SFTP, USB Ethernet drivers, and `wifi-tui` ([BUILD](docs/BUILD.md#7-boundaries)).

---

## Building from Source

> [!IMPORTANT]
> Proprietary OEM firmware, recovery artifacts, and closed-source vendor libraries are not distributed in Git and must be staged in a local private input directory.

### Step 1: Collect Dependencies on Windows Surface Pro X

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Prepare-HybridDependencies.ps1 -Output D:\spx-deps -Plan
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Prepare-HybridDependencies.ps1 -Output D:\spx-deps -IncludeThirdParty
```

### Step 2: Import & Build on Linux x86_64

```sh
python3 scripts/import-hybrid-dependencies.py --archive downloads/spx-deps.tar --sha256 SHA256 --output private/dependency-import
python3 scripts/build-spx-camera-bundle.py --inputs private/camera-build.json --output out/camera-from-source
python3 scripts/build.py --private-root PREPARED_INPUTS --output FRESH_LINUX_OUTPUT --jobs 8
```

### Repository Layout

```text
.
├── assets/
├── configs/
├── docs/
├── patches/
├── probe/
├── scripts/               # Build pipeline & developer scripts
├── source-dependencies/
├── tests/
├── tools/                 # User flashing, dual-boot & ADB upgrade tools
└── upstream/
```

---

## Documentation Index

### Build, Dependencies & Deployment
- [RELEASE-NOTES](docs/RELEASE-NOTES.md) — Version history and changelogs (`v0.7.0`–`v1.1.1`)
- [BUILD](docs/BUILD.md)
- [STANDARD-BUILD](docs/STANDARD-BUILD.md)
- [DEPENDENCIES](docs/DEPENDENCIES.md)
- [IMAGE](docs/IMAGE.md)
- [DEVELOPMENT](docs/DEVELOPMENT.md)
- [PROVENANCE](docs/PROVENANCE.md)
- [ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.md) — Full reference for all **Advanced Settings** modules (Vulkan, Performance Mode, Touch, Debugging, Lid & IR Face Unlock, System update, LiveCD Install)
- [OTA-HANDOFF](docs/OTA-HANDOFF.md) — On-device online delta OTA, release workflow & PC ADB upgrade guide
- [ota-delta/](ota-delta/README.md) — HDiffPatch `ESP + super` online delta catalog and index
- [USB-NVME-DEPLOY](docs/USB-NVME-DEPLOY.md)
- [TODO](docs/TODO.md)

### Subsystems & Hardware Bring-Up
- [UNIFIED-SQ1-SQ2](docs/UNIFIED-SQ1-SQ2.md)
- [CAMERA-BUILD](docs/CAMERA-BUILD.md)
- [IR-HALL-FACE-UNLOCK-PLAN](docs/IR-HALL-FACE-UNLOCK-PLAN.md)
- [SENSORS](docs/SENSORS.md)
- [TOUCH-CALIBRATION](docs/TOUCH-CALIBRATION.md)
- [TOUCH-DEVICE-COMPAT](docs/TOUCH-DEVICE-COMPAT.md)
- [WILD-LIFE](docs/WILD-LIFE.md)
- [VIDEO-CAPABILITY-ALIGNMENT](docs/VIDEO-CAPABILITY-ALIGNMENT.md)
- [SPEAKER-LOUDNESS](docs/SPEAKER-LOUDNESS.md)
- [MICROPHONE](docs/MICROPHONE.md)
- [LTE-PRODUCT](docs/LTE-PRODUCT.md)
- [USB-FUNCTIONS](docs/USB-FUNCTIONS.md)
- [TYPEC](docs/TYPEC.md)
- [BLUETOOTH-INPUT](docs/BLUETOOTH-INPUT.md)
- [SUSPEND](docs/SUSPEND.md)
- [UNRESTRICTED-POWER](docs/UNRESTRICTED-POWER.md)
- [ROOT-MANAGEMENT](docs/ROOT-MANAGEMENT.md)
- [DEFAULT-DISPLAY-DENSITY](docs/DEFAULT-DISPLAY-DENSITY.md)
- [PAGE-MODE-NOTIFICATION](docs/PAGE-MODE-NOTIFICATION.md)
- [External Kernel Modules](source-dependencies/kernel-6.18/README.md)

---

## Acknowledgements and Disclaimer

- Sincere thanks to the upstream open-source projects and community contributors behind **linux-surface**, **Mesa Freedreno / Turnip**, **AOSP / Googlebook**, **Cuttlefish**, **QTI CAF**, and **KernelSU Next**, on whose work this port is built. Licenses remain with their respective authors.
- **License**: Multi-licensed per directory and file SPDX headers; upstream and annotated files retain their original licenses, and unannotated original scripts and tooling default to the MIT License. See [LICENSE](LICENSE).
