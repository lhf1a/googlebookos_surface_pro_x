#!/usr/bin/env python3
"""Build Scheme B (HDiffPatch) ESP + super delta OTA catalog on a multi-core workstation.

Generates:
  - Sequential & direct-to-latest hpatch-delta `.tar.gz` packages (SCHEMA=2)
  - Cached 64-thread HDiffPatch diffs across mica super bases (286.R2 -> 301.R2)
  - Legacy-compatible SPXDLT01 super-delta package for v1.1.0 -> v1.1.1
  - Machine-readable `ota-delta/ota-index.json` + RSA signature `ota-index.json.sig`
  - Human-readable `ota-delta/DELTA-REPORT.md`, `README.md`, `README.zh-CN.md`, `SHA256SUMS`

Every generated HDiffPatch package is round-trip verified with host `hpatchz -s-64m`
against the real source ESP and super slices, asserting exact SHA-256 matches.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))

from build_ota_package import build_ota_package, is_preserved_esp_path, sha256_file
from disk_image import compact_super_slices_from_dir, compute_super_sha256_from_files
from kernel_baseline import policy

CHUNK = 8 * 1024 * 1024
SLICE_ORDER = ('system_a', 'vendor_a', 'product_a', 'system_ext_a', 'system_dlkm_a', 'vendor_dlkm_a')
REPO_SLUG = 'lhf1a/googlebookos_surface_pro_x'
DELTA_RELEASE_TAG = 'ota-delta-store'
GH_RELEASE_BASE = f'https://github.com/{REPO_SLUG}/releases/download'
RAW_INDEX_URL = f'https://raw.githubusercontent.com/{REPO_SLUG}/main/ota-delta/ota-index.json'

DEFAULT_HDIFFZ = ROOT / 'out/hdiffpatch-bin/x86_64/hdiffz'
DEFAULT_HPATCHZ = ROOT / 'out/hdiffpatch-bin/x86_64/hpatchz'
DEFAULT_PRIV_KEY = ROOT / 'private/ota-signing/ota-rsa-private.pem'
DEFAULT_PUB_KEY = ROOT / 'private/ota-signing/ota-rsa-public.pem'

# Historical version table (ordered oldest -> newest).
VERSIONS_META = [
    {
        'version': 'v1.0.0',
        'commit': '2e6aaf6',
        'release_date': '2026-11-27',
        'mica_base': '286.R2',
        'mica_build': '16833189',
        'super_align': 1048576,
        'super_bytes': 3628072960,
        'esp_archive_local': ROOT / 'out/ota-delta-work/inputs/v1.0.0/surface-pro-x-6.18-hybrid-ota-esp-v1.0.0.tar.gz',
        'changelog_zh': '首个正式版，Android 17 (286.R2) + Linux 6.18.60',
        'changelog_en': 'Initial stable release, Android 17 (286.R2) + Linux 6.18.60',
        'min_ota_runtime': 'v1.0.0',
    },
    {
        'version': 'v1.0.1',
        'commit': '107b41e',
        'release_date': '2026-12-03',
        'mica_base': '286.R2',
        'mica_build': '16833189',
        'super_align': 1048576,
        'super_bytes': 3628072960,
        'esp_archive_local': ROOT / 'out/ota-delta-work/inputs/v1.0.1/surface-pro-x-6.18-hybrid-ota-esp-v1.0.1.tar.gz',
        'changelog_zh': '修复与稳定性更新（沿用 286.R2 底包）',
        'changelog_en': 'Fixes and stability updates (same 286.R2 base)',
        'min_ota_runtime': 'v1.0.0',
    },
    {
        'version': 'v1.0.2',
        'commit': 'f1f7a0c',
        'release_date': '2026-12-10',
        'mica_base': '286.R2',
        'mica_build': '16833189',
        'super_align': 1048576,
        'super_bytes': 3628072960,
        'esp_archive_local': ROOT / 'out/ota-delta-work/inputs/v1.0.2/surface-pro-x-6.18-hybrid-ota-esp-v1.0.2.tar.gz',
        'changelog_zh': '稳定性与驱动优化（沿用 286.R2 底包）',
        'changelog_en': 'Stability and driver improvements (same 286.R2 base)',
        'min_ota_runtime': 'v1.0.0',
    },
    {
        'version': 'v1.0.5',
        'commit': '7cc9bb6',
        'release_date': '2026-12-16',
        'mica_base': '286.R2',
        'mica_build': '16833189',
        'super_align': 1048576,
        'super_bytes': 3628072960,
        'esp_archive_local': ROOT / 'out/release-v1.0.5-20261216/v1.0.5/surface-pro-x-6.18-hybrid-ota-esp-v1.0.5.tar.gz',
        'changelog_zh': '集成三层安全加固、原生 eSIM 管理、GNSS 与前后摄切换修复',
        'changelog_en': '3-layer hardening, native eSIM LPA, GNSS ordering and camera switching fixes',
        'min_ota_runtime': 'v1.0.0',
    },
    {
        'version': 'v1.1.0',
        'commit': 'e2661c4',
        'release_date': '2026-12-22',
        'mica_base': '301.R2',
        'mica_build': '17068098',
        'super_align': 1048576,
        'super_bytes': 3630170112,
        'esp_archive_local': ROOT / 'out/release-v1.1.0-20261222/v1.1.0/surface-pro-x-6.18-hybrid-ota-esp-v1.1.0.tar.gz',
        'changelog_zh': '底包升级至 301.R2 (安全补丁 2026-12-01)、默认 QCOM Vulkan、SQ2 性能与传感器修复',
        'changelog_en': 'Base updated to 301.R2 (2026-12-01 patch), QCOM Vulkan default, SQ2 perf & sensors fix',
        'min_ota_runtime': 'v1.0.0',
    },
    {
        'version': 'v1.1.1',
        'commit': '899467c',
        'release_date': '2026-12-24',
        'mica_base': '301.R2',
        'mica_build': '17068098',
        'super_align': 4096,
        'super_bytes': 3628072960,
        'esp_archive_local': ROOT / 'out/release-v1.1.1-20261224/v1.1.1/surface-pro-x-6.18-hybrid-ota-esp-v1.1.1.tar.gz',
        'changelog_zh': '4 KiB 紧缩打包修复 3460 MiB 盘升级、SQ1 型号显示修复、触控 RT 管线优化与 OTA 预检加固',
        'changelog_en': '4 KiB super packing for 3460 MiB upgrades, SQ1 SoC label fix, touch RT perf & OTA preflight',
        'min_ota_runtime': 'v1.0.0',
    },
]

MICA_BASE_DIRS = {
    '286.R2': ROOT / 'private/mica-ota-base-286r2/target_slices',
    '301.R2': ROOT / 'private/mica-ota-base-301r2/target_slices',
}

DELTA_EDGES = [
    # Sequential edges
    ('v1.0.0', 'v1.0.1'),
    ('v1.0.1', 'v1.0.2'),
    ('v1.0.2', 'v1.0.5'),
    ('v1.0.5', 'v1.1.0'),
    ('v1.1.0', 'v1.1.1'),
    # Direct jump edges to latest (v1.1.1)
    ('v1.0.0', 'v1.1.1'),
    ('v1.0.1', 'v1.1.1'),
    ('v1.0.2', 'v1.1.1'),
    ('v1.0.5', 'v1.1.1'),
]

# Legacy baseline archives attached to GitHub Releases (for standalone APK on bridge_version=1).
LEGACY_ESP_RELEASES = {
    'v1.0.5': (
        'surface-pro-x-6.18-hybrid-ota-esp-v1.0.5.tar.gz',
        ROOT / 'out/release-v1.0.5-20261216/v1.0.5/surface-pro-x-6.18-hybrid-ota-esp-v1.0.5.tar.gz',
    ),
    'v1.1.0': (
        'surface-pro-x-6.18-hybrid-ota-esp-v1.1.0.tar.gz',
        ROOT / 'out/release-v1.1.0-20261222/v1.1.0/surface-pro-x-6.18-hybrid-ota-esp-v1.1.0.tar.gz',
    ),
    'v1.1.1': (
        'surface-pro-x-6.18-hybrid-ota-esp-v1.1.1.tar.gz',
        ROOT / 'out/release-v1.1.1-20261224/v1.1.1/surface-pro-x-6.18-hybrid-ota-esp-v1.1.1.tar.gz',
    ),
}


def human_mib(b):
    return f'{b / 1048576.0:.2f} MiB'


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def gunzip_to_file(gz_path, out_path):
    """Stream-decompress gzip file to out_path and return (raw_bytes, raw_sha256)."""
    h = hashlib.sha256()
    total = 0
    with gzip.open(gz_path, 'rb') as fin, Path(out_path).open('wb') as fout:
        while True:
            buf = fin.read(CHUNK)
            if not buf:
                break
            fout.write(buf)
            h.update(buf)
            total += len(buf)
    return total, h.hexdigest()


def extract_esp_from_ota_tar(ota_tar_gz, out_dir):
    """Extract logical ESP tree from an ota-esp-*.tar.gz (expanding deduplicated ota-files.tsv)."""
    out_dir = Path(out_dir)
    if (out_dir / '.extracted-ok').is_file():
        return out_dir / 'esp'
    if out_dir.exists():
        shutil.rmtree(out_dir)
    raw_dir = out_dir / 'raw'
    esp_dir = out_dir / 'esp'
    raw_dir.mkdir(parents=True)
    esp_dir.mkdir(parents=True)

    with tarfile.open(ota_tar_gz, 'r:gz') as tar:
        tar.extractall(raw_dir)

    tsv = raw_dir / 'ota-files.tsv'
    for line in tsv.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        if parts[0] != 'PUT':
            continue
        dst_rel, blob_rel, expected_sha = parts[1], parts[2], parts[3]
        src = raw_dir / blob_rel
        dst = esp_dir / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        got = sha256_file(dst)
        if got != expected_sha:
            raise ValueError(f'SHA mismatch extracting {dst_rel} from {ota_tar_gz}: {got} != {expected_sha}')

    (out_dir / '.extracted-ok').write_text('ok\n', encoding='utf-8')
    shutil.rmtree(raw_dir)
    return esp_dir


def collect_esp_map(esp_dir):
    esp_dir = Path(esp_dir)
    out = {}
    for p in sorted(esp_dir.rglob('*')):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(esp_dir).as_posix()
        if is_preserved_esp_path(rel):
            continue
        out[rel] = {
            'path': p,
            'bytes': p.stat().st_size,
            'sha256': sha256_file(p),
        }
    return out


def add_bytes_to_tar(tar, arcname, data):
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mode = 0o644
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = 'root'
    info.gname = 'root'
    tar.addfile(info, io.BytesIO(data))


def add_file_to_tar(tar, arcname, path):
    path = Path(path)
    info = tarfile.TarInfo(name=arcname)
    info.size = path.stat().st_size
    info.mode = 0o644
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = 'root'
    info.gname = 'root'
    with path.open('rb') as f:
        tar.addfile(info, f)


def run_hdiff(hdiffz_bin, hpatchz_bin, old_path, new_path, out_patch, threads=64, mem_mode=False, verify=True):
    """Run hdiffz with ZSTD compression and verify round-trip with hpatchz -s-64m."""
    old_path = Path(old_path)
    new_path = Path(new_path)
    out_patch = Path(out_patch)
    out_patch.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(hdiffz_bin),
        '-m-4' if mem_mode else '-s-64',
        f'-p-{threads}',
        '-c-zstd-19-24',
        '-f',
        str(old_path),
        str(new_path),
        str(out_patch),
    ]
    t0 = time.monotonic()
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f'hdiffz failed ({old_path} -> {new_path}):\n{res.stderr}\n{res.stdout}')
    dt = time.monotonic() - t0
    if verify:
        with tempfile.TemporaryDirectory(prefix='hpatch-verify-') as td:
            rebuilt = Path(td) / 'rebuilt'
            vres = subprocess.run(
                [str(hpatchz_bin), '-s-64m', '-f', str(old_path), str(out_patch), str(rebuilt)],
                capture_output=True, text=True,
            )
            if vres.returncode != 0:
                raise RuntimeError(f'hpatchz verify failed:\n{vres.stderr}\n{vres.stdout}')
            want = sha256_file(new_path)
            got = sha256_file(rebuilt)
            if want != got:
                raise ValueError(f'hpatchz SHA mismatch for {new_path.name}: {got} != {want}')
    return out_patch.stat().st_size, dt


def compute_super_hpatch_cache(hdiffz_bin, hpatchz_bin, cache_dir, src_base, dst_base, threads=64):
    """Compute & cache 6-slice HDiffPatch files between two mica bases (e.g. 286.R2 -> 301.R2)."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    src_dir = MICA_BASE_DIRS[src_base]
    dst_dir = MICA_BASE_DIRS[dst_base]
    meta_file = cache_dir / f'{src_base}_to_{dst_base}.json'
    if meta_file.is_file():
        cached = json.loads(meta_file.read_text(encoding='utf-8'))
        if all((cache_dir / e['patch_file']).is_file() for e in cached['slices']):
            print(f'[cache hit] super hpatch {src_base} -> {dst_base}')
            return cached

    print(f'[compute] super hpatch {src_base} -> {dst_base} using {threads} threads...')
    entries = []
    for sname in SLICE_ORDER:
        sp = src_dir / f'{sname}.img'
        dp = dst_dir / f'{sname}.img'
        if not sp.is_file() or not dp.is_file():
            raise FileNotFoundError(f'Missing slice {sname} for {src_base} -> {dst_base}')
        s_sha = sha256_file(sp)
        d_sha = sha256_file(dp)
        patch_name = f'{src_base}_to_{dst_base}_{sname}.hdiff'
        patch_path = cache_dir / patch_name
        # Use memory mode for slices <= 1.2 GiB for best compression; streaming -s-64 for product_a (~2 GiB)
        # Wait: workstation has 62 GiB RAM, so -m-4 works even on 1.97 GiB product_a cleanly and yields smaller diffs!
        p_bytes, dt = run_hdiff(
            hdiffz_bin, hpatchz_bin, sp, dp, patch_path,
            threads=threads, mem_mode=True, verify=True,
        )
        print(f'  slice {sname}: {human_mib(dp.stat().st_size)} -> {human_mib(p_bytes)} ({dt:.1f}s) VERIFIED')
        entries.append({
            'slice': sname,
            'src_bytes': sp.stat().st_size,
            'src_sha256': s_sha,
            'dst_bytes': dp.stat().st_size,
            'dst_sha256': d_sha,
            'patch_file': patch_name,
            'patch_bytes': p_bytes,
            'seconds': round(dt, 2),
        })
    result = {'src_base': src_base, 'dst_base': dst_base, 'slices': entries}
    meta_file.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def slice_offsets_for(slices_dir, align):
    mib = 1048576
    cursor = mib
    out = {}
    for name in SLICE_ORDER:
        p = Path(slices_dir) / f'{name}.img'
        off = ((cursor + align - 1) // align) * align
        out[name] = off
        cursor = off + p.stat().st_size
    return out


def candidate_offsets_csv(src_base, slice_name):
    sdir = MICA_BASE_DIRS[src_base]
    offs = []
    for align in (1048576, 4096):
        o = slice_offsets_for(sdir, align)[slice_name]
        if o not in offs:
            offs.append(o)
    return ','.join(str(x) for x in offs)


def compute_esp_hpatch_plan(hdiffz_bin, hpatchz_bin, src_esp_map, dst_esp_map, work_dir, threads=32, raw_cache=None):
    """Build ESP hpatch plan + payload files with deduplication (COPY_ESP) and HPATCH_GZ for initramfs."""
    work_dir = Path(work_dir)
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    raw_cache = raw_cache if raw_cache is not None else {}

    tsv_lines = []
    payload_files = []  # (arcname, local_path)
    stats = []
    emitted_by_sha = {}  # dst_sha -> first emitted dst_rel (for COPY_ESP)
    changed_rels = [r for r in sorted(dst_esp_map) if src_esp_map.get(r, {}).get('sha256') != dst_esp_map[r]['sha256']]
    deleted_rels = [r for r in sorted(src_esp_map) if r not in dst_esp_map]

    for rel in changed_rels:
        dst_info = dst_esp_map[rel]
        dst_sha = dst_info['sha256']
        dst_bytes = dst_info['bytes']
        dst_path = dst_info['path']

        # Deduplicate identical files already emitted earlier in this TSV (e.g. SQ2Res/initramfs == SQ2Nat/initramfs).
        if dst_sha in emitted_by_sha:
            ref_rel = emitted_by_sha[dst_sha]
            tsv_lines.append(f'COPY_ESP\t{rel}\t{ref_rel}\t{dst_sha}\t{dst_bytes}\t-\t-\t-\n')
            stats.append({'action': 'COPY_ESP', 'path': rel, 'from': ref_rel, 'dst_bytes': dst_bytes, 'payload_bytes': 0})
            continue

        emitted_by_sha[dst_sha] = rel
        safe_key = rel.replace('/', '__')

        if rel.endswith('.gz') and rel in src_esp_map and dst_bytes >= 1024 * 1024:
            # Decompress both old & new gzip (cached) and run HDiffPatch on the uncompressed cpio!
            src_info = src_esp_map[rel]
            if src_info['sha256'] not in raw_cache:
                p_raw = work_dir.parent / 'raw-cache' / f'{src_info["sha256"]}.raw'
                p_raw.parent.mkdir(parents=True, exist_ok=True)
                if not p_raw.is_file():
                    sz, sh = gunzip_to_file(src_info['path'], p_raw)
                else:
                    sz, sh = p_raw.stat().st_size, sha256_file(p_raw)
                raw_cache[src_info['sha256']] = (p_raw, sz, sh)
            if dst_sha not in raw_cache:
                p_raw = work_dir.parent / 'raw-cache' / f'{dst_sha}.raw'
                p_raw.parent.mkdir(parents=True, exist_ok=True)
                if not p_raw.is_file():
                    sz, sh = gunzip_to_file(dst_path, p_raw)
                else:
                    sz, sh = p_raw.stat().st_size, sha256_file(p_raw)
                raw_cache[dst_sha] = (p_raw, sz, sh)

            src_raw_path, src_raw_sz, src_raw_sha = raw_cache[src_info['sha256']]
            dst_raw_path, dst_raw_sz, dst_raw_sha = raw_cache[dst_sha]
            patch_path = work_dir / f'{safe_key}.hdiff'
            p_bytes, dt = run_hdiff(
                hdiffz_bin, hpatchz_bin, src_raw_path, dst_raw_path, patch_path,
                threads=threads, mem_mode=True, verify=True,
            )
            if p_bytes < dst_bytes * 0.90:
                arcname = f'payload/esp-hpatch/{safe_key}.hdiff'
                payload_files.append((arcname, patch_path))
                tsv_lines.append(
                    f'HPATCH_GZ\t{rel}\t{rel}\t{dst_raw_sha}\t{dst_raw_sz}\t{src_raw_sha}\t{arcname}\t{src_raw_sz}\n'
                )
                stats.append({
                    'action': 'HPATCH_GZ', 'path': rel, 'dst_bytes': dst_bytes,
                    'raw_bytes': dst_raw_sz, 'payload_bytes': p_bytes, 'seconds': round(dt, 2),
                })
                continue

        if rel in src_esp_map and dst_bytes >= 64 * 1024:
            src_info = src_esp_map[rel]
            patch_path = work_dir / f'{safe_key}.hdiff'
            p_bytes, dt = run_hdiff(
                hdiffz_bin, hpatchz_bin, src_info['path'], dst_path, patch_path,
                threads=threads, mem_mode=True, verify=True,
            )
            if p_bytes < dst_bytes * 0.85:
                arcname = f'payload/esp-hpatch/{safe_key}.hdiff'
                payload_files.append((arcname, patch_path))
                tsv_lines.append(
                    f'HPATCH\t{rel}\t{rel}\t{dst_sha}\t{dst_bytes}\t{src_info["sha256"]}\t{arcname}\t{src_info["bytes"]}\n'
                )
                stats.append({
                    'action': 'HPATCH', 'path': rel, 'dst_bytes': dst_bytes,
                    'payload_bytes': p_bytes, 'seconds': round(dt, 2),
                })
                continue

        # Fallback: PUT raw blob
        arcname = f'payload/esp-hpatch/blobs/{safe_key}'
        payload_files.append((arcname, dst_path))
        tsv_lines.append(f'PUT\t{rel}\t{arcname}\t{dst_sha}\t{dst_bytes}\t-\t-\t-\n')
        stats.append({'action': 'PUT', 'path': rel, 'dst_bytes': dst_bytes, 'payload_bytes': dst_bytes})

    for rel in deleted_rels:
        tsv_lines.append(f'DEL\t{rel}\t-\t-\t0\t-\t-\t-\n')
        stats.append({'action': 'DEL', 'path': rel, 'dst_bytes': 0, 'payload_bytes': 0})

    return ''.join(tsv_lines).encode('utf-8'), payload_files, stats


def build_single_hpatch_edge(
    from_meta, to_meta, esp_maps, super_info_by_ver, super_cache,
    hdiffz_bin, hpatchz_bin, work_root, out_assets_dir, threads=32, raw_cache=None,
):
    fv, tv = from_meta['version'], to_meta['version']
    print(f'\n=== Building hpatch-delta {fv} -> {tv} ===')
    t0 = time.monotonic()

    src_esp = esp_maps[fv]
    dst_esp = esp_maps[tv]
    edge_work = work_root / f'edge_{fv}_to_{tv}'
    esp_tsv_bytes, esp_payload_files, esp_stats = compute_esp_hpatch_plan(
        hdiffz_bin, hpatchz_bin, src_esp, dst_esp, edge_work / 'esp', threads=threads, raw_cache=raw_cache,
    )

    from_super_sha = super_info_by_ver[fv]['sha256']
    to_super_sha = super_info_by_ver[tv]['sha256']
    to_super_bytes = super_info_by_ver[tv]['bytes']
    same_base = (from_meta['mica_base'] == to_meta['mica_base'])
    same_layout = (from_super_sha == to_super_sha)

    super_mode = 'none'
    super_included = False
    super_tsv_bytes = None
    super_payload_files = []
    super_slice_stats = []

    if same_layout:
        super_mode = 'none'
        super_included = False
    else:
        super_mode = 'hpatch'
        super_included = True
        dst_dir = MICA_BASE_DIRS[to_meta['mica_base']]
        dst_offs = slice_offsets_for(dst_dir, to_meta['super_align'])
        tsv_lines = []
        if same_base:
            # Pure alignment repack (e.g. v1.1.0 1 MiB -> v1.1.1 4 KiB): 100% COPY instructions!
            for sname in SLICE_ORDER:
                dp = dst_dir / f'{sname}.img'
                sz = dp.stat().st_size
                sha = sha256_file(dp)
                cands = candidate_offsets_csv(from_meta['mica_base'], sname)
                tsv_lines.append(
                    f'{sname}\t{dst_offs[sname]}\t{sz}\t{sz}\t{sha}\t{sha}\tCOPY\t{cands}\n'
                )
                super_slice_stats.append({
                    'slice': sname, 'mode': 'COPY', 'src_bytes': sz, 'dst_bytes': sz, 'payload_bytes': 0,
                })
        else:
            key = f'{from_meta["mica_base"]}_to_{to_meta["mica_base"]}'
            cached = super_cache[key]
            cache_dir = Path(work_root) / 'super-hpatch-cache'
            for entry in cached['slices']:
                sname = entry['slice']
                patch_path = cache_dir / entry['patch_file']
                arcname = f'payload/super-hpatch/{sname}.hdiff'
                super_payload_files.append((arcname, patch_path))
                cands = candidate_offsets_csv(from_meta['mica_base'], sname)
                tsv_lines.append(
                    f'{sname}\t{dst_offs[sname]}\t{entry["dst_bytes"]}\t{entry["src_bytes"]}\t'
                    f'{entry["src_sha256"]}\t{entry["dst_sha256"]}\t{arcname}\t{cands}\n'
                )
                super_slice_stats.append({
                    'slice': sname, 'mode': 'HPATCH', 'src_bytes': entry['src_bytes'],
                    'dst_bytes': entry['dst_bytes'], 'payload_bytes': entry['patch_bytes'],
                })
        super_tsv_bytes = ''.join(tsv_lines).encode('utf-8')

    krel = policy()['kernel_release']
    created_at = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    archive_name = f'surface-pro-x-6.18-hybrid-hpatch-{fv}-to-{tv}.tar.gz'
    archive_path = out_assets_dir / archive_name

    kv_lines = [
        'SCHEMA=2',
        'PACKAGE_TYPE=hpatch-delta',
        f'VERSION={tv}',
        f'FROM_VERSION={fv}',
        f'KERNEL_RELEASE={krel}',
        f'BUILD_COMMIT={to_meta["commit"]}',
        f'SUPER_INCLUDED={1 if super_included else 0}',
        f'SUPER_MODE={super_mode}',
        f'ESP_HPATCH_TSV=ota-esp-hpatch.tsv',
        f'SUPER_HPATCH_TSV={"ota-super-hpatch.tsv" if super_tsv_bytes is not None else ""}',
        f'SUPER_SHA256={to_super_sha}',
        f'SUPER_BYTES={to_super_bytes}',
        f'REQUIRED_SUPER_SHA256={"" if super_included else to_super_sha}',
        'ESP_MODE=hpatch',
    ]
    manifest_kv_bytes = ('\n'.join(kv_lines) + '\n').encode('utf-8')

    manifest_json = {
        'schema': 2,
        'package_type': 'hpatch-delta',
        'from_version': fv,
        'version': tv,
        'kernel_release': krel,
        'build_commit': to_meta['commit'],
        'created_at': created_at,
        'super_included': super_included,
        'super_mode': super_mode,
        'super_sha256': to_super_sha,
        'super_bytes': to_super_bytes,
        'required_super_sha256': '' if super_included else to_super_sha,
        'esp_mode': 'hpatch',
        'esp_hpatch_tsv': 'ota-esp-hpatch.tsv',
        'super_hpatch_tsv': 'ota-super-hpatch.tsv' if super_tsv_bytes is not None else '',
        'esp_entries': esp_stats,
        'super_slices': super_slice_stats,
    }
    manifest_json_bytes = (json.dumps(manifest_json, indent=2) + '\n').encode('utf-8')

    # Pack tar.gz (metadata FIRST for fast prefix reads in initramfs).
    with archive_path.open('wb') as raw_out:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw_out, compresslevel=1, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                add_bytes_to_tar(tar, 'ota-manifest.json', manifest_json_bytes)
                add_bytes_to_tar(tar, 'ota-manifest.kv', manifest_kv_bytes)
                add_bytes_to_tar(tar, 'ota-esp-hpatch.tsv', esp_tsv_bytes)
                if super_tsv_bytes is not None:
                    add_bytes_to_tar(tar, 'ota-super-hpatch.tsv', super_tsv_bytes)
                for dname in ('payload', 'payload/esp-hpatch', 'payload/super-hpatch'):
                    dinfo = tarfile.TarInfo(name=dname)
                    dinfo.type = tarfile.DIRTYPE
                    dinfo.mode = 0o755
                    dinfo.mtime = 0
                    tar.addfile(dinfo)
                for arcname, p in esp_payload_files:
                    add_file_to_tar(tar, arcname, p)
                for arcname, p in super_payload_files:
                    add_file_to_tar(tar, arcname, p)

    archive_bytes = archive_path.stat().st_size
    archive_sha = sha256_file(archive_path)
    esp_payload_sum = sum(x['payload_bytes'] for x in esp_stats)
    super_payload_sum = sum(x['payload_bytes'] for x in super_slice_stats)
    dt = time.monotonic() - t0
    print(
        f'  DONE {archive_name}: {human_mib(archive_bytes)} '
        f'(ESP={human_mib(esp_payload_sum)}, SUPER={human_mib(super_payload_sum)}, mode={super_mode}, {dt:.1f}s)'
    )
    shutil.rmtree(edge_work, ignore_errors=True)
    return {
        'from_version': fv,
        'to_version': tv,
        'from_super_sha256': from_super_sha,
        'to_super_sha256': to_super_sha,
        'super_mode': super_mode,
        'super_included': super_included,
        'super_bytes': to_super_bytes,
        'esp_mode': 'hpatch',
        'esp_payload_bytes': esp_payload_sum,
        'super_payload_bytes': super_payload_sum,
        'archive_name': archive_name,
        'archive_bytes': archive_bytes,
        'archive_sha256': archive_sha,
        'download_url': f'{GH_RELEASE_BASE}/{DELTA_RELEASE_TAG}/{archive_name}',
        'min_bridge_version': 2,
        'required_capability': 'hpatchz',
        'esp_entry_count': len(esp_stats),
        'super_slice_count': len(super_slice_stats),
    }


def compute_super_infos():
    """Compute exact compacted super SHA-256 and size for every version."""
    out = {}
    cache = {}
    for m in VERSIONS_META:
        key = (m['mica_base'], m['super_align'])
        if key not in cache:
            sdir = MICA_BASE_DIRS[m['mica_base']]
            total_bytes, plan, _ = compact_super_slices_from_dir(
                sdir, slice_order=SLICE_ORDER, slice_align=m['super_align'],
            )
            sha = compute_super_sha256_from_files(total_bytes, plan)
            cache[key] = {'bytes': total_bytes, 'sha256': sha, 'slices': [
                {'slice': name, 'offset': off, 'bytes': sz, 'sha256': sha256_file(p)}
                for name, p, off, sz in plan
            ]}
        out[m['version']] = cache[key]
    return out


def build_legacy_v110_to_v111_super_delta(out_assets_dir):
    """Build SPXDLT01 v1.1.0 -> v1.1.1 super-delta (100% COPY for 301.R2 1 MiB -> 4 KiB) for legacy bridge v1."""
    v111_esp_dir = ROOT / 'out/release-v1.1.1-20261224/build/disk/work/esp-tree'
    if not v111_esp_dir.is_dir():
        raise FileNotFoundError(f'Missing v1.1.1 ESP tree: {v111_esp_dir}')
    sdir = MICA_BASE_DIRS['301.R2']
    with tempfile.TemporaryDirectory(prefix='spx-v110-v111-legacy-') as td:
        rep = build_ota_package(
            output_dir=Path(td),
            esp_tree=v111_esp_dir,
            mode='super-delta',
            version='v1.1.1',
            archive_name='surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.0-to-v1.1.1.tar.gz',
            base_slices_dir=sdir,
            target_slices_dir=sdir,
            compresslevel=1,
        )
        dst = out_assets_dir / rep['archive_name']
        shutil.copy2(rep['archive'], dst)
        print(f'  DONE legacy {dst.name}: {human_mib(dst.stat().st_size)}')
        return {
            'archive_name': dst.name,
            'archive_bytes': dst.stat().st_size,
            'archive_sha256': sha256_file(dst),
            'download_url': f'{GH_RELEASE_BASE}/{DELTA_RELEASE_TAG}/{dst.name}',
        }


def sign_index_file(index_path, sig_path, priv_key):
    subprocess.run(
        ['openssl', 'dgst', '-sha256', '-sign', str(priv_key), '-out', str(sig_path), str(index_path)],
        check=True,
    )


def verify_index_sig(index_path, sig_path, pub_key):
    subprocess.run(
        ['openssl', 'dgst', '-sha256', '-verify', str(pub_key), '-signature', str(sig_path), str(index_path)],
        check=True,
    )


def render_reports(catalog_dir, index_data):
    lines = [
        '# ESP + super HDiffPatch 差分计算表 / Delta Calculation Report',
        '',
        f'- **生成时间 / Generated**: `{index_data["generated_at"]}`',
        f'- **算力平台 / Workstation**: `{index_data["workstation"]}`',
        f'- **差分引擎 / Engine**: `HDiffPatch hdiffz v5.1.3` (`-c-zstd-19-24 -p-64`) + static ARM64 `hpatchz` (`-s-64m`)',
        f'- **最新版本 / Latest**: `{index_data["latest_version"]}`',
        '',
        '## 版本基线 / Version Baselines',
        '',
        '| Version | Commit | Date | Mica Base | Super Align | Super Bytes | Super SHA-256 (prefix) | ESP Archive Size |',
        '| :--- | :--- | :--- | :--- | ---: | ---: | :--- | ---: |',
    ]
    for v in index_data['versions']:
        lines.append(
            f'| `{v["version"]}` | `{v["commit"]}` | `{v["release_date"]}` | `{v["mica_base"]}` | '
            f'`{v["super_align"]}` | {human_mib(v["super_bytes"])} | `{v["super_sha256"][:16]}…` | {human_mib(v["esp_archive_bytes"])} |'
        )

    lines.extend([
        '',
        '## 方案 B 差分包体积 / HDiffPatch Delta Packages (ESP + super)',
        '',
        '| From → To | Super Mode | ESP Payload | Super Payload | Total Delta `.tar.gz` | Legacy Size (ESP/Full) | Savings | SHA-256 (prefix) |',
        '| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |',
    ])
    for d in index_data['hpatch_deltas']:
        legacy_sz = 3450 * 1024 * 1024 if d['super_mode'] == 'hpatch' else next(
            (v['esp_archive_bytes'] for v in index_data['versions'] if v['version'] == d['to_version']), 327926214
        )
        # For pure-alignment repack (v1.1.0 -> v1.1.1), legacy ota-full was ~3.2 GiB
        if d['from_version'] == 'v1.1.0' and d['to_version'] == 'v1.1.1':
            legacy_sz = 3270 * 1024 * 1024
        pct = (1.0 - d['archive_bytes'] / legacy_sz) * 100.0 if legacy_sz > 0 else 0.0
        lines.append(
            f'| `{d["from_version"]} → {d["to_version"]}` | `{d["super_mode"]}` | '
            f'{human_mib(d["esp_payload_bytes"])} | {human_mib(d["super_payload_bytes"])} | '
            f'**{human_mib(d["archive_bytes"])}** | {human_mib(legacy_sz)} | **{pct:.1f}%** | `{d["archive_sha256"][:16]}…` |'
        )

    lines.extend([
        '',
        '## 存量设备过渡包（v1.0.0–v1.1.1 安装新版 APK 后自动选用）',
        '',
        '| From | Mode | Package | Size |',
        '| :--- | :--- | :--- | ---: |',
    ])
    for b in index_data['legacy_bootstrap_packages']:
        lines.append(
            f'| `{", ".join(b["from_versions"])}` | `{b["package_type"]}` | `{b["archive_name"]}` | {human_mib(b["archive_bytes"])} |'
        )

    (catalog_dir / 'DELTA-REPORT.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    readme_zh = f"""# Googlebook OS (Surface Pro X) 在线差分更新索引 (`ota-delta/`)

本目录存放 **ESP + super** 双分区的 HDiffPatch（方案 B）在线差分计算表与发布索引：

- `ota-index.json`：机器可读的在线更新索引（`SurfaceAdvancedControl` 高级设置自动拉取）
- `ota-index.json.sig`：使用 `private/ota-signing/ota-rsa-private.pem`（RSA-4096 + SHA-256）生成的离线签名（备份于私有网盘，客户端不强制验签）
- `DELTA-REPORT.md`：各版本差分体积与节省比例明细
- `SHA256SUMS`：全部差分包及独立升级 APK 的校验和

二进制差分包与独立升级 APK（`SurfaceAdvancedControl-v2.9.apk`）托管在 GitHub Release [`{DELTA_RELEASE_TAG}`](https://github.com/{REPO_SLUG}/releases/tag/{DELTA_RELEASE_TAG})。

## 存量设备升级方式（`v1.0.0`–`v1.1.1`）

1. 下载并直接覆盖安装 `SurfaceAdvancedControl-v2.9.apk`（与内置版同签名，无需卸载、保留数据）。
2. 打开「设置 → 系统更新」（或「高级设置 → 系统更新」）。
3. 点击 **检查在线更新**：
   - 在旧内核/initramfs 上（`ota_bridge_version=1`），会自动匹配兼容的 `super-delta` / `ota-esp` 过渡包；
   - 在后续集成 `hpatchz` 的版本上（`ota_bridge_version=2`），会自动匹配 **HDiffPatch 极简差分包**（通常仅数 MB～数十 MB）。

## 发布流程（大版本全量 + 小版本差分）

- **大版本 / 底包变更（`1.x.0`）**：完整构建并发布全量镜像（网盘）与版本 Release → 在 `scripts/build_ota_delta_catalog.py` 登记版本与迁移边 → 运行 `python3 scripts/build_ota_delta_catalog.py --threads 64` → 上传差分包与更新后的 `SHA256SUMS` 到 `{DELTA_RELEASE_TAG}`（确认 `isDraft=false`）→ 提交推送 `ota-delta/`。
- **小版本补丁（`1.x.y`，`super` 未变）**：无需发布 3.5 GiB 整盘镜像或 3.2 GiB `ota-full`，仅构建更新后的 `ota-esp` → 更新 `VERSIONS_META` 与 `DELTA_EDGES` → 运行 `--threads 64` 生成并校验极简差分包 → 仅上传新差分包与 `SHA256SUMS` 到 `{DELTA_RELEASE_TAG}` → 提交推送 `ota-delta/`。

完整流程、验收清单与密钥备份规范见 [docs/OTA-HANDOFF.zh-CN.md](../docs/OTA-HANDOFF.zh-CN.md)。
"""
    readme_en = f"""# Googlebook OS (Surface Pro X) Online Delta OTA Catalog (`ota-delta/`)

This folder stores the HDiffPatch (Scheme B) **ESP + super** delta calculation table and index:

- `ota-index.json`: Machine-readable catalog consumed by `SurfaceAdvancedControl`
- `ota-index.json.sig`: RSA-4096 SHA-256 signature (keypair backed up privately; client does not enforce signature checks)
- `DELTA-REPORT.md`: Per-edge delta sizes and bandwidth savings
- `SHA256SUMS`: Checksums for all delta packages and the standalone updater APK

Binary delta archives and the standalone updater APK (`SurfaceAdvancedControl-v2.9.apk`) are hosted under GitHub Release [`{DELTA_RELEASE_TAG}`](https://github.com/{REPO_SLUG}/releases/tag/{DELTA_RELEASE_TAG}).

## Existing Devices (`v1.0.0`–`v1.1.1`)

1. Install `SurfaceAdvancedControl-v2.9.apk` over the built-in app (same signing certificate, no uninstall needed).
2. Open **Settings → System update** (or **Advanced Settings → System update**).
3. Tap **Check for updates**:
   - Legacy runtimes (`ota_bridge_version=1`) automatically receive a compatible `super-delta` / `ota-esp` bootstrap package.
   - Runtimes with built-in `hpatchz` (`ota_bridge_version=2`) automatically receive compact **HDiffPatch** deltas.

## Release Workflow (`1.x.0` Full + `1.x.y` Delta)

- **Major / base changes (`1.x.0`)**: Build and publish full images (cloud drives) and version Release → register version & edges in `scripts/build_ota_delta_catalog.py` → run `python3 scripts/build_ota_delta_catalog.py --threads 64` → upload delta assets & updated `SHA256SUMS` to `{DELTA_RELEASE_TAG}` (ensure `isDraft=false`) → commit & push `ota-delta/`.
- **Minor / patch releases (`1.x.y`, `super` unchanged)**: Skip 3.5 GiB disk images / 3.2 GiB `ota-full`; build updated `ota-esp` → add entry & edges in `VERSIONS_META` / `DELTA_EDGES` → run `--threads 64` to generate & verify compact deltas → upload only new delta packages & `SHA256SUMS` to `{DELTA_RELEASE_TAG}` → commit & push `ota-delta/`.

See [docs/OTA-HANDOFF.md](../docs/OTA-HANDOFF.md) for the full release workflow, verification checklist, and private key backup policy.
"""
    (catalog_dir / 'README.zh-CN.md').write_text(readme_zh, encoding='utf-8')
    (catalog_dir / 'README.md').write_text(readme_en, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--threads', type=int, default=64)
    parser.add_argument('--work-dir', type=Path, default=ROOT / 'out/ota-delta-work')
    parser.add_argument('--catalog-dir', type=Path, default=ROOT / 'ota-delta')
    parser.add_argument('--hdiffz', type=Path, default=DEFAULT_HDIFFZ)
    parser.add_argument('--hpatchz', type=Path, default=DEFAULT_HPATCHZ)
    parser.add_argument('--priv-key', type=Path, default=DEFAULT_PRIV_KEY)
    parser.add_argument('--pub-key', type=Path, default=DEFAULT_PUB_KEY)
    parser.add_argument('--standalone-apk', type=Path, default=None)
    args = parser.parse_args()

    work_root = args.work_dir.resolve()
    assets_dir = work_root / 'release-assets'
    catalog_dir = args.catalog_dir.resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)
    catalog_dir.mkdir(parents=True, exist_ok=True)

    meta_by_ver = {m['version']: m for m in VERSIONS_META}

    print('[1/5] Extracting & indexing ESP trees for v1.0.0 .. v1.1.1...')
    esp_maps = {}
    esp_archive_info = {}
    for m in VERSIONS_META:
        v = m['version']
        arc = m['esp_archive_local']
        if not arc.is_file():
            raise FileNotFoundError(f'Missing ESP archive for {v}: {arc}')
        esp_archive_info[v] = {'bytes': arc.stat().st_size, 'sha256': sha256_file(arc)}
        esp_dir = extract_esp_from_ota_tar(arc, work_root / 'esp-extracted' / v)
        esp_maps[v] = collect_esp_map(esp_dir)
        print(f'  {v}: {len(esp_maps[v])} ESP files ({human_mib(esp_archive_info[v]["bytes"])} tar.gz)')

    print('[2/5] Computing super slice baselines (286.R2 & 301.R2)...')
    super_info_by_ver = compute_super_infos()
    for v, info in super_info_by_ver.items():
        print(f'  {v}: super={human_mib(info["bytes"])} sha256={info["sha256"][:16]}...')

    print('[3/5] Computing & verifying super HDiffPatch cache (286.R2 -> 301.R2)...')
    super_cache = {
        '286.R2_to_301.R2': compute_super_hpatch_cache(
            args.hdiffz, args.hpatchz, work_root / 'super-hpatch-cache', '286.R2', '301.R2', threads=args.threads,
        )
    }

    print('[4/5] Building & verifying all 9 HDiffPatch delta packages...')
    raw_cache = {}
    # Pre-warm raw initramfs/gzip cache across all unique hashes sequentially (fast, avoids duplicate gunzip)
    for v in esp_maps:
        for rel, info in esp_maps[v].items():
            if rel.endswith('.gz') and info['bytes'] >= 1024 * 1024 and info['sha256'] not in raw_cache:
                p_raw = work_root / 'raw-cache' / f'{info["sha256"]}.raw'
                p_raw.parent.mkdir(parents=True, exist_ok=True)
                if not p_raw.is_file():
                    sz, sh = gunzip_to_file(info['path'], p_raw)
                else:
                    sz, sh = p_raw.stat().st_size, sha256_file(p_raw)
                raw_cache[info['sha256']] = (p_raw, sz, sh)

    hpatch_deltas = []
    for fv, tv in DELTA_EDGES:
        rec = build_single_hpatch_edge(
            meta_by_ver[fv], meta_by_ver[tv], esp_maps, super_info_by_ver, super_cache,
            args.hdiffz, args.hpatchz, work_root, assets_dir, threads=args.threads, raw_cache=raw_cache,
        )
        hpatch_deltas.append(rec)

    print('[5/5] Building legacy v1.1.0 -> v1.1.1 SPXDLT01 super-delta & generating ota-index.json...')
    legacy_v110_v111 = build_legacy_v110_to_v111_super_delta(assets_dir)

    # Legacy bootstrap packages compatible with ota_bridge_version=1 (for standalone APK on old systems).
    v111_sd_path = ROOT / 'out/release-v1.1.1-20261224/v1.1.1/surface-pro-x-6.18-hybrid-ota-super-delta-v1.1.1.tar.gz'
    v111_esp_path = ROOT / 'out/release-v1.1.1-20261224/v1.1.1/surface-pro-x-6.18-hybrid-ota-esp-v1.1.1.tar.gz'
    legacy_bootstrap = [
        {
            'from_versions': ['v1.0.0', 'v1.0.1', 'v1.0.2', 'v1.0.5'],
            'to_version': 'v1.1.1',
            'from_super_sha256': super_info_by_ver['v1.0.5']['sha256'],
            'to_super_sha256': super_info_by_ver['v1.1.1']['sha256'],
            'package_type': 'super-delta',
            'archive_name': v111_sd_path.name,
            'archive_bytes': v111_sd_path.stat().st_size,
            'archive_sha256': sha256_file(v111_sd_path),
            'download_url': f'{GH_RELEASE_BASE}/v1.1.1/{v111_sd_path.name}',
            'min_bridge_version': 1,
        },
        {
            'from_versions': ['v1.1.0'],
            'to_version': 'v1.1.1',
            'from_super_sha256': super_info_by_ver['v1.1.0']['sha256'],
            'to_super_sha256': super_info_by_ver['v1.1.1']['sha256'],
            'package_type': 'super-delta',
            'archive_name': legacy_v110_v111['archive_name'],
            'archive_bytes': legacy_v110_v111['archive_bytes'],
            'archive_sha256': legacy_v110_v111['archive_sha256'],
            'download_url': legacy_v110_v111['download_url'],
            'min_bridge_version': 1,
        },
        {
            'from_versions': ['v1.1.1'],
            'to_version': 'v1.1.1',
            'from_super_sha256': super_info_by_ver['v1.1.1']['sha256'],
            'to_super_sha256': super_info_by_ver['v1.1.1']['sha256'],
            'package_type': 'esp',
            'archive_name': v111_esp_path.name,
            'archive_bytes': v111_esp_path.stat().st_size,
            'archive_sha256': sha256_file(v111_esp_path),
            'download_url': f'{GH_RELEASE_BASE}/v1.1.1/{v111_esp_path.name}',
            'min_bridge_version': 1,
        },
    ]

    versions_out = []
    for m in VERSIONS_META:
        v = m['version']
        sinfo = super_info_by_ver[v]
        versions_out.append({
            'version': v,
            'commit': m['commit'],
            'release_date': m['release_date'],
            'mica_base': m['mica_base'],
            'mica_build': m['mica_build'],
            'super_align': m['super_align'],
            'super_bytes': sinfo['bytes'],
            'super_sha256': sinfo['sha256'],
            'super_slices': sinfo['slices'],
            'esp_file_count': len(esp_maps[v]),
            'esp_archive_bytes': esp_archive_info[v]['bytes'],
            'esp_archive_sha256': esp_archive_info[v]['sha256'],
            'changelog_zh': m['changelog_zh'],
            'changelog_en': m['changelog_en'],
            'min_ota_runtime': m['min_ota_runtime'],
        })

    cpu_model = subprocess.check_output(
        ['bash', '-c', "lscpu | awk -F: '/Model name/ {gsub(/^ +/, \"\", $2); print $2; exit}'"],
        text=True,
    ).strip() or 'x86_64'

    index_data = {
        'schema': 1,
        'repo': REPO_SLUG,
        'delta_release_tag': DELTA_RELEASE_TAG,
        'index_url': RAW_INDEX_URL,
        'generated_at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'workstation': f'{cpu_model} ({args.threads} threads)',
        'delta_engine': 'HDiffPatch v5.1.3 (zstd-19-24, streaming hpatchz -s-64m)',
        'latest_version': 'v1.1.1',
        'latest_changelog_zh': meta_by_ver['v1.1.1']['changelog_zh'],
        'latest_changelog_en': meta_by_ver['v1.1.1']['changelog_en'],
        'mirrors': [
            'https://gh-proxy.com/',
        ],
        'versions': versions_out,
        'hpatch_deltas': hpatch_deltas,
        'legacy_bootstrap_packages': legacy_bootstrap,
        'full_releases': [
            {
                'version': 'v1.1.1',
                'archive_name': 'surface-pro-x-6.18-hybrid-ota-full-v1.1.1.tar.gz',
                'release_page': f'https://github.com/{REPO_SLUG}/releases/tag/v1.1.1',
                'super_sha256': super_info_by_ver['v1.1.1']['sha256'],
            },
        ],
    }

    if args.standalone_apk and Path(args.standalone_apk).is_file():
        apk_p = Path(args.standalone_apk)
        index_data['updater_apk'] = {
            'package': 'org.surface.advancedcontrol',
            'version_name': '2.9',
            'version_code': 11,
            'file_name': apk_p.name,
            'bytes': apk_p.stat().st_size,
            'sha256': sha256_file(apk_p),
            'download_url': f'{GH_RELEASE_BASE}/{DELTA_RELEASE_TAG}/{apk_p.name}',
        }

    index_path = catalog_dir / 'ota-index.json'
    index_path.write_text(json.dumps(index_data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    if args.priv_key.is_file() and args.pub_key.is_file():
        sig_path = catalog_dir / 'ota-index.json.sig'
        sign_index_file(index_path, sig_path, args.priv_key)
        verify_index_sig(index_path, sig_path, args.pub_key)
        print(f'  RSA-4096 signature created & verified: {sig_path}')

    # Write SHA256SUMS for all release assets generated under assets_dir
    sums_lines = []
    for p in sorted(assets_dir.iterdir()):
        if p.is_file() and p.name != 'SHA256SUMS':
            sums_lines.append(f'{sha256_file(p)}  {p.name}\n')
    sums_text = ''.join(sums_lines)
    (assets_dir / 'SHA256SUMS').write_text(sums_text, encoding='utf-8')
    (catalog_dir / 'SHA256SUMS').write_text(sums_text, encoding='utf-8')

    render_reports(catalog_dir, index_data)
    print(f'\nALL DONE! Catalog written to {catalog_dir}, binary assets in {assets_dir}')


if __name__ == '__main__':
    main()
