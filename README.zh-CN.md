<div align="center">
  <img src="assets/logo.png" alt="Surface Pro X 上的 Googlebook OS" width="128" />

  <h1>Googlebook OS on Surface Pro X</h1>
  <p>
    面向 Microsoft Surface Pro X SQ1 / SQ2 的 Android 17 + Linux 6.18.60 混合模式移植系统
  </p>

  <p>
    <a href="README.md">English</a> | <strong>简体中文</strong>
    &nbsp;·&nbsp; <a href="#架构与概览">概览</a>
    &nbsp;·&nbsp; <a href="#设备兼容性与功能支持矩阵">支持状态</a>
    &nbsp;·&nbsp; <a href="#性能基准">性能基准</a>
    &nbsp;·&nbsp; <a href="#真机部署指南">安装指南</a>
    &nbsp;·&nbsp; <a href="#调试与开发">调试开发</a>
    &nbsp;·&nbsp; <a href="#从源码构建">源码构建</a>
    &nbsp;·&nbsp; <a href="#文档索引">文档</a>
  </p>

  <p>
    <a href="https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1"><img src="https://img.shields.io/badge/Release-v1.1.1-2EA043?style=flat-square" alt="最新版本：v1.1.1" /></a>
    <img src="https://img.shields.io/badge/Target-Surface_Pro_X_SQ1%2FSQ2-0078D4?style=flat-square" alt="目标设备：Surface Pro X SQ1/SQ2" />
    <img src="https://img.shields.io/badge/Arch-ARM64-blueviolet?style=flat-square" alt="架构：ARM64" />
    <img src="https://img.shields.io/badge/Baseline-Android_17_mica_17068098_(301.R2)-3DDC84?style=flat-square" alt="系统基线：Android 17 mica 17068098 (301.R2)" />
    <img src="https://img.shields.io/badge/Kernel-Linux_6.18.60-FCC624?style=flat-square" alt="内核：Linux 6.18.60" />
    <img src="https://img.shields.io/badge/Graphics-Hybrid_Mesa_%2B_QTI-orange?style=flat-square" alt="图形栈：Hybrid Mesa + QTI" />
    <img src="https://img.shields.io/badge/License-MIT_%2F_Multi--SPDX-blue?style=flat-square" alt="协议：MIT / 多协议 SPDX" />
  </p>

  <p>
    <a href="https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr"><img src="https://img.shields.io/badge/Google_Drive-%E9%95%9C%E5%83%8F%E4%B8%8B%E8%BD%BD-4285F4?style=flat-square&logo=googledrive&logoColor=white" alt="Google Drive：镜像下载" /></a>
    <a href="https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw"><img src="https://img.shields.io/badge/%E7%99%BE%E5%BA%A6%E7%BD%91%E7%9B%98-%E9%95%9C%E5%83%8F%E4%B8%8B%E8%BD%BD-06A7FF?style=flat-square&logo=baidu&logoColor=white" alt="百度网盘：镜像下载" /></a>
    <a href="https://t.me/spx_porting"><img src="https://img.shields.io/badge/Telegram-%E4%BA%A4%E6%B5%81%E7%BE%A4-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram：spx_porting" /></a>
  </p>
</div>

---

## 架构与概览

**Googlebook OS on Surface Pro X** 是面向 Microsoft Surface Pro X SQ1 与 SQ2（同时覆盖 LTE 版与纯 Wi-Fi 版 `Model 2010`）的 ARM64 Android 17 桌面系统移植，基于 `mica 17068098`（`CL3B.260622.301.R2`，安全补丁 `2026-12-01`）与 Linux `6.18.60` 内核构建（最新版本：[`v1.1.1`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1)）。

项目维护一套统一镜像，同时覆盖 SQ1 与 SQ2：

- **统一引导与设备路由**：SQ1 与 SQ2 共用同一套内核、模块与 initramfs。开机由 UEFI 加载定制 GRUB，并根据 SMBIOS 机型自动分发对应的 EL2 启动载荷、设备树及 LTE / 纯 Wi-Fi 无 Modem（`8180_CAS`）MPSS 固件，运行时按设备树自动识别 `Microsoft SQ1` / `Microsoft SQ2`。
- **混合图形与显示栈**：系统、UI 与常规应用默认使用高通原生 QTI Vulkan（`VM_BIND`），并为 HWUI 与 RenderEngine 启用 SkiaVK；通过双 Vulkan 路由器按应用策略保留 Mesa Freedreno / Turnip（用于 EGL / GLES 及模拟器 / Vulkan 1.3 场景）。显示合成由 QTI Display / HWC / SDM 与 Gralloc 协同完成，启用 6 层 DPU RGB 硬件合成、VSync 去重及内置屏 `2.7 Gbps` `no-hpd` 链路加固。
- **多媒体与硬件子系统**：集成 OMX 与 Venus 硬件视频编解码、同步扬声器通路与动态压缩、V4L2/CAMSS 与软件 ISP 摄像头、SLPI 传感器（含 SSC ACK 校验与断流自愈）、RT 调优的 `spi-hid` / `iptsd` 触控与手写笔、双 Type-C 多屏输出、Wi-Fi 热点、LTE 与原生 Android eSIM（LTE 机型）、QMI LOC GNSS、霍尔合盖休眠、OV7251 850nm 红外人脸解锁、救援模式内置 SFTP v3、在线 HDiffPatch 差分更新以及系统[高级设置](docs/ADVANCED-SETTINGS.zh-CN.md)。

### 预构建镜像下载

- **更新日志**：[docs/RELEASE-NOTES.zh-CN.md](docs/RELEASE-NOTES.zh-CN.md) · [GitHub Releases](https://github.com/lhf1a/googlebookos_surface_pro_x/releases)
- **Google Drive**：[surface_pro_x_gbos_images](https://drive.google.com/drive/folders/1uVAA6UnydSyUHQAO8Y5rTm8SxZ62Zykr)
- **百度网盘**：https://pan.baidu.com/s/51GjLdmTGir0PelomZvboYw
- **Telegram 交流群**：https://t.me/spx_porting

```mermaid
flowchart LR
    A["Windows 驱动与固件"] --> B["私有构建输入"]
    C["公开源码与上游组件"] --> D["镜像构建流水线"]
    B --> D
    D --> E["8 GiB GPT 整盘镜像"]
    E --> F["USB 移动硬盘 / 内置 NVMe"]
    F --> G["Surface Pro X Android 17"]
```

---

## 设备兼容性与功能支持矩阵

### 目标设备

| 设备型号 | SoC | 覆盖版本 | 引导模式 | GPU 最高频率 | 构建配置 |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **Surface Pro X 一代** | Microsoft SQ1 | LTE 版 & 纯 Wi-Fi 版（`Model 2010`） | EL2 | 661 MHz | hybrid |
| **Surface Pro X 二代** | Microsoft SQ2 | LTE 版 & 纯 Wi-Fi 版（`Model 2010`） | EL2 | 700 MHz | hybrid |

### 功能支持矩阵

图例：`✅ 可用` · `🟡 部分可用` · `❌ 不可用`

| 子系统 | SQ1 | SQ2 |
| :--- | :---: | :---: |
| **UEFI / NVMe / USB 启动与存储** | ✅ 可用 | ✅ 可用 |
| **音频：扬声器 / 麦克风 / USB-C** | ✅ 可用 | ✅ 可用 |
| **Root / KernelSU（`KernelSU-Next v3.4.2`）** | ✅ 可用 | ✅ 可用 |
| **Android 桌面与图形：GLES / QCOM & Turnip Vulkan / SkiaVK** | 🟡 部分可用 | 🟡 部分可用 |
| **视频编解码：OMX / Venus** | ✅ 可用 | ✅ 可用 |
| **摄像头：前置 / 后置** | ✅ 可用 | ✅ 可用 |
| **触控屏与手写笔（RT `spi-hid` / `iptsd`）** | ✅ 可用 | ✅ 可用 |
| **传感器：4 路 DSP（含 `slpi`）/ 自动亮度 / 自动旋转** | ✅ 可用 | ✅ 可用 |
| **休眠 `s2idle` 与电源管理** | 🟡 部分可用 | 🟡 部分可用 |
| **合盖休眠（霍尔 `SW_LID` 与键盘姿态）** | ✅ 可用 | ✅ 可用 |
| **LTE 移动数据与原生 eSIM（LTE 机型）** | ✅ 可用 | ✅ 可用 |
| **Wi-Fi / 热点 / 蓝牙 / SSH & SFTP** | ✅ 可用 | ✅ 可用 |
| **GNSS / GPS（QMI LOC AIDL V4）** | 🟡 部分可用 | 🟡 部分可用 |
| **USB 存储 / Type Cover / 物理按键** | ✅ 可用 | ✅ 可用 |
| **USB-C DP / 原生多屏设置** | ✅ 可用 | ✅ 可用 |
| **下口 USB ADB（`自动` / `主机` / `ADB`）** | ✅ 可用 | ✅ 可用 |
| **高级设置与在线差分更新**（[功能说明](docs/ADVANCED-SETTINGS.zh-CN.md)） | ✅ 可用 | ✅ 可用 |
| **红外人脸解锁（Class 2，OV7251）** | 🟡 部分可用 | ✅ 可用 |
| **短信、休眠到磁盘** | ❌ 不可用 | ❌ 不可用 |

> [!NOTE]
> **SQ1 实机验证记录（[Issue #13](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/13)、[Issue #5](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/5)、[`v1.1.1`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/v1.1.1)）**：
> - **SQ1 实机已确认正常**：4 个 EFI 预启动 DSP（`modem`、`cdsp`、`adsp`、`slpi`）全部挂载；全部 5 路硬件传感器在线（`spx-tcs3430` 光感、`LSM6DSO` 加速度/陀螺仪、`AK0991X` 磁力计），自动亮度与自动旋转正常；霍尔 `SW_LID` 合盖休眠与掀盖 `WAKE_REASON_LID` 唤醒正常；`s2idle` 合盖休眠唤醒通过（`success=1, fail=0`，零 `mmcx`/`mdss_gdsc`/`SNS_SEE_P` 报错）；`v1.1.0 → v1.1.1` 保留数据 `ota-full` 升级后正确识别 `ro.soc.model=Microsoft SQ1` 及 `4 KiB` 对齐 `super` 切片；无 LTE 纯 Wi-Fi 版（`Model 2010`）正常开机与 Wi-Fi 自动回连已验证。
> - **SQ1 仍待进一步确认的边界**：`ov7251`（`0x60`）硬件探测、`IFace/default` AIDL HAL 与 `spx-face-overlay.apk` 初始化零崩溃，但尚未完成端到端人脸模板录入与解锁实测；整夜长时待机功耗、运营商 eSIM 套餐激活以及存量 `3,460 MiB`（`v0.9.9`–`v1.0.5`）内置盘物理机升级仍待更多社区实测反馈。

---

## 性能基准

### SQ2 @ GPU 700 MHz：Googlebook OS vs Windows 11 对比

| 基准项目 | Windows 11 ARM64 | Googlebook OS | 相对提升 |
| :--- | :--- | :--- | :---: |
| **3DMark Wild Life** | 待补充 | **6308** 分 | 待补充 |
| **Geekbench 6 CPU 单核** | **1041.4** | **1098** · [报告](https://browser.geekbench.com/v6/cpu/19492201) | **+5.4%** |
| **Geekbench 6 CPU 多核** | **3509.4** | **3387** · [报告](https://browser.geekbench.com/v6/cpu/19492201) | `-3.5%` |
| **Geekbench 6 GPU Vulkan** | **5791** | **5923** · [报告](https://browser.geekbench.com/v6/compute/6978708) | **+2.3%** |

### 其他实测指标

| 类别 | 测试项 | 实测结果 |
| :--- | :--- | :--- |
| **显示 / HWC** | `2880×1920@60`（`no-hpd` / 2.7 Gbps） | **20/20** RGB 回读通过，**0** 次图层禁用；面板探测 `226 ms`（`v1.0.2`） |
| **视频解码** | OMX H.264 / HEVC | H.264 `1080p@60` **562** 帧 / `9981 ms`，`320×240@30` **293** 帧 / `9961 ms` |
| **摄像头** | 原生 JPEG 与软件 ISP 录像 | 后置 **4224×3136**，前置 **2592×1944**；支持 480p / 720p / 1080p |
| **CPU 与温控** | 8 核 20 秒满载（SQ2） | 小核 **300–1766.4 MHz**，大核 **825.6–3148.8 MHz**，峰值 **53.3 °C** |
| **休眠 `s2idle`（SQ2）** | `v1.1.0` 多轮休眠唤醒 | **5/5** 通过（含约 6.5 分钟息屏唤醒），**0** 次 GDSC / 显示 / SLPI 报错 |
| **SQ1 硬件与 `s2idle`** | `v1.1.0` / `v1.1.1`（[Issue #13](https://github.com/lhf1a/googlebookos_surface_pro_x/issues/13)） | **4/4** DSP（含 `slpi`）、**5/5** 传感器、霍尔合盖与 `s2idle` `success=1, fail=0`（冻结 `0.011s`，**0** 次 `mmcx`/`mdss_gdsc`/`SNS_SEE_P` 异常）；`v1.1.1` 保留数据升级与 `ro.soc.model=Microsoft SQ1` 已验证 |

---

## 真机部署指南

可从网盘下载预构建的 8 GiB 整盘镜像压缩包，或通过源码自行构建。首次正常启动会自动将 `userdata` 扩展至目标磁盘剩余空间。

> [!CAUTION]
> **操作前请务必备份 Windows 系统与 BitLocker 恢复密钥。**
> - 如需保留 Windows，请使用下方的 Windows 同盘双启动脚本，或刷入外接 USB 固态移动硬盘（NVMe 硬盘盒）。
> - **不建议使用低速普通 U 盘**：随机读写过慢容易导致开机超时或系统组件无响应；强烈建议直接刷入内置 2230 NVMe SSD、同盘双启动，或使用外接 USB 固态硬盘。
> - 启动时请确保只连接一块已刷入本系统的磁盘。

### 1. 前置准备

1. 校验镜像压缩包与 SHA256：
   ```sh
   sha256sum -c SHA256SUMS
   gzip -t disk/surface-pro-x-6.18-hybrid-generic.img.gz
   ```
2. 在 Surface UEFI 中关闭 **Secure Boot**；若从外置盘启动，确认已启用 **USB Storage**。

### 2. 烧录与安装

#### 方案 A：balenaEtcher
选择 `surface-pro-x-6.18-hybrid-generic.img.gz` 或解压后的 `.img`，选中外接 USB 磁盘后点击 **Flash!**。

#### 方案 B：Rufus
先解压得到 `.img` 文件，在 Rufus 中以 **DD 镜像** 模式写入外接 USB 磁盘。

#### 方案 C：Linux USB-NVMe 部署脚本
```sh
python3 tools/deploy-experimental-usb.py --manifest MANIFEST --layout LAYOUT --image IMAGE
```

#### 方案 D：Windows 同盘双启动脚本
以管理员身份运行 `tools/Install-GooglebookDualBoot.cmd`，或在管理员 PowerShell 中执行：

```powershell
# 查看磁盘、BitLocker 与双启动状态
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action Status

# 本机同盘安装双系统（保持 GRUB 为 UEFI 首启动项，内置 BitLocker 预检与事件 259 压缩排障）
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action Install -ImagePath D:\surface-pro-x-6.18-hybrid-generic.img.gz -TargetDiskNumber 0 -ShrinkOSVolumeGB 32

# 切换 GRUB 倒计时默认启动系统（仅需跳过 GRUB 直进 Windows Boot Manager 时附加 -UefiBootOrder DirectWindows）
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\Install-GooglebookDualBoot.ps1 -Action SwitchDefault -DefaultOS Windows
```

- **BitLocker 与压缩排障提示**：关闭 UEFI Secure Boot 会触发已加密 `C:` 盘的 48 位恢复密钥锁，建议安装前先执行 `manage-bde -off C:` 解密（或备份恢复密钥后附加 `-SkipBitLockerCheck`）；若 `C:` 盘可压缩空间不足，脚本会自动解析 `Microsoft-Windows-Defrag` 事件 `ID 259` 定位尾部不可移动文件并给出处理命令。

#### 方案 E：USB LiveCD 模式写入内置硬盘
从外接 USB 启动并完成触控校准后，接通电源并在 **高级设置 -> 写入内置硬盘**（[ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.zh-CN.md)）中选中内置 NVMe。确认操作——此操作会清空内置盘全部现有分区含 Windows，且不迁移 USB 盘上的 `userdata`——待 5 分区 GPT 重建、SHA-256 校验与独立 UEFI 写入完成后点击 **立即关机**，**拔出 USB 盘**再开机即可。

### 3. 启动与首次开机

1. 关机后按住音量减与电源键从 USB 启动，或在 UEFI 中调整启动顺序。
2. GRUB 菜单默认启动 Android 17 桌面，也可选择救援模式或关机。
3. 首次启动会自动跳过初始向导并运行触控校准向导，进入桌面最长可能需要约 15 分钟，请保持供电。

### 4. 已有系统的升级（在线差分 OTA、本地包与 ADB）

- **在线差分更新（推荐）**：`v1.0.0`–`v1.1.1` 用户可先从 Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store) 覆盖安装 `SurfaceAdvancedControl-v2.9.apk`（同签名、无需卸载），再打开 **系统设置 -> 系统更新**（或 **高级设置 -> 系统更新**）点击 **检查更新**（旧运行时 `ota_bridge_version=1` 自动匹配兼容的 `super-delta` / `ota-esp` 过渡包；集成 `hpatchz` 的 `ota_bridge_version=2` 自动下载极简 HDiffPatch 差分包）；索引与差分计算表见 [ota-delta/](ota-delta/README.zh-CN.md)。
- **本地 OTA 升级（`v1.1.1` 选包说明）**：在系统更新页任选一种 `.tar.gz` 升级包（三种 OTA 为替代方案，非分卷）或 `.img` / `.img.gz` 整盘镜像，选择 **保留用户数据**（保留 `/data`、触控校准、设置与 `grub.cfg`）或 **清除数据并重装**：
  - **`v0.9.9`–`v1.0.5`**（`286.R2`，含 `3,460 MiB` 旧内置盘安装——`v1.1.1` 通过 `4 KiB` 切片紧缩已支持直接原地升级）：使用 `*-ota-super-delta-v1.1.1.tar.gz` 或 `*-ota-full-v1.1.1.tar.gz`。
  - **`v1.1.0`** 或更早版本：使用 `*-ota-full-v1.1.1.tar.gz`（`v1.1.1` 将 `301.R2` 切片重排为 `4 KiB` 对齐，`*-ota-esp-v1.1.1.tar.gz` 仅适用于已处于 `v1.1.1` 的设备）。
  - **离线升级耗时提示（约 10 分钟）**：离线 `ota-full` / `ota-super-delta` 刷写及首次开机缓存重建共需约 10 分钟（`v1.1.0+` 提供 `/dev/console` 实时进度条；旧版重启期间可能较长时间黑屏无提示，请全程接通电源，切勿强制断电）。
- **PC 端 ADB 一键升级**：Windows 运行 `tools/Upgrade-GooglebookViaAdb.cmd` / `.ps1`，Linux / macOS 运行 `tools/upgrade-googlebook-via-adb.sh`，详见 [OTA-HANDOFF](docs/OTA-HANDOFF.zh-CN.md)。

---

## 调试与开发

系统内置 **高级设置**（`SurfaceAdvancedControl.apk`），提供免手动 KernelSU 授权的调试与硬件调优能力（详见 [ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.zh-CN.md)）：

- **IP 展示与网络 ADB（`TCP 5555`）**：实时查看 LAN / VM IP，一键持久化开关网络 ADB（`adb connect <LAN_IP>:5555`，开启 `ro.adb.secure=1` 授权）；关闭时自动保留 `tcp:localhost:5555`，不影响下口有线 `adb-usb-bridge`。
- **initramfs `root` SSH 与 SFTP（`TCP 22`）**：开关早期命名空间 Dropbear SSH（默认锁定 `root` 密码），内置静态 ARM64 SFTP v3 服务端（`/usr/libexec/sftp-server`），支持应用内密码/公钥管理及 `/root/.ssh` 软链持久化（开发机可直接使用 `ssh-copy-id root@<LAN_IP>`、`sftp` 及现代 SFTP 模式 `scp`）。
- **下口 USB ADB 与 GRUB 救援模式**：**下方** Type-C 接口支持 `自动` / `主机` / `ADB` 切换与有线 `adb devices`（[TYPEC](docs/TYPEC.zh-CN.md)）。若系统进桌面异常，可在 GRUB 选择 **救援模式**（`spx-rescue` / `sq2.rescue=1`）启用内置 USB 网卡驱动、`wifi-tui` 配网与端口 `22` SSH/SFTP（[BUILD](docs/BUILD.zh-CN.md#7-边界)）。

---

## 从源码构建

> [!IMPORTANT]
> 专有 OEM 固件、恢复产物及第三方闭源库不随 Git 分发，需按流程采集后置于本地私有输入目录。

### 第一步：在 Windows 版 Surface Pro X 上采集依赖

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Prepare-HybridDependencies.ps1 -Output D:\spx-deps -Plan
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Prepare-HybridDependencies.ps1 -Output D:\spx-deps -IncludeThirdParty
```

### 第二步：在 Linux x86_64 上导入并构建

```sh
python3 scripts/import-hybrid-dependencies.py --archive downloads/spx-deps.tar --sha256 SHA256 --output private/dependency-import
python3 scripts/build-spx-camera-bundle.py --inputs private/camera-build.json --output out/camera-from-source
python3 scripts/build.py --private-root PREPARED_INPUTS --output FRESH_LINUX_OUTPUT --jobs 8
```

### 仓库目录结构

```text
.
├── assets/
├── configs/
├── docs/
├── patches/
├── probe/
├── scripts/               # 构建流水线与开发脚本
├── source-dependencies/
├── tests/
├── tools/                 # 用户侧刷机、双启动与 ADB 升级脚本
└── upstream/
```

---

## 文档索引

### 构建、依赖与部署
- [RELEASE-NOTES](docs/RELEASE-NOTES.zh-CN.md) — 版本发布与更新日志（`v0.7.0`–`v1.1.1`）
- [BUILD](docs/BUILD.zh-CN.md)
- [STANDARD-BUILD](docs/STANDARD-BUILD.zh-CN.md)
- [DEPENDENCIES](docs/DEPENDENCIES.zh-CN.md)
- [IMAGE](docs/IMAGE.zh-CN.md)
- [DEVELOPMENT](docs/DEVELOPMENT.zh-CN.md)
- [PROVENANCE](docs/PROVENANCE.zh-CN.md)
- [ADVANCED-SETTINGS](docs/ADVANCED-SETTINGS.zh-CN.md) — **高级设置**全部功能说明（Vulkan、性能模式、触控、调试、霍尔与红外解锁、系统更新、LiveCD 写入内置硬盘）
- [OTA-HANDOFF](docs/OTA-HANDOFF.zh-CN.md) — 设备端在线差分 OTA、发布流程与 PC ADB 一键升级指南
- [ota-delta/](ota-delta/README.zh-CN.md) — HDiffPatch `ESP + super` 在线差分计算表与索引
- [USB-NVME-DEPLOY](docs/USB-NVME-DEPLOY.zh-CN.md)
- [TODO](docs/TODO.zh-CN.md)

### 子系统与硬件适配
- [UNIFIED-SQ1-SQ2](docs/UNIFIED-SQ1-SQ2.zh-CN.md)
- [CAMERA-BUILD](docs/CAMERA-BUILD.zh-CN.md)
- [IR-HALL-FACE-UNLOCK-PLAN](docs/IR-HALL-FACE-UNLOCK-PLAN.zh-CN.md)
- [SENSORS](docs/SENSORS.zh-CN.md)
- [TOUCH-CALIBRATION](docs/TOUCH-CALIBRATION.zh-CN.md)
- [TOUCH-DEVICE-COMPAT](docs/TOUCH-DEVICE-COMPAT.zh-CN.md)
- [WILD-LIFE](docs/WILD-LIFE.zh-CN.md)
- [VIDEO-CAPABILITY-ALIGNMENT](docs/VIDEO-CAPABILITY-ALIGNMENT.zh-CN.md)
- [SPEAKER-LOUDNESS](docs/SPEAKER-LOUDNESS.zh-CN.md)
- [MICROPHONE](docs/MICROPHONE.zh-CN.md)
- [LTE-PRODUCT](docs/LTE-PRODUCT.zh-CN.md)
- [USB-FUNCTIONS](docs/USB-FUNCTIONS.zh-CN.md)
- [TYPEC](docs/TYPEC.zh-CN.md)
- [BLUETOOTH-INPUT](docs/BLUETOOTH-INPUT.zh-CN.md)
- [SUSPEND](docs/SUSPEND.zh-CN.md)
- [UNRESTRICTED-POWER](docs/UNRESTRICTED-POWER.zh-CN.md)
- [ROOT-MANAGEMENT](docs/ROOT-MANAGEMENT.zh-CN.md)
- [DEFAULT-DISPLAY-DENSITY](docs/DEFAULT-DISPLAY-DENSITY.zh-CN.md)
- [PAGE-MODE-NOTIFICATION](docs/PAGE-MODE-NOTIFICATION.zh-CN.md)
- [外部内核模块归档](source-dependencies/kernel-6.18/README.md)

---

## 致谢与免责声明

- 衷心感谢 **linux-surface**、**Mesa Freedreno / Turnip**、**AOSP / Googlebook**、**Cuttlefish**、**QTI CAF** 与 **KernelSU Next** 等上游开源项目与社区开发者的贡献；本项目基于上述成果构建，各组件版权与许可归原著作权人所有。
- **开源协议**：采用分目录 / SPDX 多协议模式，上游及已标注文件保留原协议，本仓未另行标注的原创脚本与工具默认采用 MIT 协议，详见 [LICENSE](LICENSE)。
