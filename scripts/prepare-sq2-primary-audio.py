#!/usr/bin/env python3
"""Build the physical-playback adaptation from the mic-corrected donor HAL.

The standalone CLI generates the patched HAL. Image assembly also installs the
Android speaker dynamics service in the vendor overlay.
"""
import argparse
import hashlib
import io
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path


BASE = '774cd7e731bd5a5fcda6edbde6e97464bd0e04acc1603c3be7b0dbe7a69561ea'
BUFFERED = '65ecd30b575ab81517d86456386842faa65496075216c8c6ae8d2dd7ef8af6e1'
OUTPUT = '079c9a14fa60ce5247d2542947bd10a56db6f967d3844824319dea875f0ee078'

# Donor 16373615, ModulePrimary::getNominalLatencyMs. The presence check is
# before this range. Use the existing 10ms return for PRIMARY output as well.
LATENCY = """
    ldp w9,w8,[x1,#128]
    cbz w8,input
    cmp w8,#1
    b.ne normal
    tbnz w9,#1,low
    tbnz w9,#12,low
normal: mov w0,#85
    ret
input: ldr w8,[x1,#128]
    tbz w8,#4,normal
low: mov w0,#10
    ret
"""

# Built-in proxy creation, not the framework transfer size. With the stock
# four periods, 5760 frames gives the known working 4 x 1440 physical layout
# at 48kHz. Preserve larger requests and capture; external proxy still receives
# its original boolean argument. Keep the original failure and join targets.
PROXY = """
    ldrb w8,[x21,#200]
    tbz w8,#0,.+(0xd696c-0xd6738)
    ldrb w9,[x20,#12]
    add x8,sp,#32
    add x1,x21,#136
    mov x0,x20
    cmp w9,#1
    b.eq external
    ldr x2,[x21,#112]
    ldr w9,[x20,#8]
    cbnz w9,builtin
    mov x9,#5760
    cmp x2,x9
    csel x2,x9,x2,lo
builtin: bl .+(0xd7e40-0xd676c)
    b end
external: mov w2,#1
    bl .+(0xd8170-0xd6778)
end:
"""


# Dispatch non-stub StreamPrimary playback to the donor's synchronous ALSA
# start/transfer methods. Both use the StreamAlsaBase device proxy at +216.
# Capture keeps its MonoPipe path and timer, and the prior stub dispatch runs
# before these sites. Preserve the donor's original error logging and status.
# The two short continuations fit in alignment padding after unconditional
# primary thunk branches. The build accepts only the known donor layouts.
PHYSICAL_PLAYBACK = [
    (0xd1a7c, 36, '''
    mov x0,x19
    ldrb w8,[x19,#132]
    cbz w8,.+(0xd1af4-0xd1a84)
    bl .+(0xd46a0-0xd1a88)
    cbz w0,.+(0xd1ab8-0xd1a8c)
    adr x1,.+(0xe817-0xd1a90)
    adr x2,.+(0x16f0c-0xd1a94)
    adr x3,.+(0xafce-0xd1a98)
    nop
    '''),
    (0xd1af4, 8, '''
    bl .+(0xeeab0-0xd1af4)
    b .+(0xd1a8c-0xd1af8)
    '''),
    (0xd1bc8, 40, '''
    mov x0,x19
    mov x3,x20
    ldrb w8,[x19,#132]
    cbz w8,.+(0xd1f04-0xd1bd4)
    bl .+(0xd5a70-0xd1bd8)
    cbz w0,.+(0xd1c08-0xd1bdc)
    adr x1,.+(0xe817-0xd1be0)
    adr x2,.+(0x16f0c-0xd1be4)
    adr x3,.+(0x1643e-0xd1be8)
    nop
    '''),
    (0xd1f04, 12, '''
    bl .+(0xeeb00-0xd1f04)
    cbnz w0,.+(0xd1be0-0xd1f08)
    b .+(0xd1e34-0xd1f0c)
    '''),
]


def prepare(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest == OUTPUT:
        return data  # Explicit component reuse must not apply the edit twice.
    if digest not in (BASE, BUFFERED):
        raise ValueError('Expected the mic-corrected donor, not a stock or experimental HAL')
    result = bytearray(data)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        edits = [(0x9bc0c, 48, LATENCY), (0xd6734, 72, PROXY)] if digest == BASE else []
        for va, size, asm in edits + PHYSICAL_PLAYBACK:
            (tmp/'edit.s').write_text('.text\n' + asm)
            subprocess.run(['aarch64-linux-gnu-as', 'edit.s', '-o', 'edit.o'], cwd=tmp, check=True)
            subprocess.run(['aarch64-linux-gnu-objcopy', '-O', 'binary', '-j', '.text',
                            'edit.o', 'edit.bin'], cwd=tmp, check=True)
            code = (tmp/'edit.bin').read_bytes()
            if len(code) != size:
                raise ValueError('Assembly no longer fits original code range')
            phoff, = struct.unpack_from('<Q', data, 32)
            entsize, count = struct.unpack_from('<HH', data, 54)
            for i in range(count):
                typ, flags, off, addr, _, length = struct.unpack_from('<IIQQQQ', data, phoff+i*entsize)
                if typ == 1 and flags & 1 and addr <= va and va+size <= addr+length:
                    offset = off+va-addr
                    result[offset:offset+size] = code
                    break
            else:
                raise ValueError('Executable segment not found')
    return bytes(result)


AUDIO_SRC = Path(__file__).resolve().parents[1] / 'probe/audio'
OVERLAY = 'etc/googlebook-security'
DYNAMICS_JAR = OVERLAY + '/framework/spx-speaker-dynamics.jar'
DYNAMICS_RC = OVERLAY + '/etc/init/spx-speaker-dynamics.rc'


AUDIO_APEX = OVERLAY + '/apex/com.android.hardware.audio.apex'
DYNAMICS_LIB = OVERLAY + '/lib64/soundfx/libspxdynamicsaidl.so'

# Constructor of DynamicsProcessingImpl::kDescriptor in the ARM64 audio APEX.
# mov w8,#0x200 / mov w9,#1 initialize insert-last and Volume::CTRL.
# strh w8,[x24,#128] writes the insert flags, strb w9,[x24,#130] the volume flag.
DESCRIPTOR_PREFIX = bytes.fromhex('08408052 29008052 00048052 4ae941f9 08030179 28cd8d52 e80ca072')
VOLUME_CTRL = bytes.fromhex('090b0239')
VOLUME_NONE = bytes.fromhex('1f0b0239')  # strb wzr,[x24,#130]
DESCRIPTOR_SUFFIX = bytes.fromhex('1fb308f8 4001c03d 1f3308f8')

# The APEX linker resolves the effect inside its own namespace. Bind the adapted
# library there before restarting the HALs so the factory reads its new descriptor.
EFFECT_BOOT = b'''speaker_effect=/vendor/lib64/soundfx/libspxdynamicsaidl.so
effect_target=/apex/com.android.hardware.audio/lib64/soundfx/libdynamicsprocessingaidl.so
android /system/bin/restorecon "$speaker_effect"
if [ ! "/proc/1/root$speaker_effect" -ef "/proc/1/root$effect_target" ]; then
    android /system/bin/mount --bind "$speaker_effect" "$effect_target"
fi
android /system/bin/setprop ctl.restart vendor.audio-effect-hal-aidl
'''
AUDIO_RESTART = b'android /system/bin/setprop ctl.restart vendor.audio-hal-aidl\n'


def mixer_volume_descriptor(data):
    if (len(data) < 64 or data[:6] != b'\x7fELF\x02\x01'
            or struct.unpack_from('<HH', data, 16) != (3, 183)):
        raise ValueError('Expected an ARM64 little-endian shared library')
    phoff, = struct.unpack_from('<Q', data, 32)
    entsize, count = struct.unpack_from('<HH', data, 54)
    if entsize < 56 or phoff + entsize * count > len(data):
        raise ValueError('Invalid audio effect program headers')
    stores = []
    for i in range(count):
        typ, flags, off, _, _, size = struct.unpack_from('<IIQQQQ', data, phoff + i * entsize)
        if typ != 1 or not flags & 1:
            continue
        end = off + size
        if end > len(data):
            raise ValueError('Invalid audio effect executable segment')
        for store in (VOLUME_CTRL, VOLUME_NONE):
            pattern = DESCRIPTOR_PREFIX + store + DESCRIPTOR_SUFFIX
            pos = data.find(pattern, off, end)
            while pos >= 0:
                if (pos - off) % 4 == 0:
                    stores.append(pos + len(DESCRIPTOR_PREFIX))
                pos = data.find(pattern, pos + 1, end)
    if len(stores) != 1:
        raise ValueError('Cannot identify the DynamicsProcessing volume descriptor uniquely')
    pos, = stores
    return data[:pos] + VOLUME_NONE + data[pos + len(VOLUME_CTRL):]


def build_dynamics_library(apex):
    with tempfile.TemporaryDirectory(prefix='spx-speaker-effect-') as td:
        work = Path(td)
        with zipfile.ZipFile(io.BytesIO(apex)) as archive:
            with archive.open('apex_payload.img') as src, (work / 'payload.img').open('wb') as dst:
                shutil.copyfileobj(src, dst)
        subprocess.run(['debugfs', '-R', 'dump /lib64/soundfx/libdynamicsprocessingaidl.so effect.so',
                        'payload.img'], cwd=work, check=True, capture_output=True)
        return mixer_volume_descriptor((work / 'effect.so').read_bytes())


def build_dynamics_jar():
    from full_image_advanced_control import _find_sdk
    sdk = _find_sdk()
    platform = sdk / 'android-35/android.jar'
    with tempfile.TemporaryDirectory(prefix='spx-speaker-dynamics-') as td:
        work = Path(td)
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run(['javac', '--release', '8', '-classpath', str(platform),
                        '-d', str(classes), str(AUDIO_SRC / 'DefaultDynamics.java')], check=True)
        output = work / 'spx-speaker-dynamics.jar'
        subprocess.run([str(sdk / 'android-15/d8'), '--min-api', '28', '--lib', str(platform),
                        '--output', str(output), *map(str, sorted(classes.rglob('*.class')))], check=True)
        return output.read_bytes()


def install_dynamics(records, bodies, new_record):
    bodies[DYNAMICS_JAR] = build_dynamics_jar()
    bodies[DYNAMICS_RC] = (AUDIO_SRC / 'spx-speaker-dynamics.rc').read_bytes()
    bodies[DYNAMICS_LIB] = build_dynamics_library(bodies[AUDIO_APEX])
    boot = bodies['bin/audio-framework-boot']
    if boot.count(AUDIO_RESTART) != 1:
        raise ValueError('Cannot identify the audio HAL restart in the boot helper')
    if EFFECT_BOOT + AUDIO_RESTART not in boot:
        bodies['bin/audio-framework-boot'] = boot.replace(AUDIO_RESTART, EFFECT_BOOT + AUDIO_RESTART)
    for path in (DYNAMICS_JAR, DYNAMICS_RC, DYNAMICS_LIB):
        records[path] = new_record(0o100644)
        for parent in Path(path).parents:
            key = parent.as_posix()
            if key != '.' and key not in records:
                records[key] = new_record(0o040755)
                bodies[key] = b''


def install(bodies, records, new_record):
    """Refresh the primary HAL and speaker service after runtime replacements."""
    path = 'etc/sq2-audio/audio-hal'
    bodies[path] = prepare(bodies[path])
    install_dynamics(records, bodies, new_record)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('original', type=Path)
    p.add_argument('candidate', type=Path)
    args = p.parse_args()
    candidate = prepare(args.original.read_bytes())
    with args.candidate.open('xb') as stream:
        stream.write(candidate)
    print(hashlib.sha256(candidate).hexdigest(), args.candidate.resolve())
