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

## Release Workflow (`1.x.0` Full + `1.x.y` Delta)

- **Major / base changes (`1.x.0`)**: Build and publish full images (cloud drives) and version Release → register version & edges in `scripts/build_ota_delta_catalog.py` → run `python3 scripts/build_ota_delta_catalog.py --threads 64` → upload delta assets & updated `SHA256SUMS` to `ota-delta-store` (ensure `isDraft=false`) → commit & push `ota-delta/`.
- **Minor / patch releases (`1.x.y`, `super` unchanged)**: Skip 3.5 GiB disk images / 3.2 GiB `ota-full`; build updated `ota-esp` → add entry & edges in `VERSIONS_META` / `DELTA_EDGES` → run `--threads 64` to generate & verify compact deltas → upload only new delta packages & `SHA256SUMS` to `ota-delta-store` → commit & push `ota-delta/`.

See [docs/OTA-HANDOFF.md](../docs/OTA-HANDOFF.md) for the full release workflow, verification checklist, and private key backup policy.
