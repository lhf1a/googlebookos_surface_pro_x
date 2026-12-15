# SQ1/SQ2 LTE：产品路径

本文档取代旧 LTE 文档中的 Radio04 donor、单机序列准入、手工移植 FSG、Java NetworkAgent 与实验观测器说明。

## 运行链路

1. `scripts/build.py` 默认启用 LTE，共用源码与运行包；非 LTE Mesa 回退保持不变。
2. 默认 EFI router 在进入 EL2 前读取本机 SMBIOS UUID。若 `EFI/SPX/LTE/<uuid>.bin` 缓存有效则直接复用；缺失或损坏时通过原生 SCM `GET_INFO` 与经 CRC 检查的主 GPT 定位并读取本机 FSG，仅在启动介质保存私有缓存，不写物理基带 NV。格式容量上限为 2 MiB。
3. `lte-unit-seed` 校验本机缓存来源、长度与 CRC 后，原子更新 RAM 中的 `/run/rmtfs/modem_fsg`，保持原 MPSS、FS1/FS2 与启动顺序。
4. IPA4.1/DPM/WDA/WDS/RMNET 提供 IPv4 数据连接。Radio AIDL（`sq2-radio`）只公布一个逻辑调制解调器、Android 卡槽 0 和端口 0，透传原生 eUICC 逻辑通道 APDU。不要把 QMI 输入编号直接上报 Android，也不要声明 DSDS 或 MEP。
5. **设置 → 网络和互联网 → SIM 与 eSIM**（或 **高级设置 → SIM 与 eSIM**）只选择物理输入：Nano-SIM 为 1，内置 eUICC 为 2。切换会中断当前卡的数据，需用户确认；基带回读成功后才写入 `/data/vendor/spx-advanced-control/sim_slot`。已插入且正在使用的实体卡不会因陈旧的 eSIM 偏好被自动切走。
6. 选择内置 eSIM 后进入 **打开 Android eSIM 管理**。唯一的配置管理服务是 `org.surface.euicc`（`SurfaceEuiccService`）。系统通过 `EuiccManager` 管理订阅，LPA 通过 `EuiccCardManager` 访问芯片。高级设置和 root 桥不处理激活码或配置文件，不提供第二条下载路径。无可用 eUICC 或原生 LPA 未挂载时不声明 eSIM 能力。

## 构建输入与限制

- UUID 仅用于标识动态缓存来源，不能随镜像分发；CRC 仅用于检测损坏。
- 私有固件、驱动模块与 Binder 链接库需由操作者提供，缺少必要输入时构建失败。
- `ipa_sq2_lab.ko` 为当前实际驱动名。
- 当前支持实体 Nano-SIM 与内置 eSIM（单活动槽切换）的 LTE IPv4 数据连接；不支持语音、SMS、IMS、5G 与 IPv6。

- 原生 LPA 与特权权限白名单必须在同一系统分区。不可用普通 APK 侧载代替。HTTPS 使用系统证书和主机名校验。不能将识别设备等同于套餐已激活；实际下载和联网需另测。
