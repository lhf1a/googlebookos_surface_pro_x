"""Build the single-slot Surface LPA with the Android System SDK."""
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'probe/euicc'
APK = 'SurfaceEuicc.apk'
PERMISSIONS = 'privapp-permissions-surface-euicc.xml'
STAGE = 'bin/spx-euicc-stage'
ANCHOR = b'exec native-handoff /newroot\n'
HOOK = b'/bin/spx-euicc-stage > /logs/euicc-stage.txt 2>&1 || echo SPX_EUICC_STAGE_SKIPPED\n'


def build_apk(output, sdk):
    tools, public = sdk / 'android-15', sdk / 'android-35/android.jar'
    system = Path(os.environ.get('SPX_SYSTEM_SDK_JAR', sdk / 'android-35/system/android.jar'))
    key = Path(os.environ.get('SPX_ADVANCED_CONTROL_KEYSTORE', ROOT / 'private/advanced-control/signing.keystore'))
    if not system.is_file():
        raise FileNotFoundError('Set SPX_SYSTEM_SDK_JAR to AOSP prebuilts/sdk/35/system/android.jar')
    if not key.is_file():
        raise FileNotFoundError('SurfaceEuicc requires the existing Advanced Control keystore')
    output = Path(output).resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix='spx-lpa-') as work:
        base = Path(work)
        classes, dex = base / 'classes', base / 'dex'
        classes.mkdir()
        dex.mkdir()
        shared = ROOT / 'probe/advanced-control'
        java = sorted(SRC.glob('*.java')) + [shared / 'SettingsTheme.java', shared / 'EsimStrings.java']
        subprocess.run(['javac', '--release', '8', '-encoding', 'UTF-8', '-classpath', system,
                        '-d', classes, *java], check=True)
        subprocess.run([tools / 'd8', '--min-api', '34', '--lib', system, '--output', dex,
                        *sorted(classes.rglob('*.class'))], check=True)
        tmp = base / 'base.apk'
        subprocess.run([tools / 'aapt2', 'link', '--manifest', SRC / 'AndroidManifest.xml',
                        '-I', public, '-o', tmp], check=True)
        with zipfile.ZipFile(tmp, 'a', zipfile.ZIP_DEFLATED) as z:
            z.write(dex / 'classes.dex', 'classes.dex')
        subprocess.run([tools / 'zipalign', '-f', '-P', '16', '4', tmp, base / 'aligned.apk'], check=True)
        subprocess.run([tools / 'apksigner', 'sign', '--ks', key, '--ks-pass', 'pass:android',
                        '--out', output, base / 'aligned.apk'], check=True)
        subprocess.run([tools / 'apksigner', 'verify', output], check=True)
    return output.read_bytes()


def payload(sdk):
    stage = (SRC / 'spx-euicc-stage').read_bytes().replace(b'\r\n', b'\n')
    subprocess.run(['sh', '-n'], input=stage, check=True)
    with tempfile.TemporaryDirectory(prefix='spx-euicc-') as work:
        apk = build_apk(Path(work) / APK, sdk)
    return {
        'etc/spx-euicc': (0o040700, b''),
        'etc/spx-euicc/' + APK: (0o100600, apk),
        'etc/spx-euicc/' + PERMISSIONS: (0o100600, (SRC / PERMISSIONS).read_bytes()),
        STAGE: (0o100755, stage),
    }


def hook(init):
    if init.count(ANCHOR) != 1 or init.count(HOOK) > 1:
        raise ValueError('Expected a single Android handoff for SurfaceEuicc')
    if HOOK not in init:
        init = init.replace(ANCHOR, HOOK + ANCHOR)
    return init


def install(records, bodies, new_record, sdk):
    init = hook(bodies['init'])
    for target, (mode, data) in payload(sdk).items():
        records[target] = new_record(mode)
        bodies[target] = data
    bodies['init'] = init
    return 'etc/spx-euicc/' + APK
