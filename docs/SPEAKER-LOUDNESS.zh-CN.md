# SQ2 内置扬声器：响度与播放修复

## 播放适配

`scripts/prepare-sq2-primary-audio.py` 由 `assemble_runtime` 在麦克风修正版 donor HAL 上调用，用于适配内置播放：
- 将 PRIMARY 输出名义延迟改为 10 ms（48 kHz 下 480 帧）。
- 将内置播放代理的物理缓冲请求设为至少 5760 帧（默认四周期为 4×1440 帧）。
- 内置扬声器使用供体 HAL 已有的同步 ALSA 起播和写入函数，由声卡决定写入节奏。麦克风采集、USB、MMAP 和模拟输出继续使用原有路径。
- 输出修补 HAL SHA256：`079c9a14fa60ce5247d2542947bd10a56db6f967d3844824319dea875f0ee078`。

原有输出由软件计时器控制，写入延迟时可能直接将整块音频标为已处理。同步写入会等待实体 PCM 缓冲出现空间，再将下一块音频交给 ALSA。

## 停播静音顺序与 DSP 启动检查

- **停播静音顺序**：`patch-sq2-audio-sequencing.py --machine-only` 仅启用 SDM845 停流前静音补丁（不启用 WSA881x `PRE_PMD`），在断流与重建 SoundWire 前向两侧写 `0x7c` 静音，随后由原 `prepare` 写 `0xfc` 开声，三个 playback link 保持 `pmdown_time=0`。后续状态见 [BUILD](BUILD.zh-CN.md) 与 [IMAGE](IMAGE.zh-CN.md)。
- **EL2 DSP 启动检查**：`audio-drivers-start` 在加载声卡前同时接受音频 DSP 的 `attached` 与 `running` 状态。

## 扬声器增益默认值

- `probe/test2/audio-speaker-route` 的 `enable` 分支将 RX7/RX8 Digital Volume 设为 **84**（**0 dB**），相比原始 **72**（−12 dB）提高 12 dB。
- 路由使用原有的功放启动增益，并启用左右两侧的 DAC、COMP 和 BOOST 端口。

## Android 内置扬声器压缩器

Android 会对仅输出到内置扬声器的每个活动播放会话启用 `DynamicsProcessing`。默认配置使用 −1 dB 输入增益、三段压缩和 −2 dB 限幅阈值。输出到 USB、蓝牙或同时输出到扬声器与其他设备的会话会旁路此配置。停止播放后，服务会释放该会话的效果。

扬声器播放期间，服务在全局混音上保留一个未启用的效果句柄，以便识别全局均衡器接管。Equalizer314 接管混音时，服务会释放各会话的默认效果。应用交还控制权后，扬声器会话会恢复默认配置。播放应用也可以为自己的会话接管效果。

AudioFlinger 在混音器中应用音轨和媒体音量。原版 DynamicsProcessing 重建处理引擎时可能丢失已保存的音量。启动脚本在重启音频服务前，从音频 APEX 路径加载调整了效果描述符的库，使混音器在效果重新配置时也能保持音量。

## Equalizer314 多段压缩器

Equalizer314 可以将 Android DynamicsProcessing 挂载到全局混音（会话 0）。WSA881x 的 COMP 端口属于硬件扬声器路由。

前级和均衡器同时提升增益时，高媒体音量下的扬声器 PCM 输出可能发生削波。应根据已保存曲线的峰值增益预留余量。

## 构建集成

运行 `test_primary_audio_candidate.py` 时，用 `SQ2_AUDIO_DONOR` 指向私有麦克风修正版 HAL，可验证播放和采集的分支指令。运行 `test_sq2_speaker_default.py` 时，用 `SQ2_AUDIO_BOOT_IMAGE` 指向最终组装的 initramfs，可核对已打包的扬声器路由。

## 硬件备注：SQ2 `ldoe14` XOB 供电轨

- 在 SQ2 上，RPMh `cmd-db` 将 `ldoe14`（`0x43900`）配置为仅支持使能位的 **XOB** 资源（仅存在 `+0x4` ENABLE），而主线 `qcom-rpmh-regulator.c` 将 `ldo14` 映射为 `pmic5_pldo_lv`（VRM 类型）；向不存在的 `VRM_VOLTAGE`（`+0x0`）或 `VRM_MODE`（`+0x8`）写入可能导致 RPMh AMC TCS 槽位卡死。
- `patches/kernel-6.18-surface-baseline.patch`（`sc8180x-surface-pro-x.dts`）定义了 `vreg_l14e_1p8: ldo14`（`1800000` uV、`RPMH_REGULATOR_MODE_HPM`、`regulator-boot-on`、`regulator-always-on`），由 `left_spkr: speaker@0,3` 与 `right_spkr: speaker@0,4` 引用；当前 Hybrid 6.18.60 EL2 端口保持该 DTS 不变。
