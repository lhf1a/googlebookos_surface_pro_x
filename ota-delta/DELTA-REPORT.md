# ESP + super HDiffPatch 差分计算表 / Delta Calculation Report

- **生成时间 / Generated**: `2026-12-24T07:26:19Z`
- **算力平台 / Workstation**: `AMD Ryzen Threadripper PRO 7975WX 32-Cores (64 threads)`
- **差分引擎 / Engine**: `HDiffPatch hdiffz v5.1.3` (`-c-zstd-19-24 -p-64`) + static ARM64 `hpatchz` (`-s-64m`)
- **最新版本 / Latest**: `v1.1.1`

## 版本基线 / Version Baselines

| Version | Commit | Date | Mica Base | Super Align | Super Bytes | Super SHA-256 (prefix) | ESP Archive Size |
| :--- | :--- | :--- | :--- | ---: | ---: | :--- | ---: |
| `v1.0.0` | `2e6aaf6` | `2026-11-27` | `286.R2` | `1048576` | 3460.00 MiB | `8566a3312a5493a9…` | 309.50 MiB |
| `v1.0.1` | `107b41e` | `2026-12-03` | `286.R2` | `1048576` | 3460.00 MiB | `8566a3312a5493a9…` | 309.57 MiB |
| `v1.0.2` | `f1f7a0c` | `2026-12-10` | `286.R2` | `1048576` | 3460.00 MiB | `8566a3312a5493a9…` | 310.05 MiB |
| `v1.0.5` | `7cc9bb6` | `2026-12-16` | `286.R2` | `1048576` | 3460.00 MiB | `8566a3312a5493a9…` | 329.76 MiB |
| `v1.1.0` | `e2661c4` | `2026-12-22` | `301.R2` | `1048576` | 3462.00 MiB | `9f0fa13e946d262b…` | 329.84 MiB |
| `v1.1.1` | `899467c` | `2026-12-24` | `301.R2` | `4096` | 3460.00 MiB | `d0e1aba815ef1b7c…` | 312.73 MiB |

## 方案 B 差分包体积 / HDiffPatch Delta Packages (ESP + super)

| From → To | Super Mode | ESP Payload | Super Payload | Total Delta `.tar.gz` | Legacy Size (ESP/Full) | Savings | SHA-256 (prefix) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| `v1.0.0 → v1.0.1` | `none` | 4.55 MiB | 0.00 MiB | **4.55 MiB** | 309.57 MiB | **98.5%** | `7e262c0898a48cc8…` |
| `v1.0.1 → v1.0.2` | `none` | 4.44 MiB | 0.00 MiB | **4.45 MiB** | 310.05 MiB | **98.6%** | `ea271bca04cb24aa…` |
| `v1.0.2 → v1.0.5` | `none` | 24.98 MiB | 0.00 MiB | **21.53 MiB** | 329.76 MiB | **93.5%** | `8ed2454a924a5e1a…` |
| `v1.0.5 → v1.1.0` | `hpatch` | 11.37 MiB | 141.79 MiB | **153.16 MiB** | 3450.00 MiB | **95.6%** | `7715bf8adf6e7508…` |
| `v1.1.0 → v1.1.1` | `hpatch` | 5.13 MiB | 0.00 MiB | **5.14 MiB** | 3270.00 MiB | **99.8%** | `c4c0ffc26509b8c1…` |
| `v1.0.0 → v1.1.1` | `hpatch` | 16.49 MiB | 141.79 MiB | **154.91 MiB** | 3450.00 MiB | **95.5%** | `a5ab94a4141c9569…` |
| `v1.0.1 → v1.1.1` | `hpatch` | 16.56 MiB | 141.79 MiB | **154.98 MiB** | 3450.00 MiB | **95.5%** | `54716fd63726de9d…` |
| `v1.0.2 → v1.1.1` | `hpatch` | 16.47 MiB | 141.79 MiB | **154.89 MiB** | 3450.00 MiB | **95.5%** | `9c13ccfea665285f…` |
| `v1.0.5 → v1.1.1` | `hpatch` | 10.89 MiB | 141.79 MiB | **152.69 MiB** | 3450.00 MiB | **95.6%** | `cced6f8d8e1d3784…` |

## 存量设备过渡包（v1.0.0–v1.1.1 安装新版 APK 后自动选用）

| From | Mode | Package | Size |
| :--- | :--- | :--- | ---: |
| `v1.0.0, v1.0.1, v1.0.2, v1.0.5` | `super-delta` | `surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.1.tar.gz` | 654.37 MiB |
| `v1.1.0` | `super-delta` | `surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.0-to-v1.1.1.tar.gz` | 312.74 MiB |
| `v1.1.1` | `esp` | `surface-pro-x-6.18-hybrid-ota-esp-v1.1.1.tar.gz` | 312.73 MiB |
