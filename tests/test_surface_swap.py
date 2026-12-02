import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'probe/test2/surface-swap-boot'
SIZE = 6442450944

# Only privileged/block operations are mocked. The real shell, permissions,
# stat, awk, swapoff and cleanup are exercised.
FAKE = r"""import os,sys,subprocess,json
from pathlib import Path
args=sys.argv[1:]; op=args[0]; root=Path(os.environ['FIXTURE'])
with (root/'calls').open('a') as f:f.write(json.dumps(args)+'\n')
if op=='stat' and args[-1]==str(root/'userdata'):
 print('103 1');sys.exit(0)
if op=='swapoff':
 if os.environ.get('FAIL')=='swapoff':sys.exit(4)
 (root/'swaps').write_text('Filename Type Size Used Priority\n');sys.exit(0)
if op in ('dd','mkswap','swapon'):
 sys.stderr.write('unexpected '+op+'\n');sys.exit(99)
p=subprocess.run(['busybox']+args,capture_output=True)
if op=='stat' and p.returncode==0 and '%u' in args[args.index('-c')+1]:
 out=p.stdout.decode();out=out.replace(str(os.getuid())+':','0:',1)
 sys.stdout.write(out)
else:sys.stdout.buffer.write(p.stdout)
sys.stderr.buffer.write(p.stderr);sys.exit(p.returncode)
"""


class SwapFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.p = Path(self.temp.name); self.data = self.p/'data'; self.data.mkdir()
        self.directory = self.data/'.surface-swap'; self.file = self.directory/'swapfile'
        self.swaps = self.p/'swaps'; self.swaps.write_text('Filename Type Size Used Priority\n')
        (self.p/'mountinfo').write_text('1 0 259:1 / '+str(self.data)+' rw - ext4 /dev/fixture rw\n')
        (self.p/'fake.py').write_text(FAKE)
        text = SOURCE.read_text().replace('bb() { /debug_ramdisk/busybox "$@"; }',
                                          'bb() { "$PYTHON" "$FAKE_BB" "$@"; }')
        text = text.replace('/dev/block/by-name/userdata', str(self.p/'userdata'))
        text = text.replace('/proc/self/mountinfo', str(self.p/'mountinfo'))
        text = text.replace('/proc/swaps', str(self.swaps)).replace('/data', str(self.data))
        self.script = self.p/'helper'; self.script.write_text(text)
        self.env = dict(os.environ, FIXTURE=str(self.p), FAKE_BB=str(self.p/'fake.py'), PYTHON=sys.executable)

    def run_helper(self, **env):
        return subprocess.run(['sh', str(self.script), '--android-data'], env=dict(self.env, **env),
                              capture_output=True, text=True)

    def calls(self, op):
        calls_file = self.p/'calls'
        if not calls_file.exists():
            return []
        return [x for x in map(json.loads, calls_file.read_text().splitlines()) if x[0] == op]

    def test_fresh_boot_never_creates_or_enables_swapfile(self):
        r = self.run_helper(); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('SWAP_DISABLED_ZRAM_MANAGED', r.stdout)
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.file.exists())
        for op in ('dd', 'mkswap', 'swapon', 'swapoff'):
            self.assertFalse(self.calls(op))

    def test_legacy_swapfile_and_staging_cleaned_up_safely(self):
        self.directory.mkdir(mode=0o700)
        with self.file.open('wb') as f:
            f.truncate(SIZE)
        self.file.chmod(0o600)
        tmp = self.directory/'.swapfile.new'
        tmp.write_text('interrupted'); tmp.chmod(0o600)
        r = self.run_helper(); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('SWAP_LEGACY_REMOVED bytes='+str(SIZE), r.stdout)
        self.assertIn('SWAP_DISABLED_ZRAM_MANAGED', r.stdout)
        self.assertFalse(self.file.exists())
        self.assertFalse(tmp.exists())
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.calls('swapoff'))

    def test_active_legacy_swapfile_swapped_off_before_removal(self):
        self.directory.mkdir(mode=0o700)
        with self.file.open('wb') as f:
            f.truncate(SIZE)
        self.file.chmod(0o600)
        self.swaps.write_text('Filename Type Size Used Priority\n'+str(self.file)+' file 6291452 0 -2\n')
        r = self.run_helper(); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.calls('swapoff')), 1)
        self.assertFalse(self.file.exists())
        self.assertFalse(self.directory.exists())

    def test_swapoff_failure_preserves_file_for_retry(self):
        self.directory.mkdir(mode=0o700)
        with self.file.open('wb') as f:
            f.truncate(SIZE)
        self.file.chmod(0o600)
        self.swaps.write_text('Filename Type Size Used Priority\n'+str(self.file)+' file 6291452 0 -2\n')
        r = self.run_helper(FAIL='swapoff'); self.assertNotEqual(r.returncode, 0)
        self.assertIn('SWAP_ERROR: swapoff', r.stderr)
        self.assertTrue(self.file.exists())

    def test_wrong_device_and_readonly_data(self):
        for mount in ['1 0 259:2 / '+str(self.data)+' rw - ext4 /dev/other rw\n',
                      '1 0 259:1 / '+str(self.data)+' ro - ext4 /dev/fixture ro\n',
                      '1 0 259:1 / '+str(self.data)+' rw - tmpfs tmpfs rw\n']:
            (self.p/'mountinfo').write_text(mount)
            r = self.run_helper(); self.assertNotEqual(r.returncode, 0); self.assertIn('userdata-not-rw-ext4', r.stderr)

    def test_directory_symlink_preserves_victim(self):
        victim = self.p/'victim'; victim.mkdir(); (victim/'keep').write_text('pristine')
        self.directory.symlink_to(victim, target_is_directory=True)
        r = self.run_helper(); self.assertNotEqual(r.returncode, 0); self.assertIn('directory-symlink', r.stderr)
        self.assertEqual((victim/'keep').read_text(), 'pristine')

    def test_foreign_or_symlink_files_never_deleted(self):
        self.directory.mkdir(mode=0o700)
        self.file.write_text('preserve'); self.file.chmod(0o600)
        r = self.run_helper(); self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.file.read_text(), 'preserve')
        self.file.unlink()
        victim = self.p/'victim'; victim.write_text('preserve')
        self.file.symlink_to(victim)
        r = self.run_helper(); self.assertNotEqual(r.returncode, 0); self.assertIn('existing-file-type', r.stderr)
        self.assertEqual(victim.read_text(), 'preserve')
        self.file.unlink()
        tmp = self.directory/'.swapfile.new'; tmp.symlink_to(victim)
        r = self.run_helper(); self.assertNotEqual(r.returncode, 0); self.assertIn('staging-file-type', r.stderr)
        self.assertEqual(victim.read_text(), 'preserve')


class BootGate(unittest.TestCase):
    def run_gate(self, cmdline='sq2.native=ssd sq2.el2=1', with_partitions=False):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td); (p/'bin').mkdir(); (p/'run').mkdir(); (p/'logs').mkdir()
            (p/'cmdline').write_text(cmdline+'\n')
            if 'sq2.native=usb' not in cmdline:
                (p/'run/sq2-ssd-device').write_text('/dev/sdz\n')
            (p/'logs/storage-data-ready').write_text('1\n')
            ns = p/'bin/nsenter'
            ns.write_text('#!/bin/sh\necho INNER_STAGE_REACHED\n')
            ns.chmod(0o755)
            grow = p/'bin/grow-image-userdata'
            grow.write_text(f'#!/bin/sh\necho GROW_RAN\ntouch "{p}/run/spx-userdata-ready"\n')
            grow.chmod(0o755)
            part_file = p/'partitions'
            if with_partitions:
                part_file.write_text('userdata\n')
            text = SOURCE.read_text().replace('export PATH=/bin:/sbin', f'export PATH={p}/bin:/usr/bin:/bin')
            for old, new in [('/proc/cmdline', p/'cmdline'),
                             ('/run/surface-swap-lock', p/'run/lock'),
                             ('/run/sq2-ssd-device', p/'run/sq2-ssd-device'),
                             ('/logs/storage-data-ready', p/'logs/storage-data-ready'),
                             ('/logs/userdata-grow.txt', p/'logs/userdata-grow.txt'),
                             ('/run/spx-userdata-ready', p/'run/spx-userdata-ready'),
                             ('/etc/sq2-ssd-partitions', part_file)]:
                text = text.replace(old, str(new))
            script = p/'helper'; script.write_text(text)
            r = subprocess.run(['sh', str(script)], capture_output=True, text=True)
            grow_log = (p/'logs/userdata-grow.txt').read_text() if (p/'logs/userdata-grow.txt').exists() else ''
            return r, grow_log

    def test_runs_userdata_grow_and_cleanup_on_persistent_boot(self):
        r, grow_log = self.run_gate(with_partitions=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('GROW_RAN', grow_log)
        self.assertIn('INNER_STAGE_REACHED', r.stdout)

    def test_disabled_rescue_and_nonpersistent_skip(self):
        for cmd in ['sq2.native=ssd sq2.swap=0', 'sq2.native=ssd sq2.rescue=1', 'sq2.native=usb']:
            r, _ = self.run_gate(cmdline=cmd)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('SWAP_SKIPPED_', r.stdout)
            self.assertNotIn('INNER_STAGE_REACHED', r.stdout)

    def test_sq2_swap_zero_still_grows_userdata(self):
        r, grow_log = self.run_gate(cmdline='sq2.native=ssd sq2.swap=0', with_partitions=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('GROW_RAN', grow_log)
        self.assertIn('SWAP_SKIPPED_DISABLED_AFTER_GROW', r.stdout)
        self.assertNotIn('INNER_STAGE_REACHED', r.stdout)


if __name__ == '__main__':
    unittest.main()
