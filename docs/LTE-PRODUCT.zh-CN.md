# SQ1/SQ2 LTE：产品路径

本文档取代旧 LTE 文档中的 Radio04 donor、单机序列准入、手工移植 FSG、Java NetworkAgent 与实验观测器说明。

## 运行链路

1. `scripts/build.py` 默认启用 LTE，共用源码与运行包；非 LTE Mesa 回退保持不变。
2. 默认 EFI router 在进入 EL2 前读取本机 SMBIOS UUID。若 `EFI/SPX/LTE/<uuid>.bin` 缓存有效则直接复用；缺失或损坏时通过原生 SCM `GET_INFO` 与经 CRC 检查的主 GPT 定位并读取本机 FSG，仅在启动介质保存私有缓存，不写物理基带 NV。格式容量上限为 2 MiB。
3. `lte-unit-seed` 校验本机缓存来源、长度与 CRC 后，原子更新 RAM 中的 `/run/rmtfs/modem_fsg`，保持原 MPSS、FS1/FS2 与启动顺序。
4. IPA4.1/DPM/WDA/WDS/RMNET 提供 IPv4 bearer；Radio AIDL（`sq2-radio`）作为唯一控制者，读取 QMI UIM 双物理卡槽状态与切换接口（`QMI_UIM_GET_SLOTS_STATUS` `0x0047` / `QMI_UIM_SWITCH_SLOT` `0x0046`，覆盖实体 Nano-SIM 与板载 eSIM/eUICC），并将当前激活卡槽（含真实 ATR、EID、ICCID 与卡状态）投影到 Android 单槽 `physicalSlotId=0`（适配 `config_num_physical_slots=1`），同时支持逻辑通道 APDU 透传（`0x0042` / `0x003B` / `0x003F`）。Android 管理 SIM、网络、APN 与移动数据；AOSP APN 表及固定来源位于 `probe/lte/overlay/`，保留用户已有 APN 编辑。
5. `/bin/spx-esim-cli` 配合 **设置 -> 网络和互联网 -> SIM 与 eSIM**（亦可从 **高级设置 -> SIM 与 eSIM** 进入，纯 Wi-Fi 版 Model 2010 自动隐藏该入口）提供实体 Nano-SIM / 内置 eSIM 卡槽切换（持久化至 `/data/vendor/spx-advanced-control/sim_slot`，开机自动恢复）与 GSMA SGP.22 eSIM 配置文件管理（芯片信息/EID、配置列表、启用/停用/删除/备注名、ES9+ SM-DP+ 下载安装与通知回传）。

## 构建输入与限制

- UUID 仅用于标识动态缓存来源，不能随镜像分发；CRC 仅用于检测损坏。
- 私有固件、驱动模块与 Binder 链接库需由操作者提供，缺少必要输入时构建失败。
- `ipa_sq2_lab.ko` 为当前实际驱动名。
- 当前支持实体 Nano-SIM 与内置 eSIM（单活动槽切换）的 LTE IPv4 数据连接；不支持语音、SMS、IMS、5G 与 IPv6。
