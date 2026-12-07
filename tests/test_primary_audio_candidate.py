"""Regression for the opt-in donor adaptation; private ELF is never committed.

SQ2_AUDIO_DONOR points at the mic-corrected input ELF. QEMU executes the literal
patched ARM64 instructions with only the device-open leaves stubbed out.
"""
import importlib.util
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'primary_audio', ROOT/'scripts/prepare-sq2-primary-audio.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class InputTests(unittest.TestCase):
    def test_rejects_unrecognized_input(self):
        with self.assertRaises(ValueError):
            module.prepare(b'not an ELF')


class VolumeDescriptorTests(unittest.TestCase):
    @staticmethod
    def library(code, executable=True):
        header = bytearray(120)
        header[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<HH', header, 16, 3, 183)
        struct.pack_into('<Q', header, 32, 64)
        struct.pack_into('<HH', header, 54, 56, 1)
        struct.pack_into('<IIQQQQ', header, 64, 1, 5 if executable else 4,
                         len(header), 0, 0, len(code))
        return bytes(header) + code

    def test_only_volume_store_changes_and_reuse_is_idempotent(self):
        code = module.DESCRIPTOR_PREFIX + module.VOLUME_CTRL + module.DESCRIPTOR_SUFFIX
        original = self.library(code)
        fixed = module.mixer_volume_descriptor(original)
        pos = len(original) - len(code) + len(module.DESCRIPTOR_PREFIX)
        self.assertEqual(fixed, original[:pos] + module.VOLUME_NONE + original[pos + 4:])
        self.assertEqual(sum(a != b for a, b in zip(original, fixed)), 1)
        self.assertEqual(module.mixer_volume_descriptor(fixed), fixed)

    def test_rejects_missing_ambiguous_or_non_executable_store(self):
        code = module.DESCRIPTOR_PREFIX + module.VOLUME_CTRL + module.DESCRIPTOR_SUFFIX
        for data in (self.library(b'other'), self.library(code * 2), self.library(code, False)):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                module.mixer_volume_descriptor(data)


class SpeakerRuntimeTests(unittest.TestCase):
    def test_install_updates_hal_and_speaker_service_on_repeated_assembly(self):
        records = {}
        bodies = {'etc/sq2-audio/audio-hal': b'donor', 'etc/shadow': b'identity',
                  'bin/audio-framework-boot': b'# existing helper\n' + module.AUDIO_RESTART,
                  module.AUDIO_APEX: b'audio apex'}
        with patch.object(module, 'prepare', return_value=b'patched'), \
             patch.object(module, 'build_dynamics_library', return_value=b'fixed effect'), \
             patch.object(module, 'build_dynamics_jar', return_value=b'dex jar'):
            for _ in range(2):
                module.install(bodies, records, lambda mode: mode)
                self.assertEqual(bodies['etc/sq2-audio/audio-hal'], b'patched')
                self.assertEqual(bodies[module.DYNAMICS_JAR], b'dex jar')
                self.assertIn(b'/vendor/framework/spx-speaker-dynamics.jar', bodies[module.DYNAMICS_RC])
                self.assertEqual(records[module.DYNAMICS_JAR], 0o100644)
                self.assertEqual(records[str(Path(module.DYNAMICS_JAR).parent)], 0o040755)
                self.assertEqual(bodies['etc/shadow'], b'identity')
                self.assertEqual(bodies[module.DYNAMICS_LIB], b'fixed effect')
                self.assertEqual(records[module.DYNAMICS_LIB], 0o100644)
                self.assertEqual(bodies['bin/audio-framework-boot'],
                                 b'# existing helper\n' + module.EFFECT_BOOT + module.AUDIO_RESTART)


@unittest.skipUnless(os.environ.get('SQ2_AUDIO_DONOR'),
                     'set SQ2_AUDIO_DONOR to the private mic-corrected donor')
class InstructionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for tool in ('aarch64-linux-gnu-as', 'aarch64-linux-gnu-objcopy',
                     'aarch64-linux-gnu-gcc', 'qemu-aarch64'):
            if not shutil.which(tool):
                raise RuntimeError('Required test tool missing: ' + tool)
        cls.original = Path(os.environ['SQ2_AUDIO_DONOR']).read_bytes()
        cls.candidate = module.prepare(cls.original)

    def execute(self, code, source):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p/'check.S').write_text('.text\n.global testfn\ntestfn:\n' + code)
            (p/'check.c').write_text(source)
            subprocess.run(['aarch64-linux-gnu-gcc', '-static', 'check.c',
                            'check.S', '-o', 'check'], cwd=p, check=True,
                           capture_output=True)
            result = subprocess.run(['qemu-aarch64', './check'], cwd=p,
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stderr, '')
            return result.stdout

    @staticmethod
    def literal(data):
        return '.byte ' + ','.join(map(str, data)) + '\n'

    def test_only_expected_executable_ranges_change(self):
        self.assertEqual(hashlib.sha256(self.candidate).hexdigest(), module.OUTPUT)
        self.assertEqual(len(self.original), len(self.candidate))
        restored = bytearray(self.candidate)
        for a, n in ((0xd1a7c, 36), (0xd1af4, 8), (0xd1bc8, 40), (0xd1f04, 12)):
            restored[a:a+n] = self.original[a:a+n]
        self.assertEqual(hashlib.sha256(restored).hexdigest(), module.BUFFERED)
        self.assertEqual(module.prepare(bytes(restored)), self.candidate)
        for a, n in ((0x9bc0c, 48), (0xd6734, 72)):
            restored[a:a+n] = self.original[a:a+n]
        self.assertEqual(bytes(restored), self.original)

    def test_component_reuse_is_idempotent(self):
        self.assertEqual(module.prepare(self.candidate), self.candidate)

    def test_assembly_installs_the_patched_donor(self):
        bodies = {'etc/sq2-audio/audio-hal': self.original,
                  'bin/audio-framework-boot': b'# existing helper\n' + module.AUDIO_RESTART,
                  module.AUDIO_APEX: b'audio apex'}
        records = {}
        with patch.object(module, 'build_dynamics_library', return_value=b'fixed effect'), \
             patch.object(module, 'build_dynamics_jar', return_value=b'dex jar'):
            module.install(bodies, records, lambda mode: mode)
            self.assertEqual(bodies['etc/sq2-audio/audio-hal'], self.candidate)
            self.assertEqual(bodies['bin/audio-framework-boot'],
                                 b'# existing helper\n' + module.EFFECT_BOOT + module.AUDIO_RESTART)

    def test_literal_start_and_transfer_dispatch(self):
        # Execute the actual donor register/branch layouts; stand in for the two
        # ALSA methods and the caller's logging/return continuations.
        for start in (True, False):
            if start:
                base, size, alternate, alt_size = 0xd1a7c, 36, 0xd1af4, 8
                success, capture, output = 0xd1ab8, 0xd46a0, 0xeeab0
            else:
                base, size, alternate, alt_size = 0xd1bc8, 40, 0xd1f04, 12
                success, capture, output = 0xd1c08, 0xd5a70, 0xeeb00
            sections = {
                base: self.literal(self.candidate[base:base+size]),
                base + size: 'b finish',
                success: 'mov w9,#1\nstr w9,[x19,#4]\nb finish',
                alternate: self.literal(self.candidate[alternate:alternate+alt_size]),
                capture: 'mov w9,#1\nstr w9,[x0,#8]\nldr w0,[x0]\nret',
                output: 'mov w9,#2\nstr w9,[x0,#8]\nldr w0,[x0]\nret',
            }
            if not start:
                sections[0xd1e34] = 'b finish'
            code = ('stp x19,x20,[sp,#-32]!\nstr x30,[sp,#16]\n'
                    'mov x19,x0\nmov x20,x3\nsite:\n')
            for address, body in sorted(sections.items()):
                code += f'.org site+{address-base}\n{body}\n'
            code += 'finish: ldr x30,[sp,#16]\nldp x19,x20,[sp],#32\nret\n'
            source = r"""
            #include <stdio.h>
            extern int testfn(void*);
            int main(void) {
                for(int capture=0;capture<2;++capture)
                    for(int fail=0;fail<2;++fail) {
                        int ctx[40]={0}; ctx[0]=fail?-5:0;
                        ((unsigned char*)ctx)[132]=capture;
                        int ret=testfn(ctx);
                        printf("%d %d %d\n",ret,ctx[1],ctx[2]);
                    }
                return 0;
            }"""
            with self.subTest(start=start):
                self.assertEqual(self.execute(code, source),
                                 f'0 {int(start)} 2\n-5 0 2\n0 1 1\n-5 0 1\n')

    def test_latency_primary_only(self):
        source = r'''
        #include <stdio.h>
        extern int testfn(void*,void*);
        int main(void) {
            unsigned v[36]={0}; v[34]=1;
            unsigned t[][2]={{1,2},{1,4096},{1,0},{0,0},{0,16},{9,0}};
            for(int i=0;i<6;i++) {
                v[33]=t[i][0];v[32]=t[i][1];
                printf("%d\n",testfn(0,v));
            }return 0;
        }'''
        for data, primary in ((self.original, 85), (self.candidate, 10)):
            result = self.execute(self.literal(data[0x9bc00:0x9bc3c]), source)
            self.assertEqual(result, f'{primary}\n10\n85\n85\n10\n85\n')

    def test_physical_ring_capture_external_and_larger_requests(self):
        source = r'''
        #include <stdio.h>
        #include <string.h>
        extern long testfn(void*,void*);
        int main(void) {
            unsigned char d[16]={0},c[208]={0}; c[200]=1;
            long sizes[]={240,480,1920,4096,5760,8192,16384};
            for(int ext=0;ext<2;ext++)for(int in=0;in<2;in++)
            for(int j=0;j<7;j++) {
                d[12]=ext; unsigned dir=in?0x10000000:0;
                memcpy(d+8,&dir,4);memcpy(c+112,&sizes[j],8);
                printf("%ld\n",testfn(d,c));
            }
            c[200]=0;
            printf("%ld\n",testfn(d,c));
            return 0;
        }'''
        for data, modified in ((self.original, False), (self.candidate, True)):
            code = ('stp x20,x21,[sp,#-64]!\nstr x30,[sp,#16]\n'
                    'mov x20,x0\nmov x21,x1\nsite:\n'
                    + self.literal(data[0xd6734:0xd677c]) +
                    'ldr x30,[sp,#16]\nldp x20,x21,[sp],#64\nret\n'
                    '.org site+0x238\nmov x0,#-1\nb site+72\n'
                    '.org site+0x170c\nmov x0,x2\nret\n'
                    '.org site+0x1a3c\nmov x0,x2\nret\n')
            result = list(map(int, self.execute(code, source).splitlines()))
            expected = [
                1 if ext else max(n, 5760) if modified and not inp else n
                for ext in (0, 1) for inp in (0, 1)
                for n in (240, 480, 1920, 4096, 5760, 8192, 16384)]
            self.assertEqual(result, expected + [-1])


if __name__ == '__main__':
    unittest.main()
