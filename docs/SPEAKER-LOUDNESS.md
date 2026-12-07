# SQ2 Built-In Speakers: Loudness and Playback Fixes

## Playback Adaptation

`scripts/prepare-sq2-primary-audio.py` is invoked by `assemble_runtime` on the microphone-fixed donor HAL to adapt built-in playback:
- Changes PRIMARY output nominal latency to 10 ms (480 frames at 48 kHz).
- Sets the built-in playback proxy physical buffer request to at least 5760 frames (4×1440 periods).
- Sends built-in speaker playback through the donor’s synchronous ALSA start and transfer functions. The sound card controls the write rate. Microphone capture, USB, MMAP and the stub driver retain their earlier paths.
- Output patched HAL SHA256: `079c9a14fa60ce5247d2542947bd10a56db6f967d3844824319dea875f0ee078`.

The timer-driven output could acknowledge a late block without writing it. Synchronous writes wait for space in the physical PCM buffer before passing the next block to ALSA.

## Stop-Playback Mute Sequence and DSP Boot Check

- **Stop-playback mute sequence**: `patch-sq2-audio-sequencing.py --machine-only` applies only the SDM845 pre-teardown mute patch (leaving WSA881x `PRE_PMD` disabled), writing `0x7c` to mute both sides before stream stop and SoundWire rebuild, then `0xfc` in `prepare` to unmute, while keeping `pmdown_time=0` on the three playback links. See [BUILD](BUILD.md) and [IMAGE](IMAGE.md) for subsequent status.
- **EL2 DSP boot check**: `audio-drivers-start` accepts both `attached` and `running` states for the audio DSP before loading the sound card.

## Speaker Gain Defaults

- In `probe/test2/audio-speaker-route` (`enable` branch), RX7 and RX8 Digital Volume are set to **84** (**0 dB**), a +12 dB increase over the original **72** (−12 dB).
- The route uses the stock PA startup gain and enables the paired DAC, COMP and BOOST ports.

## Android speaker compressor

Android applies `DynamicsProcessing` to each active playback session routed exclusively to the built-in speakers. Its profile uses −1 dB input gain, three compressor bands and a −2 dB limiter threshold. Playback through USB, Bluetooth, or a combination of speakers and another device bypasses the default. Stopping playback releases the session effect.

The service keeps a disabled handle on the output mix during speaker playback so a global equalizer can take over. While Equalizer314 owns the mix, the service releases its session effects. When the app relinquishes control, speaker sessions regain the default. A playback app with its own session-level effect can also take control.

AudioFlinger applies track and media volume in the mixer. Reconfiguring the donor DynamicsProcessing engine can discard its stored volume. The boot helper loads an adapted effect descriptor from the audio APEX before restarting the audio services, so the mixer retains volume control across reconfiguration.

## Equalizer314 multiband compressor

Equalizer314 can attach Android DynamicsProcessing to the output mix (session 0). The WSA881x COMP ports belong to the hardware speaker route.

Positive preamp gain combined with EQ boosts can clip the speaker PCM at high media volumes. Leave enough headroom for the peak gain of the saved curve.

## Build Integration

Run `test_primary_audio_candidate.py` with `SQ2_AUDIO_DONOR` pointing at the private mic-corrected HAL to exercise the playback and capture dispatch instructions. Set `SQ2_AUDIO_BOOT_IMAGE` to the assembled initramfs when running `test_sq2_speaker_default.py` to verify the packaged route.

## Hardware Note: SQ2 `ldoe14` XOB Supply Rail

- On SQ2, RPMh `cmd-db` configures `ldoe14` (`0x43900`) as an enable-only **XOB** resource (`+0x4` ENABLE only), whereas mainline `qcom-rpmh-regulator.c` maps `ldo14` as `pmic5_pldo_lv` (VRM). Writing to non-existent `VRM_VOLTAGE` (`+0x0`) or `VRM_MODE` (`+0x8`) registers can stall RPMh AMC TCS slots.
- `patches/kernel-6.18-surface-baseline.patch` (`sc8180x-surface-pro-x.dts`) defines `vreg_l14e_1p8: ldo14` (`1800000` uV, `RPMH_REGULATOR_MODE_HPM`, `regulator-boot-on`, `regulator-always-on`), referenced by `left_spkr: speaker@0,3` and `right_spkr: speaker@0,4`; the current Hybrid 6.18.60 EL2 port keeps this DTS unchanged.
