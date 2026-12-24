# OTA & ADB One-Click Upgrade Architecture

## 1. Core Architecture and File Inventory

### 1.1 On-Device OTA Runtime (initramfs)
- `probe/ota/spx-ota-tool.c`: Zero-dependency C11 tool statically compiled as an ARM64 ELF, providing:
  - `sha256` (file / stdin)
  - `detect` (identifies `full-img` / `gzip` / `manifest`)
  - `inspect-gpt` (parses full disk image GPT for `super` and `SQ2PROBE` offsets and sizes)
  - `extract-stream` (single-pass streaming decompression/extraction with `super` and `esp.fat` SHA-256 calculation)
  - `capabilities`, `slice-sha256`, `extract-slice` (exact offset/length slice extraction with SHA-256), `apply-delta` (`SPXDLT01` 4 KiB block-delta reconstruction), `assemble-super` (multi-slice readback-verified `super` flashing), and throttled live console progress bars via `SPX_OTA_CONSOLE` (`console-progress`)
- `/bin/hpatchz` (static ARM64 HDiffPatch applier, 712 KB, ZSTD-enabled): automatically bundled into initramfs by `scripts/full_image_ota.py` when `out/hdiffpatch-bin/aarch64/hpatchz` or `SPX_HPATCHZ_ARM64` is present, running with `-s-64m` streaming memory bounds for `HPATCH` / `HPATCH_GZ` / `super-hpatch` reconstruction.
- `probe/ota/spx-ota-stage`: Early initramfs offline updater running after `prepare-native-ssd` discovers the disk and mounts `/media/esp`, before `sq2-loop-slice` mounts `super` (skipped in Rescue Mode `sq2.rescue=1`):
  - Consumes `/media/esp/SPX-OTA-PENDING` and atomically renames it to `SPX-OTA-INPROGRESS` to prevent reboot loops
  - Supports incremental/full `manifest` `.tar.gz` (including `SUPER_MODE=delta` per-slice block deltas), `SCHEMA=2` `hpatch-delta` (including `SUPER_MODE=hpatch` / `COPY` and `HPATCH_GZ` / `HPATCH` / `COPY_ESP` ESP reconstruction), and full `.img` / `.img.gz`
  - Verifies package and source slice SHA-256s, reconstructs slices safely under `/data/ota/super-stage/`, readback-verifies `super`, syncs ESP, refreshes full `dalvik-cache` + `package_cache` when `APPLY_SUPER=1`, and writes `SPX-OTA-RESULT.txt` and `SPX-OTA-LAST.log`
  - Renders an ASCII status banner, `[Step 1/5]`..`[Step 5/5]` stage logs, live MiB/%/throughput progress bars, and error summaries directly to `/dev/console` (or `SPX_OTA_CONSOLE`), while keeping `/logs/spx-ota-stage.txt` and `SPX-OTA-LAST.log` free of terminal control codes
  - Supports `WIPE_DATA=0` (default, preserving `userdata` and touch calibration) or `WIPE_DATA=1` (clean install: wipes `userdata`, `metadata`, `misc`)
- `probe/ota/spx-ota-boot`: Background root OTA bridge daemon after Android boots:
  - Takes over `android.settings.SYSTEM_UPDATE_SETTINGS`, enabling `org.surface.advancedcontrol/.SystemUpdateActivity` and disabling conflicting update pages
  - Reports `ota_bridge_version=2` and `ota_capabilities=spxdlt01,hpatchz,esp-hpatch,super-hpatch` when `/bin/hpatchz` is executable (`ota_bridge_version=1` otherwise)
  - Handles `ota-refresh` / `ota-inspect` / `ota-install` / `ota-cancel` / `ota-clear-result` / `ota-reboot`
  - Performs online atomic ESP updates when `manifest` or `hpatch-delta` has unchanged `super` and `WIPE_DATA=0`; otherwise stages `/data/ota/pending.pkg` and writes `SPX-OTA-PENDING` for offline update on reboot
- `scripts/full_image_ota.py`: Cross-compiles `spx-ota-tool`, bundles `/bin/hpatchz` (static ARM64 ELF) when present, writes `/bin/spx-ota-{tool,stage,boot}` and `/etc/spx-ota-info` (with current `super` SHA-256), and patches `/init`.
- `probe/test2/prepare-image-ssd`: Relaxes non-`userdata` partition size checks to `<`, allowing legacy 39-partition layouts to boot the 5-partition generic initramfs after upgrade.

### 1.2 System Update UI (`SurfaceAdvancedControl.apk` v2.9 / `versionCode 11`)
- `probe/advanced-control/SystemUpdateActivity.java`, `OtaClient.java`, `OtaPolicy.java`, `OnlineOtaCatalog.java`, `OnlineOtaClient.java`
- `probe/advanced-control/AndroidManifest.xml`: Declares `android.settings.SYSTEM_UPDATE_SETTINGS` (`priority="999"`) and `INTERNET` permission
- `probe/advanced-control/MainActivity.java`, `SettingsTheme.java`, `Strings.java`, `res/values*/strings.xml`: Adds online delta update checks (`ota-delta/ota-index.json`, `gh-proxy.com` mirror toggle, HTTP Range resume, SHA-256 verification without blocking on RSA signatures), local package updates, bilingual Chinese/English UI, and keep-data vs. clean-install selection with double confirmation.
- **Standalone upgrade for existing builds**: `SurfaceAdvancedControl-v2.9.apk` is signed with the same `private/advanced-control/signing.keystore` certificate as `v1.1.1` for direct in-place installation on `v1.0.0`–`v1.1.1`. Legacy `ota_bridge_version=1` runtimes automatically select compatible `super-delta` / `ota-esp` bootstrap packages; newer `ota_bridge_version=2` runtimes with `hpatchz` automatically select compact **HDiffPatch** deltas.

### 1.3 Build and OTA Packaging Integration
- `scripts/build_ota_package.py`: Supports `--mode auto|delta|esp|full|super-delta`. Full builds generate an OTA package automatically; when `super` is unchanged, only changed ESP files and manifests are packed; `--mode super-delta` packs per-slice `SPXDLT01` block deltas (`ota-super-delta.tsv` + `payload/super-delta/*.spxdlt`) with both `1 MiB` and `4 KiB` candidate source offsets, compatible with `3,460 MiB` internal-install layouts, legacy 5-partition (`3,481 MiB`), padded 5-partition (`>= 4,096 MiB`), and 39-partition layouts.
- `scripts/build_ota_delta_catalog.py`: Runs multi-threaded workstation `hdiffz` (`-c-zstd-19-24 -p-64`) to build Scheme B (`SCHEMA=2` `hpatch-delta`) **ESP + super** delta packages (sequential chain + direct edges to latest, caching cross-base `super` slice patches) plus legacy `SPXDLT01` bootstrap packages; verifies every target file/slice with host `hpatchz -s-64m` and emits `ota-delta/ota-index.json`, `ota-index.json.sig` (RSA-4096), `DELTA-REPORT.md`, and `SHA256SUMS`.
- `scripts/track_mica_ota.py`, `scripts/prepare_mica_ota_base.py`, and `configs/mica-ota-chain.json`: Track the official `mica` OTA chain (pinned `16471258/273.R1 -> 16693588/276.R5 -> 16833189/286.R2 -> 17068098/301.R2`), reconstruct and SHA-256-verify all 6 stock partitions, trim the Dell-only `/vendor/etc/recovery/ota_recovery.img` (119.7 MiB on `301.R2`), and pack `_a` slices with `4 KiB` alignment (starting at `1 MiB`) so `301.R2` compacts to `3,460 MiB <= 3,460 MiB`, exporting `desktop-services.jar`, `services.jar`, and `vendor_build.prop` for `scripts/build.py full-image --mica-ota-base <dir>`.
- `scripts/full_image.py` & `scripts/build-lts.py`: `build.py full-image` generates `ota/` artifacts by default; passing `--mica-ota-base <dir>` automatically re-patches the pinned target (`301.R2`) JARs/props, reserves `4,096 MiB` GPT `super` headroom on fresh images (while recording the actual compacted `super_payload_bytes` `3,460 MiB` floor in manifests and `/etc/sq2-ssd-partitions`, and `spx-internal-install` preserves the full source `super` capacity with a `>= 4,096 MiB` floor), and emits a `super-delta` OTA archive; standalone packaging runs via `python3 scripts/build.py ota --mode super-delta ...`.

### 1.4 PC Root ADB One-Click Upgrade Scripts
- Windows PowerShell: `tools/Upgrade-GooglebookViaAdb.ps1` + launcher `tools/Upgrade-GooglebookViaAdb.cmd`
- Linux POSIX sh: `tools/upgrade-googlebook-via-adb.sh`
- Capabilities:
  - Supports `.img.gz` / `.img` / `.tar.gz`, auto-detecting package type and parsing GPT / manifest
  - Supports keeping data or clean install (`-WipeData` / `--wipe-data`)
  - Checks target device `super` capacity and `/data` free space; rejects ESP-only delta packages on legacy builds lacking `/etc/spx-ota-info`
  - Reuses already-verified `/data/ota/pending.pkg` on device, skipping duplicate `adb push` on `check-staged-pkg` hit
  - **Dual-boot-safe GRUB repair (`ensure_grub_boots_sq2nat`)**: Backs up and clears residual `EFI/BOOT/grubenv`; preserves Windows entries intact when `bootmgfw.efi` is present while updating to `/EFI/SQ2Nat/start.efi`; backs up single-OS legacy menus to `EFI/BOOT/grub.cfg.ota-bak` and updates to `/EFI/SQ2Nat/start.efi`.

---

## 2. Release & Online Delta Publishing Workflow

Releases follow a **"major full + minor delta"** model. The delta calculation table lives in `ota-delta/` on `main`, while binary delta archives and the standalone updater APK are hosted under GitHub Release [`ota-delta-store`](https://github.com/lhf1a/googlebookos_surface_pro_x/releases/tag/ota-delta-store).

### 2.1 Major / Base Anchor Releases (`1.x.0` or upstream `mica` `super` change)
1. Run a full build: `python3 scripts/build.py full-image --mica-ota-base <dir> ...` producing `generic.img.gz`, `ota-full`, `ota-super-delta`, `ota-esp`, `BUILD-INFO.json`, and `SHA256SUMS`.
2. Publish full artifacts to the version's GitHub Release and cloud drives (Google Drive / Baidu Pan; `.img.gz` and `ota-full` exceed GitHub's 2 GiB asset limit).
3. Register the new version and edges in `scripts/build_ota_delta_catalog.py` (`VERSIONS_META`, `MICA_BASE_DIRS`, `DELTA_EDGES`).
4. Run the 64-thread delta builder and round-trip verifier:
   ```sh
   python3 scripts/build_ota_delta_catalog.py --threads 64
   ```
   Pass `--standalone-apk <path>` when updating `SurfaceAdvancedControl.apk`.
5. Upload the generated `surface-pro-x-6.18-hybrid-hpatch-*.tar.gz`, updated `SHA256SUMS` (and updated APK if any) to Release `ota-delta-store` (skip `.idsig`, confirm not left as draft).
6. Commit and push only `ota-delta/` and the relevant code changes to `main`.

### 2.2 Minor / Patch Releases (`1.x.y`, `y > 0`, `super` unchanged)
1. No need to publish 3.5 GiB full images or 3.2 GiB `ota-full`; produce the updated `ota-esp-<version>.tar.gz` (with `bin/hpatchz` bundled in initramfs).
2. Add the version entry and sequential/direct edges in `scripts/build_ota_delta_catalog.py`.
3. Run `python3 scripts/build_ota_delta_catalog.py --threads 64` to generate compact HDiffPatch deltas, verify every output via `hpatchz -s-64m`, refresh `ota-delta/ota-index.json`, and re-sign `ota-index.json.sig` (RSA-4096).
4. Upload only the new delta archives and updated `SHA256SUMS` (`--clobber`) to Release `ota-delta-store`.
5. Commit and push `ota-delta/` (plus code changes) to `main`; devices immediately pick up the update under **Settings → System update**.

### 2.3 Pre-Publish Verification Checklist
- Run `python3 -m unittest tests/test_ota_system.py tests/test_advanced_control.py tests/test_ota_delta_online.py` (all passing).
- Verify Java `OnlineOtaCatalog` against the real `ota-delta/ota-index.json` for every supported version across both `bridge v1` and `bridge v2 + hpatchz`.
- Confirm `gh release view ota-delta-store --json isDraft` is `false`, all asset states are `uploaded` with exact byte counts matching `ota-index.json`, and verify live HTTP `200`/`206` responses on `ota-index.json` and the new assets.
- When releasing a new standalone `SurfaceAdvancedControl.apk`, bump `versionCode`/`versionName` per `AGENTS.md` and verify `apksigner verify --print-certs` matches the existing built-in certificate.

### 2.4 Keystore & RSA Key Hygiene
- `private/ota-signing/ota-rsa-{private,public}.pem` and all app `.keystore`/`.jks` files stay strictly inside gitignored `private/`.
- All keypairs are backed up privately to Google Drive `surface_pro_x_gbos_private_keys` (owner-only) and Baidu Pan `/surface_pro_x_gbos_private_keys` (no share links); update both private backups whenever rotating or adding keys.

---

## 3. Key Build Notes

- `--boot-gnu-efi` must point to compatible revision `aeee48d838d40e8ef787748d5dc066ea2fb99dbe` to avoid PE32+ shim magic errors from older `gnu-efi`.
- Keep Turnip runtime libraries clean (`vulkan.freedreno.so`, `libdrm.so`), and pass the signing keystore and full camera/sensor input directories.
- Ensure `out/hdiffpatch-bin/aarch64/hpatchz` (or `SPX_HPATCHZ_ARM64`) is present as a static ARM64 ELF when building images with built-in HDiffPatch OTA support.
