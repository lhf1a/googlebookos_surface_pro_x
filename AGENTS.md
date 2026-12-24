# Working agreement

本文件只记录当前有效的开发约定。实现过程、单机测试和一次性排障记录留在 `git log`，不再写进仓库。
改端口前先读本文件与 [DEVELOPMENT](docs/DEVELOPMENT.md)，构建入口见 [BUILD](docs/BUILD.md)。

## 交付目标

- 同一份标准镜像要能在任意 SQ1 或 SQ2 上运行，不得要求按机器重编、改代码或替换设备专属启动包。
- 唯一默认产品线为 Hybrid：SQ1/SQ2 共用 Linux `6.18.60-sq2-android1`，Mesa GLES/Turnip + QTI gralloc/mapper5/HWC + 原生 OMX。
- 私有固件、运行库、凭据、镜像和原始日志不进 Git；仓库只存代码、配置、哈希和说明。

## SPX-PORTABLE-SQ1-SQ2：通用开发与镜像交付（最高优先级）

- **任意 SQ1/SQ2，不绑定调试样机。** 项目交付目标是同一份标准镜像可在任意 SQ1 或 SQ2 设备上运行，不得要求按每台机器重新编译、改代码或替换设备专属启动包。禁止单机身份绑定；完整规范见 `docs/DEVELOPMENT.md`。
- **禁止单机准入。** 不得以某台机器的序列号、NVMe 型号/序列、MAC、IP/SSH 地址、SSH 主机指纹、原盘 UUID/ESP 标记、Android 用户编号或历史采集 SHA 作为通用构建/正常启动的准入条件。日志和实验对象可以记录这些值，但它们不是产品运行条件。
- **按运行时硬件事实适配。** SQ1/SQ2 差异通过型号/SoC、硬件能力与运行时资源发现处理；不得固定一次启动的 phandle、eventN、cardN、节点编号或调试主机路径。硬件类别/版本 quirk 必须有硬件依据，不把某台机器的触摸测量结果推广到所有设备。
- **镜像与本机状态分离。** 通用镜像不得复制调试机的密码/shadow、SSH 私钥/主机身份、Wi-Fi 凭据、IMEI/NV/FSG 校准、用户数据或触摸校准到其他机器。设备唯一数据应由目标设备自己的存储或本机首次配置提供；显式实验室私有包必须单独标记，不能称为通用交付。
- **不撤销安全保护。** 模块/固件 ABI、构建产物完整性、真实硬件兼容性、SMMU/资源边界、screen_only/nohibernate、不可重复启动固件等保护保留。写盘前仍需动态识别本次目标盘/ESP/根源并防止误写。
- **跨设备验收，诚实标界。** 同一产物覆盖 SQ1/SQ2、默认/回退入口以及不同设备身份、容量和枚举资源的回归；旧数据升级不得破坏凭据/用户设置。

## 构建

- 入口 `python3 scripts/build.py`；摄像头、自动亮度/旋转、触控向导、Venus s2idle、双口 DP/原生多屏设置及下口需授权 ADB 为默认整包能力；保留设备已保存的 host/adb 选择。
- 不在构建或启动中新增按内容哈希、次数、时长或异常区域大小的产品门槛；保留 ABI/格式/路径/磁盘唯一性检查与真实命令失败传播。
- 源码模式必须实际重编受影响的 Image/模块；prebuilt 只允许与所选 Image 明确配对的模块，不靠改版本号冒充匹配。
- 不把未构建、未启动或未复测的候选写成已验收；构建成功不等于硬件验收。
- **统一构建证书，派生目录前先核对既有 keychain**：所有内置/自研应用与 RRO overlay——包括高级设置（`SurfaceAdvancedControl`）、触摸校验向导（`wizard.apk`）、显示设置（`SurfaceDisplaySettings`）、全部 RRO overlay，以及**后续所有可能加入的新应用/APK**（`private/advanced-control/signing.keystore`、`private/touch-calibration/signing.keystore`、`private/systemui-overlay/signing.keystore`、`private/spx-sensors/overlay.keystore`、`private/sq2-radio/local.keystore`、`private/spx-face/overlay.keystore` 及新增应用的 `private/**/*.keystore`）——必须全仓统一使用同一套既有构建证书，防止签名漂移导致保留数据 OTA 或覆盖安装失败。派生新的工作目录 / `git worktree` / 构建目录前，必须先检查已有工作目录中的 `private/**/*.keystore`，直接复用或通过对应的 `SPX_*_KEYSTORE` / `SQ2_*_KEYSTORE` 环境变量指向既有证书；禁止在未核对既有证书时放任脚本调用 `keytool -genkeypair` 生成新证书。
- **`versionCode` 变更时机与新应用打包约定**：该约束适用于全部内置/自研应用（高级设置、触摸校验向导、显示设置、RRO overlay 及后续所有新增应用/APK）——仅在构建预发布新版本、准备 GitHub Release 或用户特别声明时递增 `versionCode`；日常开发与修复提交保持当前 `versionCode` 不变，对应单测仅校验下界（如 `>= N`）而非写死单一数值；且任何新加入并拷贝到 `/vendor/app/`、`/vendor/overlay/` 或经 `pm install` 安装的 APK 均须避免保留 cpio `1970-01-01` 时间戳，确保持久 OTA 后新 Manifest、签名与 DEX 缓存可靠刷新。

## 调试纪律

- 每次硬件实验只改一个变量，先写假设、判据和停止条件；连续两次没有区分证据就换方向，而不是继续堆同一条路径。
- 先核对实际打包/运行时文件、固件、DT、模块依赖加载顺序和原始错误，再改子系统。
- 临时探针、trace 和采集器在结论后移除；正常启动路径不常驻诊断工具、持续日志或第二个 bearer owner。
- 如实报告边界：不代表 SQ1/SQ2 全体、长期功耗或休眠验收。

## 电源、休眠与显示

- 增加内核驱动桥/模块/硬件驱动后，需要测试S2idle下的正常休眠与唤醒。

## 设备与凭据

- 写盘前动态确认目标盘、ESP 标记、UUID 和 root 来源；不碰工作站系统盘，不盲删、不格式化。
- 实验室 SSH 身份、密码/shadow、Wi-Fi、FSG/NV 校准及本地签名证书/密钥（`private/**/*.keystore`、`private/ota-signing/ota-rsa-*.pem`）只留在 `private/` 且不进 Git，并需保持两地私有云端备份（无外链分享）；含身份镜像不得作为匿名公共镜像发布。

## 文档

- 只维护本文件、`README.md`/`README.zh-CN.md` 和 `docs/` 下的当前文档（索引见 README）。
- 不再新增 `HANDOFF.md`、按日期命名的历史记录或一次性调试日志；历史在 `git log`，新结论写进对应功能文档的当前状态小节。