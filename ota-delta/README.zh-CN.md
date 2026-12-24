# Googlebook OS (Surface Pro X) 在线差分更新索引 (`ota-delta/`)

本目录存放 **ESP + super** 双分区的 HDiffPatch（方案 B）在线差分计算表与发布索引：

- `ota-index.json`：机器可读的在线更新索引（`SurfaceAdvancedControl` 高级设置自动拉取）
- `ota-index.json.sig`：使用 `private/ota-signing/ota-rsa-private.pem`（RSA-4096 + SHA-256）生成的离线签名（备份于私有网盘，客户端不强制验签）
- `DELTA-REPORT.md`：各版本差分体积与节省比例明细
- `SHA256SUMS`：全部差分包及独立升级 APK 的校验和

二进制差分包与独立升级 APK（`SurfaceAdvancedControl-v2.9.apk`）托管在 GitHub Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store)。

## 存量设备升级方式（`v1.0.0`–`v1.1.1`）

1. 下载并直接覆盖安装 `SurfaceAdvancedControl-v2.9.apk`（与内置版同签名，无需卸载、保留数据）。
2. 打开「设置 → 系统更新」（或「高级设置 → 系统更新」）。
3. 点击 **检查在线更新**：
   - 在旧内核/initramfs 上（`ota_bridge_version=1`），会自动匹配兼容的 `super-delta` / `ota-esp` 过渡包；
   - 在后续集成 `hpatchz` 的版本上（`ota_bridge_version=2`），会自动匹配 **HDiffPatch 极简差分包**（通常仅数 MB～数十 MB）。
