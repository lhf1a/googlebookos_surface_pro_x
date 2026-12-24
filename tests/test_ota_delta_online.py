#!/usr/bin/env python3
"""Tests for Scheme B (HDiffPatch) ESP + super delta OTA runtime, generator, and Java online resolver."""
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
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))

from build_ota_delta_catalog import (
    add_bytes_to_tar,
    add_file_to_tar,
    compute_esp_hpatch_plan,
    run_hdiff,
)
from full_image_ota import find_hpatchz_arm64_bytes, install as install_ota

HDIFFZ = ROOT / 'out/hdiffpatch-bin/x86_64/hdiffz'
HPATCHZ_HOST = ROOT / 'out/hdiffpatch-bin/x86_64/hpatchz'
HPATCHZ_ARM64 = ROOT / 'out/hdiffpatch-bin/aarch64/hpatchz'
OTA_TOOL_SRC = ROOT / 'probe/ota/spx-ota-tool.c'
OTA_BOOT_SRC = ROOT / 'probe/ota/spx-ota-boot'
OTA_STAGE_SRC = ROOT / 'probe/ota/spx-ota-stage'


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    return sha256_bytes(Path(p).read_bytes())


def compile_host_ota_tool(out_path):
    subprocess.run(
        ['gcc', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', str(OTA_TOOL_SRC), '-o', str(out_path)],
        check=True,
    )


class TestOtaDeltaOnline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory(prefix='spx-ota-delta-test-')
        cls.tmp = Path(cls._tmpdir.name)
        cls.ota_tool = cls.tmp / 'spx-ota-tool'
        compile_host_ota_tool(cls.ota_tool)

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def test_extract_slice_and_bounds_checking(self):
        caps = subprocess.check_output([str(self.ota_tool), 'capabilities'], text=True).splitlines()
        self.assertIn('extract-slice', caps)

        src = self.tmp / 'super.bin'
        prefix = os.urandom(4096)
        payload = os.urandom(128 * 1024)
        suffix = os.urandom(4096)
        src.write_bytes(prefix + payload + suffix)

        dst = self.tmp / 'slice.img'
        out = subprocess.check_output(
            [str(self.ota_tool), 'extract-slice', str(src), '4096', str(len(payload)), str(dst)],
            text=True,
        )
        self.assertIn(f'SLICE_SHA256={sha256_bytes(payload)}', out)
        self.assertIn(f'SLICE_BYTES={len(payload)}', out)
        self.assertEqual(dst.read_bytes(), payload)

        # Out-of-bounds must fail cleanly
        bad = subprocess.run(
            [str(self.ota_tool), 'extract-slice', str(src), '4096', str(len(payload) + 8192), str(self.tmp / 'bad.img')],
            capture_output=True, text=True,
        )
        self.assertNotEqual(bad.returncode, 0)

    def test_full_image_ota_installs_arm64_hpatchz(self):
        if not HPATCHZ_ARM64.is_file():
            self.skipTest('ARM64 hpatchz not built')
        data = find_hpatchz_arm64_bytes()
        self.assertIsNotNone(data)
        self.assertEqual(data[:6], b'\x7fELF\x02\x01')
        self.assertEqual(int.from_bytes(data[18:20], 'little'), 183)

        records = {'init': {}}
        bodies = {'init': b'#!/bin/busybox sh\nbase=/media/data/googlebook-stage\nexec native-handoff /newroot\n'}
        fake_tool = data  # Valid ARM64 ELF bytes for smoke test
        install_ota(records, bodies, lambda mode: {'mode': mode}, compiled_ota_tool=fake_tool, version='v1.1.2')
        self.assertIn('bin/hpatchz', bodies)
        self.assertEqual(records['bin/hpatchz']['mode'], 0o100755)

    def _build_mock_hpatch_tar(self, out_tar, version, src_esp, dst_esp, super_info=None):
        """Build a SCHEMA=2 hpatch-delta .tar.gz using real hdiffz."""
        src_map = {
            p.relative_to(src_esp).as_posix(): {'path': p, 'bytes': p.stat().st_size, 'sha256': sha256_file(p)}
            for p in sorted(src_esp.rglob('*')) if p.is_file()
        }
        dst_map = {
            p.relative_to(dst_esp).as_posix(): {'path': p, 'bytes': p.stat().st_size, 'sha256': sha256_file(p)}
            for p in sorted(dst_esp.rglob('*')) if p.is_file()
        }
        work = out_tar.parent / 'plan-work'
        esp_tsv, esp_files, _ = compute_esp_hpatch_plan(
            HDIFFZ, HPATCHZ_HOST, src_map, dst_map, work, threads=4,
        )
        super_mode = 'none'
        super_inc = 0
        super_sha = 'a' * 64
        super_bytes = 0
        super_tsv = None
        super_files = []
        if super_info is not None:
            super_mode = 'hpatch'
            super_inc = 1
            super_sha = super_info['dst_super_sha256']
            super_bytes = super_info['total_bytes']
            super_tsv = super_info['tsv_bytes']
            super_files = super_info['files']

        kv = (
            'SCHEMA=2\n'
            'PACKAGE_TYPE=hpatch-delta\n'
            f'VERSION={version}\n'
            'FROM_VERSION=v1.0.0\n'
            'KERNEL_RELEASE=6.18.60-sq2-android1\n'
            'BUILD_COMMIT=abc1234\n'
            f'SUPER_INCLUDED={super_inc}\n'
            f'SUPER_MODE={super_mode}\n'
            'ESP_HPATCH_TSV=ota-esp-hpatch.tsv\n'
            f'SUPER_HPATCH_TSV={"ota-super-hpatch.tsv" if super_tsv else ""}\n'
            f'SUPER_SHA256={super_sha}\n'
            f'SUPER_BYTES={super_bytes}\n'
            f'REQUIRED_SUPER_SHA256={"" if super_inc else super_sha}\n'
            'ESP_MODE=hpatch\n'
        ).encode('utf-8')
        with out_tar.open('wb') as raw:
            with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=1, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                    add_bytes_to_tar(tar, 'ota-manifest.kv', kv)
                    add_bytes_to_tar(tar, 'ota-esp-hpatch.tsv', esp_tsv)
                    if super_tsv is not None:
                        add_bytes_to_tar(tar, 'ota-super-hpatch.tsv', super_tsv)
                    for dname in ('payload', 'payload/esp-hpatch', 'payload/super-hpatch'):
                        di = tarfile.TarInfo(name=dname)
                        di.type = tarfile.DIRTYPE
                        di.mode = 0o755
                        di.mtime = 0
                        tar.addfile(di)
                    for arc, p in esp_files:
                        add_file_to_tar(tar, arc, p)
                    for arc, p in super_files:
                        add_file_to_tar(tar, arc, p)

    def _make_mock_esp_pair(self, base_dir):
        src_esp = base_dir / 'esp-src'
        dst_esp = base_dir / 'esp-dst'
        for d in (src_esp, dst_esp):
            (d / 'EFI/SQ2Nat').mkdir(parents=True, exist_ok=True)
            (d / 'EFI/SQ2Res').mkdir(parents=True, exist_ok=True)
            (d / 'EFI/BOOT').mkdir(parents=True, exist_ok=True)
            (d / 'EFI/BOOT/grub.cfg').write_text("chainloader /EFI/SQ2Nat/start.efi\nset default=spx-single-user\n")
            (d / 'SPX-BOOT-SOURCE.txt').write_text('LOCAL\n')

        raw_old = bytearray(os.urandom(2 * 1024 * 1024))
        raw_new = bytearray(raw_old)
        raw_new[10000:14096] = b'NEW_FILE_DATA_' * 292 + b'12345678'
        gz_old = gzip.compress(bytes(raw_old), compresslevel=1, mtime=0)
        gz_new = gzip.compress(bytes(raw_new), compresslevel=1, mtime=0)
        (src_esp / 'EFI/SQ2Nat/initramfs.cpio.gz').write_bytes(gz_old)
        (src_esp / 'EFI/SQ2Res/initramfs.cpio.gz').write_bytes(gz_old)
        (dst_esp / 'EFI/SQ2Nat/initramfs.cpio.gz').write_bytes(gz_new)
        (dst_esp / 'EFI/SQ2Res/initramfs.cpio.gz').write_bytes(gz_new)

        img_old = bytearray(os.urandom(256 * 1024))
        img_new = bytearray(img_old)
        img_new[4096:8192] = b'K' * 4096
        (src_esp / 'EFI/SQ2Nat/Image').write_bytes(img_old)
        (dst_esp / 'EFI/SQ2Nat/Image').write_bytes(img_new)

        (src_esp / 'SPX-IMAGE.txt').write_text('SPX_IMAGE_FORMAT=1\nSPX_RELEASE=v1.0.0\n')
        (dst_esp / 'SPX-IMAGE.txt').write_text('SPX_IMAGE_FORMAT=1\nSPX_RELEASE=v1.1.1\n')
        (src_esp / 'obsolete.txt').write_text('delete-me\n')
        return src_esp, dst_esp, bytes(raw_new), bytes(img_new)

    def test_ota_boot_online_hpatch_esp_flow(self):
        td = self.tmp / 'online-boot'
        td.mkdir(parents=True, exist_ok=True)
        src_esp, dst_esp, raw_new, img_new = self._make_mock_esp_pair(td)
        pkg_tar = td / 'delta-esp.tar.gz'
        self._build_mock_hpatch_tar(pkg_tar, 'v1.1.1', src_esp, dst_esp)

        root_dir = td / 'root'
        etc_dir = td / 'etc'
        run_dir = td / 'run'
        app_files = root_dir / 'data/user_de/0/org.surface.advancedcontrol/files'
        for d in (app_files, root_dir / 'data/ota', etc_dir, run_dir):
            d.mkdir(parents=True, exist_ok=True)
        (etc_dir / 'spx-ota-info').write_text(
            'SPX_OTA_VERSION=v1.0.0\nSPX_OTA_COMMIT=1111111\n'
            f'SPX_OTA_SUPER_SHA256={"a" * 64}\n'
        )
        super_dev = td / 'fake-super'
        super_dev.write_bytes(b'\x00' * (4 * 1024 * 1024))
        shutil.copy2(pkg_tar, app_files / 'ota-upload.pkg')

        fake_android = td / 'fake-android'
        fake_android.write_text('#!/bin/sh\nif [ "$1" = getprop ]; then echo 1; fi\nexit 0\n')
        fake_android.chmod(0o755)

        env = dict(
            os.environ,
            SPX_OTA_ROOT=str(root_dir),
            SPX_OTA_ESP=str(src_esp),
            SPX_OTA_RUN=str(run_dir),
            SPX_OTA_ETC=str(etc_dir),
            SPX_OTA_TOOL=str(self.ota_tool),
            SPX_OTA_HPATCHZ=str(HPATCHZ_HOST),
            SPX_OTA_SUPER_DEV=str(super_dev),
            SPX_OTA_LOCK_DIR=str(run_dir / 'lock'),
            SPX_OTA_TMP_REQ=str(run_dir / 'req'),
            SPX_OTA_ANDROID_WRAPPER=str(fake_android),
            SPX_OTA_BOOT_WAIT='0',
            SPX_OTA_CLAIM_INTENT='0',
            SPX_OTA_TEST_USER='0',
            SPX_OTA_NO_REBOOT='1',
            SPX_OTA_ONCE='1',
        )

        # 1) Refresh state -> should report bridge v2 + hpatchz capability
        (app_files / 'ota-request').write_text('ota-refresh\nn1\n')
        subprocess.run(['sh', str(OTA_BOOT_SRC)], env=env, check=True)
        state = (app_files / 'ota-state').read_text()
        self.assertIn('ota_bridge_version=2', state)
        self.assertIn('hpatchz', state)

        # 2) Inspect hpatch-delta package
        (app_files / 'ota-request').write_text('ota-inspect\nn2\nota-upload.pkg\n')
        subprocess.run(['sh', str(OTA_BOOT_SRC)], env=env, check=True)
        reply = (app_files / 'ota-reply').read_text()
        self.assertTrue(reply.startswith('n2\nOK\n'), reply)
        self.assertIn('package_kind=hpatch-delta', reply)
        self.assertIn('super_compatible=1', reply)
        pkg_sha = sha256_file(pkg_tar)

        # 3) Apply online
        (app_files / 'ota-request').write_text(f'ota-install\nn3\n{pkg_sha}\n0\n')
        subprocess.run(['sh', str(OTA_BOOT_SRC)], env=env, check=True)
        reply3 = (app_files / 'ota-reply').read_text()
        self.assertTrue(reply3.startswith('n3\nOK\nONLINE_APPLIED'), reply3)

        # Verify reconstructed ESP contents bit-for-bit
        self.assertEqual(gzip.decompress((src_esp / 'EFI/SQ2Nat/initramfs.cpio.gz').read_bytes()), raw_new)
        self.assertEqual(gzip.decompress((src_esp / 'EFI/SQ2Res/initramfs.cpio.gz').read_bytes()), raw_new)
        self.assertEqual((src_esp / 'EFI/SQ2Nat/Image').read_bytes(), img_new)
        self.assertFalse((src_esp / 'obsolete.txt').exists())
        self.assertEqual((src_esp / 'SPX-BOOT-SOURCE.txt').read_text(), 'LOCAL\n')
        self.assertIn('STATUS=APPLIED_PENDING_REBOOT', (src_esp / 'SPX-OTA-RESULT.txt').read_text())

    def test_ota_stage_offline_super_and_esp_hpatch(self):
        td = self.tmp / 'offline-stage'
        td.mkdir(parents=True, exist_ok=True)
        src_esp, dst_esp, raw_new, img_new = self._make_mock_esp_pair(td)

        # Mock 2-slice super (1 patched, 1 COPY)
        mib = 1048576
        total_super = 4 * mib
        s1_old = os.urandom(mib)
        s1_new = bytearray(s1_old)
        s1_new[2048:6144] = b'S' * 4096
        s1_new = bytes(s1_new)
        s2_same = os.urandom(512 * 1024)

        super_dev = td / 'super.img'
        buf = bytearray(total_super)
        buf[mib:mib + len(s1_old)] = s1_old
        buf[2 * mib:2 * mib + len(s2_same)] = s2_same
        super_dev.write_bytes(buf)

        (td / 's1.old').write_bytes(s1_old)
        (td / 's1.new').write_bytes(s1_new)
        p_s1 = td / 's1.hdiff'
        run_hdiff(HDIFFZ, HPATCHZ_HOST, td / 's1.old', td / 's1.new', p_s1, threads=4, mem_mode=True)

        # Expected final super: s1_new at 1 MiB, s2_same at 2 MiB (4 KiB shift test: put s2 at 2MiB+4096!)
        dst_s2_off = 2 * mib + 4096
        expected = bytearray(total_super)
        expected[mib:mib + len(s1_new)] = s1_new
        expected[dst_s2_off:dst_s2_off + len(s2_same)] = s2_same
        expected_sha = sha256_bytes(expected)

        super_tsv = (
            f'system_a\t{mib}\t{len(s1_new)}\t{len(s1_old)}\t{sha256_bytes(s1_old)}\t{sha256_bytes(s1_new)}\tpayload/super-hpatch/system_a.hdiff\t{mib}\n'
            f'vendor_a\t{dst_s2_off}\t{len(s2_same)}\t{len(s2_same)}\t{sha256_bytes(s2_same)}\t{sha256_bytes(s2_same)}\tCOPY\t{2 * mib}\n'
        ).encode('utf-8')
        pkg_tar = td / 'delta-full.tar.gz'
        self._build_mock_hpatch_tar(
            pkg_tar, 'v1.1.1', src_esp, dst_esp,
            super_info={
                'total_bytes': total_super,
                'dst_super_sha256': expected_sha,
                'tsv_bytes': super_tsv,
                'files': [('payload/super-hpatch/system_a.hdiff', p_s1)],
            },
        )
        data_dir = td / 'data'
        (data_dir / 'ota').mkdir(parents=True, exist_ok=True)
        shutil.copy2(pkg_tar, data_dir / 'ota/pending.pkg')
        pkg_sha = sha256_file(pkg_tar)
        (src_esp / 'SPX-OTA-PENDING').write_text(
            f'PACKAGE_REL=ota/pending.pkg\nPACKAGE_SHA256={pkg_sha}\n'
            'PACKAGE_KIND=hpatch-delta\nAPPLY_SUPER=1\nWIPE_DATA=0\nVERSION=v1.1.1\n'
        )
        env = dict(
            os.environ,
            SPX_OTA_ESP=str(src_esp),
            SPX_OTA_RUN=str(td / 'run'),
            SPX_OTA_TOOL=str(self.ota_tool),
            SPX_OTA_HPATCHZ=str(HPATCHZ_HOST),
            SPX_OTA_SUPER_DEV=str(super_dev),
            SPX_OTA_SUPER_SLICES=str(td / 'no-slices'),
            SPX_OTA_DATA_DIR=str(data_dir),
            SPX_OTA_NO_REBOOT='1',
            SPX_OTA_CONSOLE='',
        )
        res = subprocess.run(['sh', str(OTA_STAGE_SRC)], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + '\n' + res.stderr + '\n' + (src_esp / 'SPX-OTA-LAST.log').read_text())
        self.assertEqual(sha256_file(super_dev), expected_sha)
        self.assertEqual(gzip.decompress((src_esp / 'EFI/SQ2Nat/initramfs.cpio.gz').read_bytes()), raw_new)
        self.assertEqual((src_esp / 'EFI/SQ2Nat/Image').read_bytes(), img_new)
        self.assertIn('STATUS=OK', (src_esp / 'SPX-OTA-RESULT.txt').read_text())

    def test_java_online_ota_catalog_resolver(self):
        classes = self.tmp / 'java-classes'
        classes.mkdir(parents=True, exist_ok=True)
        harness = self.tmp / 'ResolverTest.java'
        harness.write_text(
            """import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import org.surface.advancedcontrol.OnlineOtaCatalog;
public class ResolverTest {
  static void eq(Object a, Object b, String msg) {
    if (!String.valueOf(a).equals(String.valueOf(b))) {
      throw new AssertionError(msg + ": got=" + a + " want=" + b);
    }
  }
  public static void main(String[] args) throws Exception {
    String json = new String(Files.readAllBytes(Paths.get(args[0])), StandardCharsets.UTF_8);
    OnlineOtaCatalog.Catalog cat = OnlineOtaCatalog.parse(json);
    // Bridge v2 + hpatchz: picks compact hpatch-delta
    OnlineOtaCatalog.Resolution r1 = OnlineOtaCatalog.resolveBestUpdate(cat, "v1.1.0", "sha110", 2, true);
    eq(r1.status, "UPDATE_AVAILABLE", "v1.1.0 v2 status");
    eq(r1.pkg.kind, "hpatch-delta", "v1.1.0 v2 kind");
    eq(r1.legacyFallback, false, "v1.1.0 v2 legacyFallback");
    // Bridge v1 (standalone APK on old system): picks legacy bootstrap package
    OnlineOtaCatalog.Resolution r2 = OnlineOtaCatalog.resolveBestUpdate(cat, "v1.0.5", "sha105", 1, false);
    eq(r2.status, "UPDATE_AVAILABLE", "v1.0.5 v1 status");
    eq(r2.pkg.kind, "super-delta", "v1.0.5 v1 kind");
    eq(r2.legacyFallback, true, "v1.0.5 v1 legacyFallback");
    // Already latest
    OnlineOtaCatalog.Resolution r3 = OnlineOtaCatalog.resolveBestUpdate(cat, "v1.1.1", "sha111", 2, true);
    eq(r3.status, "UP_TO_DATE", "v1.1.1 up to date");
    // Mirror prefix helper
    eq(OnlineOtaCatalog.applyMirror("https://github.com/a/b", "https://gh-proxy.com/"),
       "https://gh-proxy.com/https://github.com/a/b", "mirror");
    System.out.println("JAVA_RESOLVER_OK");
  }
}
"""
        )
        sample_json = self.tmp / 'sample-index.json'
        sample_json.write_text(json.dumps({
            'schema': 1,
            'repo': 'lhf1a/googlebookos_surface_pro_x',
            'latest_version': 'v1.1.1',
            'latest_changelog_zh': '测试',
            'latest_changelog_en': 'test',
            'mirrors': ['https://gh-proxy.com/'],
            'versions': [
                {'version': 'v1.0.5', 'super_sha256': 'sha105', 'esp_archive_bytes': 300},
                {'version': 'v1.1.0', 'super_sha256': 'sha110', 'esp_archive_bytes': 300},
                {'version': 'v1.1.1', 'super_sha256': 'sha111', 'esp_archive_bytes': 300},
            ],
            'hpatch_deltas': [
                {
                    'from_version': 'v1.1.0', 'to_version': 'v1.1.1',
                    'from_super_sha256': 'sha110', 'to_super_sha256': 'sha111',
                    'super_mode': 'hpatch', 'archive_name': 'hp.tar.gz',
                    'archive_bytes': 20, 'archive_sha256': 'a' * 64,
                    'download_url': 'https://example.com/hp.tar.gz',
                    'min_bridge_version': 2, 'required_capability': 'hpatchz',
                },
            ],
            'legacy_bootstrap_packages': [
                {
                    'from_versions': ['v1.0.5'], 'to_version': 'v1.1.1',
                    'from_super_sha256': 'sha105', 'to_super_sha256': 'sha111',
                    'package_type': 'super-delta', 'archive_name': 'sd.tar.gz',
                    'archive_bytes': 600, 'archive_sha256': 'b' * 64,
                    'download_url': 'https://example.com/sd.tar.gz',
                    'min_bridge_version': 1,
                },
            ],
            'full_releases': [],
        }))
        subprocess.run([
            'javac', '--release', '8', '-encoding', 'UTF-8', '-d', str(classes),
            str(ROOT / 'probe/advanced-control/OnlineOtaCatalog.java'),
            str(harness),
        ], check=True)
        out = subprocess.check_output(['java', '-cp', str(classes), 'ResolverTest', str(sample_json)], text=True)
        self.assertIn('JAVA_RESOLVER_OK', out)


if __name__ == '__main__':
    unittest.main()
