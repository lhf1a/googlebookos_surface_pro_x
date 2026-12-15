"""Tests for SPX 3-layer hardening integration (kernel, initramfs, KSU modules/seed)."""
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import build_device_faker_fork as df_mod
import build_ksu_modules as ksu_mod
import build_ksu_next as ksun
import full_image as fi
import importlib.util
import runtime_boot_policy as rbp
from unittest import mock


def _make_aarch64_elf(machine=183, tail=b''):
    hdr = bytearray(64)
    hdr[0:4] = b'\x7fELF'
    hdr[4] = 2
    hdr[5] = 1
    hdr[6] = 1
    struct.pack_into('<H', hdr, 18, machine)
    return bytes(hdr) + b'\x00' * 16 + tail


def _make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class SpxHardeningIntegrationTests(unittest.TestCase):
    def test_kernel_config_and_df_gpu_vfs_builtin_integration(self):
        kcfg = (ROOT / 'configs/kernel-6.18-hybrid.config').read_text(encoding='utf-8')
        self.assertIn('CONFIG_DF_GPU_VFS=y', kcfg)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / 'kernel'
            (kdir / 'drivers').mkdir(parents=True)
            (kdir / 'drivers/Makefile').write_text('obj-$(CONFIG_KSU) += kernelsu/\n', encoding='utf-8')
            (kdir / 'drivers/Kconfig').write_text('menu "Device Drivers"\nendmenu\n', encoding='utf-8')

            df_src = root / 'df_src'
            (df_src / 'lkm').mkdir(parents=True)
            (df_src / 'include').mkdir(parents=True)
            (df_src / 'include/df_gpu_abi.h').write_text('#define DF_GPU_ABI_VERSION 1\n', encoding='utf-8')
            (df_src / 'lkm/df_gpu_vfs.c').write_text(
                '#include "../include/df_gpu_abi.h"\nMODULE_VERSION("1.0.0");\n',
                encoding='utf-8',
            )

            meta = df_mod.apply_df_gpu_vfs_to_kernel_source(kdir, df_src)
            self.assertEqual(meta['driver_dir'], str(kdir / 'drivers/df_gpu_vfs'))
            self.assertIn('#include "df_gpu_abi.h"', (kdir / 'drivers/df_gpu_vfs/df_gpu_vfs.c').read_text())
            self.assertIn('obj-$(CONFIG_DF_GPU_VFS) += df_gpu_vfs.o', (kdir / 'drivers/df_gpu_vfs/Makefile').read_text())
            self.assertIn('config DF_GPU_VFS', (kdir / 'drivers/df_gpu_vfs/Kconfig').read_text())
            self.assertIn('obj-$(CONFIG_DF_GPU_VFS) += df_gpu_vfs/', (kdir / 'drivers/Makefile').read_text())
            self.assertIn('source "drivers/df_gpu_vfs/Kconfig"', (kdir / 'drivers/Kconfig').read_text())

            # Idempotent on repeat application
            df_mod.apply_df_gpu_vfs_to_kernel_source(kdir, df_src)
            self.assertEqual((kdir / 'drivers/Makefile').read_text().count('df_gpu_vfs/'), 1)
            self.assertEqual((kdir / 'drivers/Kconfig').read_text().count('drivers/df_gpu_vfs/Kconfig'), 1)

    def test_susfs_gcc13_compat_and_ko_validator(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'patch_memory.c').write_text(
                '#define ksu_flush_icache(start, end) caches_clean_inval_pou\n'
                '#define ksu_flush_icache(start, end) __flush_icache_range\n',
                encoding='utf-8',
            )
            (d / 'sus_path.c').write_text('struct path path = {0};\n', encoding='utf-8')
            patched = ksun.patch_susfs_gcc13_compat(d)
            self.assertEqual(patched, ['patch_memory.c', 'sus_path.c'])
            self.assertIn('caches_clean_inval_pou((start), (end))', (d / 'patch_memory.c').read_text())
            self.assertIn('__flush_icache_range((start), (end))', (d / 'patch_memory.c').read_text())
            self.assertIn('struct path path = {};', (d / 'sus_path.c').read_text())

            good_ko = _make_aarch64_elf(tail=b'\x00vermagic=6.18.60-sq2-android1 SMP preempt mod_unload aarch64\x00')
            sha, vm = ksun.validate_susfs_ko_bytes(good_ko, expected_release='6.18.60-sq2-android1')
            self.assertEqual(len(sha), 64)
            self.assertTrue(vm.startswith('6.18.60-sq2-android1 '))
            with self.assertRaisesRegex(ValueError, 'vermagic mismatch'):
                ksun.validate_susfs_ko_bytes(good_ko, expected_release='6.12.0-other')

    def test_build_susfs_ctl_compiles_deterministic_aarch64_elf(self):
        blob1 = fi.build_susfs_ctl()
        blob2 = fi.build_susfs_ctl()
        self.assertEqual(blob1, blob2)
        self.assertEqual(blob1[:6], b'\x7fELF\x02\x01')
        self.assertEqual(struct.unpack_from('<H', blob1, 18)[0], 183)

    def test_boot_hardening_rewrites_init_and_is_idempotent(self):
        expected = b'androidboot.verifiedbootstate=orange androidboot.vbmeta.device_state=unlocked'
        prefix = b"echo 'androidboot.hardware=android-desktop "
        suffix = b" androidboot.slot_suffix=_a' > /run/android-cmdline\n"
        untouched = b'cat /proc/cmdline >> /run/android-cmdline\n'
        reference = (ROOT / 'probe/test2/init-googlebook-native').read_bytes()
        self.assertIn(expected, reference)
        self.assertNotIn(b'androidboot.flash.locked=', reference)
        self.assertNotIn(b'androidboot.selinux=permissive', reference)
        self.assertIn(fi.PROC_HIDEPID_LINE, reference)
        samples = [reference]
        for state in (expected, fi.SPX_LEGACY_STATE, fi.SPX_INCOMPATIBLE_STATE):
            samples.append(b'#!/bin/busybox sh\n' + prefix + state + suffix + untouched +
                           fi.PROC_RBIND_LINE + b'exec native-handoff /newroot\n')
        real = ROOT / 'private/build-inputs/full-image-runtime/files/init'
        if real.is_file():
            samples.append(real.read_bytes())
        for before in samples:
            bodies = {'init': before}
            status = fi.apply_boot_hardening(bodies)
            self.assertEqual(status, {'cmdline_hardened': True, 'proc_hidepid': True})
            result = bodies['init']
            self.assertEqual(result.count(expected), 1)
            self.assertNotIn(b'androidboot.selinux=permissive', result)
            self.assertNotIn(b'androidboot.flash.locked=', result)
            self.assertNotIn(b'androidboot.verifiedbootstate=green', result)
            self.assertIn(untouched, result)
            self.assertEqual(result.count(fi.PROC_HIDEPID_LINE), 1)
            self.assertEqual(fi.apply_boot_hardening(bodies), status)
            self.assertEqual(bodies['init'], result)
            subprocess.run(['sh', '-n'], input=result, check=True, capture_output=True)

    def test_boot_state_conflicts_fail_closed(self):
        line = (b"echo 'androidboot.hardware=android-desktop " + fi.SPX_UEFI_STATE +
                b" androidboot.slot_suffix=_a' > /run/android-cmdline\n")
        for invalid in (line + line, line.replace(b'orange', b'unknown'),
                        line.replace(b'androidboot.slot_suffix', b'androidboot.flash.locked=1 androidboot.slot_suffix')):
            with self.assertRaises(ValueError):
                fi.apply_boot_hardening({'init': invalid})
        # Do not rewrite a platform-provided state or an unrelated init.
        other = b'#!/bin/sh\n# ' + fi.SPX_INCOMPATIBLE_STATE + b'\n' + fi.ANCHOR
        bodies = {'init': other}
        self.assertEqual(fi.apply_boot_hardening(bodies), {'cmdline_hardened': False, 'proc_hidepid': False})
        self.assertEqual(other, bodies['init'])

    def test_bundled_hooks_do_not_rewrite_boot_trust(self):
        for hook in (ROOT / 'configs/ksu-seed').glob('*.sh'):
            text = hook.read_text()
            self.assertNotIn('ro.boot.', text, hook.name)
            self.assertNotIn('androidboot.', text, hook.name)
            self.assertNotIn('> /proc/cmdline', text, hook.name)
            subprocess.run(['sh', '-n', str(hook)], check=True)
        self.assertIn('hidepid=', (ROOT / 'configs/ksu-seed/20_spx_hardening.sh').read_text())

    def test_compile_kernel_passes_neutral_kbuild_user_and_host(self):
        import argparse
        spec = importlib.util.spec_from_file_location('build_lts_test', ROOT / 'scripts/build-lts.py')
        blts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(blts)

        selected = {'kernel_release': '6.18.60-sq2-android1', 'kernel_version': '6.18.60'}
        captured = []
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'source'
            source.mkdir()
            (source / 'Makefile').write_text('VERSION = 6\nPATCHLEVEL = 18\nSUBLEVEL = 60\n', encoding='utf-8')
            cfg = root / 'cfg'
            cfg.write_text('CONFIG_LOCALVERSION="-sq2-android1"\n', encoding='utf-8')
            args = argparse.Namespace(
                source=source,
                build_dir=root / 'build',
                output=root / 'out',
                external_sources=None,
                core_only=True,
                config=cfg,
                resume_build=False,
                cross_compile='/fixture/aarch64-linux-gnu-',
                jobs=2,
            )

            def fake_run(cmd, stdout, stderr):
                captured.append(cmd)
                b = args.build_dir
                if 'olddefconfig' in cmd:
                    (b / 'include/config').mkdir(parents=True, exist_ok=True)
                    (b / 'include/config/kernel.release').write_text('6.18.60-sq2-android1\n')
                if 'Image' in cmd:
                    for rel in ('arch/arm64/boot/Image', 'System.map', 'Module.symvers', 'arch/arm64/boot/dts/qcom/f.dtb'):
                        p = b / rel
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(b'x')
                return subprocess.CompletedProcess(cmd, 0)

            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('KBUILD_BUILD_USER', None)
                os.environ.pop('KBUILD_BUILD_HOST', None)
                with mock.patch.object(blts.subprocess, 'run', side_effect=fake_run):
                    blts.compile_kernel(args, selected)

            self.assertIn('KBUILD_BUILD_USER=build-user', captured[1])
            self.assertIn('KBUILD_BUILD_HOST=build-host', captured[1])

    def test_optional_ksu_modules_validators_and_ordering(self):
        zn = _make_zip({
            'module.prop': b'id=zygisksu\nversion=1.5.3\nversionCode=880\n',
            'customize.sh': b'#!/system/bin/sh\n',
            'lib/arm64-v8a/libzygisk.so': _make_aarch64_elf(),
            'bin/arm64-v8a/zygiskd': _make_aarch64_elf(),
        })
        go = _make_zip({
            'module.prop': b'id=sq2-game-opt\nversion=v1.0.0\nversionCode=100\n',
            'customize.sh': b'#!/system/bin/sh\n',
            'bin/sq2-game-optd': _make_aarch64_elf(),
            'zygisk/arm64-v8a.so': _make_aarch64_elf(),
        })
        df = _make_zip({
            'module.prop': b'id=device_faker\nversion=v1.7.0\nversionCode=20261119\n',
            'customize.sh': b'#!/system/bin/sh\n',
            'uninstall.sh': b'#!/system/bin/sh\n',
            'zygisk/arm64-v8a.so': _make_aarch64_elf(),
        })
        km = _make_zip({
            'module.prop': b'id=oh_my_keymint\nversion=1.4.6\nversionCode=291\n',
            'customize.sh': b'#!/system/bin/sh\n',
            'libs/arm64-v8a/keymint': _make_aarch64_elf(),
            'libs/arm64-v8a/inject': _make_aarch64_elf(),
            'zygisk/arm64-v8a.so': _make_aarch64_elf(),
        })
        hma = _make_zip({
            'module.prop': b'id=hma_oss_zygisk\nversion=oss-177\nversionCode=7304660\n',
            'classes.dex': b'dex\n035\x00',
            'zygisk/arm64-v8a.so': _make_aarch64_elf(),
        })
        fh = _make_zip({
            'module.prop': b'id=zygisk_fusehide\nversion=1.222\nversionCode=222\n',
            'lib/arm64-v8a/libzygisk.so': _make_aarch64_elf(),
        })

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = {}
            for k, v in (('zn', zn), ('go', go), ('df', df), ('km', km), ('hma', hma), ('fh', fh)):
                p = root / f'{k}.zip'
                p.write_bytes(v)
                paths[k] = p

            mods, meta = ksu_mod.resolve_default_ksu_modules(
                zygisk_next_zip=paths['zn'],
                game_opt_zip=paths['go'],
                device_faker_zip=paths['df'],
                keymint_zip=paths['km'],
                hma_oss_zip=paths['hma'],
                fusehide_zip=paths['fh'],
                allow_fetch=False,
            )
            self.assertEqual(
                sorted(mods.keys()),
                [
                    '10-zygisk-next.zip',
                    '20-sq2-game-opt.zip',
                    '30-device_faker.zip',
                    '40-oh_my_keymint.zip',
                    '50-hma_oss.zip',
                    '60-fusehide.zip',
                ],
            )
            self.assertEqual(meta['oh_my_keymint']['versionCode'], '291')
            self.assertEqual(meta['hma_oss']['id'], 'hma_oss_zygisk')
            self.assertEqual(meta['fusehide']['id'], 'zygisk_fusehide')

    def test_prepare_and_install_ksu_seed_has_no_tracked_keybox(self):
        self.assertFalse((ROOT / 'configs/ksu-seed/keybox.xml').exists())
        seed = fi.prepare_ksu_seed(susfs_ctl_bytes=_make_aarch64_elf())
        self.assertFalse(seed['meta']['private_keybox_bundled'])
        self.assertFalse(seed['meta']['susfs_lkm_bundled'])
        self.assertIn('omk_injector.toml', seed['files'])
        self.assertIn('omk_pif_fingerprint.json', seed['files'])
        self.assertIn('hma_default.json', seed['files'])
        self.assertIn('10_spx_susfs.sh', seed['files'])
        self.assertIn('20_spx_hardening.sh', seed['files'])

        records, bodies = {'init': fi.new_record(0o100755)}, {'init': b'#!/bin/sh\n' + fi.ANCHOR}
        installed = fi.install_ksu_seed(records, bodies, seed)
        self.assertIn('etc/sq2-ksu-seed/spx-susfs-ctl', installed)
        self.assertIn('bin/sq2-ksu-modules-boot', bodies)
        self.assertIn(fi.KSU_MODULES_HOOK, bodies['init'])

    def test_sq2_ksu_modules_boot_seeds_once_and_refreshes_susfs_abi(self):
        script = ROOT / 'probe/test2/sq2-ksu-modules-boot'
        subprocess.run(['sh', '-n', str(script)], check=True)
        rbp.apply({'bin/sq2-ksu-modules-boot': script.read_bytes()})

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mock_bin = root / 'mockbin'
            mock_bin.mkdir()
            actions_log = root / 'actions.log'
            nsenter_mock = mock_bin / 'nsenter'
            nsenter_mock.write_text(
                f"""#!/bin/sh
while [ $# -gt 0 ]; do
    case "$1" in
        --) shift; break;;
        *) shift;;
    esac
done
if [ "$1" = /system/bin/getprop ] && [ "$2" = sys.boot_completed ]; then
    echo 1
    exit 0
fi
echo "EXEC:$*" >> "{actions_log}"
exit 0
""",
                encoding='utf-8',
            )
            nsenter_mock.chmod(0o755)
            for tool in ('grep', 'mkdir', 'rmdir', 'seq', 'sleep', 'timeout', 'test', 'unzip', 'sed', 'tr', 'head', 'cp', 'rm', 'cat', 'touch', 'cmp', 'chmod', 'mv', 'od'):
                for cand in (Path('/bin') / tool, Path('/usr/bin') / tool):
                    if cand.exists():
                        (mock_bin / tool).symlink_to(cand)
                        break

            cmdline = root / 'cmdline'
            cmdline.write_text('root=/dev/ram0\n', encoding='utf-8')
            seed_dir = root / 'etc/sq2-ksu-seed'
            seed_dir.mkdir(parents=True)
            for name, _ in fi.KSU_SEED_FILES:
                (seed_dir / name).write_bytes((fi.KSU_SEED_DIR / name).read_bytes())
            (seed_dir / 'spx-susfs-ctl').write_bytes(_make_aarch64_elf(tail=b'CTL_V1'))
            (seed_dir / 'susfs_guard_lkm.ko').write_bytes(
                _make_aarch64_elf(tail=b'\x00vermagic=6.18.60-sq2-android1 SMP preempt mod_unload aarch64\x00')
            )

            data_dir = root / 'data'
            (data_dir / 'adb/modules/oh_my_keymint').mkdir(parents=True)
            omk_daemon = data_dir / 'adb/modules/oh_my_keymint/daemon'
            omk_daemon.write_text('#!/bin/sh\n', encoding='utf-8')
            omk_daemon.chmod(0o755)
            (data_dir / 'misc/keystore/omk').mkdir(parents=True)
            (data_dir / 'misc/keystore/omk/config.toml').write_text('vb_hash = ""\n', encoding='utf-8')
            (data_dir / 'adb/modules/hma_oss_zygisk').mkdir(parents=True)
            (data_dir / 'misc/hide_my_applist_test123').mkdir(parents=True)
            ksud = data_dir / 'adb/ksud'
            ksud.write_text('#!/bin/sh\n', encoding='utf-8')
            ksud.chmod(0o755)

            env = dict(
                os.environ,
                SQ2_TEST_PATH=f'{mock_bin}:/bin:/usr/bin',
                SQ2_CMDLINE=str(cmdline),
                SQ2_KSU_MODULES_LOCK=str(root / 'lock'),
                SQ2_KSU_MODULES_DIR=str(root / 'nonexistent-mods'),
                SQ2_KSU_SEED_DIR=str(seed_dir),
                SQ2_DATA_DIR=str(data_dir),
                SQ2_KSU_EXPECTED_VERSION_FILE=str(root / 'nonexistent-ver'),
                SQ2_BOOT_POLL_RETRIES='2',
                SQ2_BOOT_POLL_SLEEP='0',
                SQ2_KSUD_POLL_RETRIES='2',
                SQ2_KSUD_POLL_SLEEP='0',
            )
            res1 = subprocess.run(['sh', str(script)], env=env, capture_output=True, text=True, check=True)
            self.assertIn('KSU_SEED_FEATURES:saved', res1.stdout)
            self.assertIn('KSU_SEED_STAGED:spx-susfs-ctl', res1.stdout)
            self.assertIn('KSU_SEED_STAGED:susfs_guard_lkm.ko', res1.stdout)
            self.assertIn('KSU_SEED_HOOK:10_spx_susfs.sh', res1.stdout)
            self.assertIn('KSU_SEED_HOOK:20_spx_hardening.sh', res1.stdout)
            self.assertIn('KSU_SEED_HOOK:10_spx_susfs_late.sh', res1.stdout)
            self.assertIn('KSU_SEED_BOOT_HASH:generated', res1.stdout)
            self.assertIn('KSU_SEED_OMK:injector.toml', res1.stdout)
            self.assertIn('KSU_SEED_OMK:pif_fingerprint.json', res1.stdout)
            self.assertIn('KSU_SEED_OMK:vb_hash', res1.stdout)
            self.assertIn('KSU_SEED_OMK:pif_applied', res1.stdout)
            self.assertIn('KSU_SEED_HMA:config.json', res1.stdout)

            boot_hash = (data_dir / 'adb/boot_hash').read_text().strip()
            self.assertEqual(len(boot_hash), 64)
            self.assertIn(f'vb_hash = "{boot_hash}"', (data_dir / 'misc/keystore/omk/config.toml').read_text())

            # Second run must be completely idempotent (no duplicate writes/re-seeds).
            res2 = subprocess.run(['sh', str(script)], env=env, capture_output=True, text=True, check=True)
            self.assertEqual(res2.stdout.strip(), '')
            self.assertEqual((data_dir / 'adb/boot_hash').read_text().strip(), boot_hash)

            # Updating bundled susfs_guard_lkm.ko vermagic must automatically refresh staged LKM.
            (seed_dir / 'susfs_guard_lkm.ko').write_bytes(
                _make_aarch64_elf(tail=b'\x00vermagic=6.18.61-sq2-android1 SMP preempt mod_unload aarch64\x00')
            )
            res3 = subprocess.run(['sh', str(script)], env=env, capture_output=True, text=True, check=True)
            self.assertEqual(res3.stdout.strip(), 'KSU_SEED_STAGED:susfs_guard_lkm.ko')

    def test_build_lts_exposes_new_hardening_flags(self):
        res = subprocess.run(
            [sys.executable, str(ROOT / 'scripts/build-lts.py'), 'full-image', '--help'],
            capture_output=True,
            text=True,
            check=True,
        )
        for flag in (
            '--skip-df-gpu-vfs-builtin',
            '--skip-susfs-lkm',
            '--keymint-zip',
            '--skip-keymint',
            '--hma-oss-zip',
            '--skip-hma-oss',
            '--fusehide-zip',
            '--skip-fusehide',
            '--keybox-xml',
            '--skip-ksu-seed',
        ):
            self.assertIn(flag, res.stdout)


if __name__ == '__main__':
    unittest.main()
