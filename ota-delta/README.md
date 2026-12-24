# Googlebook OS (Surface Pro X) Online Delta OTA Catalog (`ota-delta/`)

This folder stores the HDiffPatch (Scheme B) **ESP + super** delta calculation table and index:

- `ota-index.json`: Machine-readable catalog consumed by `SurfaceAdvancedControl`
- `ota-index.json.sig`: RSA-4096 SHA-256 signature (keypair backed up privately; client does not enforce signature checks)
- `DELTA-REPORT.md`: Per-edge delta sizes and bandwidth savings
- `SHA256SUMS`: Checksums for all delta packages and the standalone updater APK

Binary delta archives and the standalone updater APK (`SurfaceAdvancedControl-v2.9.apk`) are hosted under GitHub Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store).

## Existing Devices (`v1.0.0`–`v1.1.1`)

1. Install `SurfaceAdvancedControl-v2.9.apk` over the built-in app (same signing certificate, no uninstall needed).
2. Open **Settings → System update** (or **Advanced Settings → System update**).
3. Tap **Check for updates**:
   - Legacy runtimes (`ota_bridge_version=1`) automatically receive a compatible `super-delta` / `ota-esp` bootstrap package.
   - Runtimes with built-in `hpatchz` (`ota_bridge_version=2`) automatically receive compact **HDiffPatch** deltas.
