"""Check camera bus selection without accessing devices, kmods or live sysfs."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def fixture(script, split=False, missing=False, duplicate=False, delay='1000',
            control='auto', cmdline='', no_bus=False, other=False, repeat=1):
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        def put(name, text):
            p = root/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text + '\n')
            return p
        def bind(name, target):
            p = root/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.symlink_to(target)
        put('proc/cmdline', cmdline)
        put('sys/firmware/devicetree/base/soc@0/isp@acb3000/compatible',
            'other,soc' if other else 'qcom,sc8180x-camss')
        delays = []
        for bus in ['soc/cam-a', 'soc/cam-b']:
            delays.append(put('sys/'+bus+'/power/autosuspend_delay_ms', delay))
            put('sys/'+bus+'/power/control', control)
            if not no_bus:
                bind('sys/bus/platform/drivers/i2c-qcom-cci/'+bus.split('/')[-1], root/'sys'/bus)
        def sensor(name, bus, num):
            loc = 'sys/soc/'+bus+'/i2c-'+num+'/'+num+'-0055'
            put(loc+'/name', name)
            bind('sys/bus/i2c/drivers/'+name+'/'+num+'-0055', root/loc)
        sensor('ov5693', 'cam-a', '82')
        sensor('ov7251', 'cam-a', '13')
        if not missing:
            sensor('ov13858', 'cam-b' if split else 'cam-a', '37')
        if duplicate:
            sensor('ov5693', 'cam-b', '117')
        body = script.read_text().replace('/sys/',t+'/sys/').replace('/proc/cmdline',t+'/proc/cmdline')
        body = body.replace('export PATH=/bin:/sbin', 'modprobe() { :; }\ninsmod() { :; }')
        shell = ['busybox','sh'] if shutil.which('busybox') else ['sh']
        logs = []
        for _ in range(repeat):
            p = subprocess.run(shell+['-c',body],capture_output=True,text=True,check=True,timeout=5,
                               env={'PATH':os.environ['PATH']})
            logs.append(p.stdout.strip())
        return [p.read_text().strip() for p in delays], logs


class CciIdle(unittest.TestCase):
    script = ROOT/'probe/camera/spx-camera-boot'

    def test_shared_controller_and_idempotence(self):
        delays, out = fixture(self.script,repeat=2)
        self.assertEqual(delays,['5','1000'])
        self.assertEqual(out,['SPX_CAMERA_SHARED_CCI_IDLE_5MS',''])

    def test_other_layouts_unchanged(self):
        for kw in [dict(split=True),dict(missing=True),dict(duplicate=True),dict(no_bus=True),
                   dict(other=True),dict(control='on'),dict(cmdline='sq2.rescue=1'),
                   dict(cmdline='sq2.camera=0'),dict(delay='-1'),dict(delay='2')]:
            with self.subTest(**kw):
                delays, out = fixture(self.script,**kw)
                self.assertEqual(delays,[kw.get('delay','1000')]*2)
                self.assertEqual(out,[''])
