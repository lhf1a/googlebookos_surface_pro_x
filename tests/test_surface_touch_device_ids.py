"""Execute the actual discovery helper without opening any hardware device."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

R = Path(__file__).resolve().parents[1]
if str(R / 'scripts') not in sys.path:
    sys.path.insert(0, str(R / 'scripts'))
import full_image as fi_mod


class DeviceIds(unittest.TestCase):
    def test_protocol_gate_and_actual_transport(self):
        for devices, expected in [
            ([('045E', '0C21', True)], '045E:0C21'),
            ([('045E', '0996', True)], '045E:0996'),
            ([('1234', 'ABCD', False), ('1234', '1234', True)], '1234:1234'),
            ([('045E', '0996', False)], None),
            ([('045E', '0996', True), ('1234', '1234', True)], None),
        ]:
            with self.subTest(devices=devices), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                for path in ('run', 'logs', 'dev', 'sys/class/hidraw'):
                    (root/path).mkdir(parents=True, exist_ok=True)
                for i, (vendor, product, supports_ipts) in enumerate(devices, 19):
                    node = 'hidraw'+str(i)
                    dev = root/f'sys/devices/spi7.{i}/hid'
                    dev.mkdir(parents=True)
                    (dev.parent/'ready').write_text('ready\n')
                    (dev/'uevent').write_text(f'HID_ID=001C:0000{vendor}:0000{product}\n')
                    (dev/'report_descriptor').write_bytes(b'fixture')
                    (root/'sys/class/hidraw'/node).mkdir()
                    (root/'sys/class/hidraw'/node/'device').symlink_to(dev)
                    (root/'dev'/node).write_text('IPTS' if supports_ipts else 'other')
                script = (R/'probe/test2/touch-services').read_text()
                for old, new in [('/dev/uinput','/dev/null'), ('/sys/', str(root/'sys')+'/'),
                                 ('/run/', str(root/'run')+'/'), ('/logs/', str(root/'logs')+'/'),
                                 ('node=/dev/', 'node='+str(root/'dev')+'/'),
                                 ('iptsd-check-device','probe_device')]:
                    script = script.replace(old, new)
                # Stop before starting the worker; test the entire selection.
                script = script[:script.index('iptsd "$selected"')]+'exit 0\n'
                stubs = '''sleep() { :; }
timeout() { shift; "$@"; }
probe_device() { [ "$1 $2" = "-t touchscreen" ] && [ "$(cat "$3")" = IPTS ]; }
'''
                p = subprocess.run(['sh'], input=stubs+script, text=True, capture_output=True)
                self.assertEqual(p.returncode, 0 if expected else 2, p.stderr)
                if expected:
                    self.assertEqual((root/'run/iptsd-hid-id').read_text().strip(), expected)
                    ready = Path((root/'run/iptsd-ready').read_text().strip())
                    self.assertTrue(ready.is_file())
                    self.assertRegex(str(ready), r'/spi7\.(19|20)/ready$')
                else:
                    self.assertFalse((root/'run/iptsd-hid-id').exists())

    def test_refreshes_only_selected_virtual_nodes(self):
        source = (R/'probe/test2/refresh-iptsd-input-nodes').read_text()
        choices = re.search(r'case "\$name" in (.*?)\) ;;', source)[1]
        shell = 'hid_id="$1"; name="$2"; case "$name" in '+choices+') exit 0;; *) exit 1;; esac'
        for name, code in [('IPTSD Virtual Touchscreen 1234:ABCD', 0),
                           ('IPTSD Virtual Stylus 1234:ABCD', 0),
                           ('IPTSD Virtual Touchscreen 045E:0996', 1), ('spi Stylus', 1)]:
            self.assertEqual(subprocess.run(['sh','-c',shell,'test','1234:ABCD',name]).returncode, code)

    def test_post_launch_evdev_polling_avoids_fixed_sleep_and_promotes_rt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for path in ('bin', 'run', 'logs', 'dev', 'sys/class/hidraw', 'sys/class/input'):
                (root / path).mkdir(parents=True, exist_ok=True)
            hid_dev = root / 'sys/devices/spi7.19/hid'
            hid_dev.mkdir(parents=True)
            (hid_dev.parent / 'ready').write_text('ready\n')
            (hid_dev / 'uevent').write_text('HID_ID=001C:0000045E:00000C21\n')
            (hid_dev / 'report_descriptor').write_bytes(b'fixture')
            (root / 'sys/class/hidraw/hidraw19').mkdir()
            (root / 'sys/class/hidraw/hidraw19/device').symlink_to(hid_dev)
            (root / 'dev/hidraw19').write_text('IPTS')

            sched_log = root / 'sched.log'
            renice_log = root / 'renice.log'
            (root / 'bin/mock_iptsd').write_text('#!/bin/sh\nsleep 2\n')
            (root / 'bin/mock_iptsd').chmod(0o755)
            (root / 'bin/spx-event-wait').write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"{sched_log}\"\n")
            (root / 'bin/spx-event-wait').chmod(0o755)
            (root / 'bin/renice').write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"{renice_log}\"\n")
            (root / 'bin/renice').chmod(0o755)
            (root / 'bin/refresh-iptsd-input-nodes').write_text('#!/bin/sh\ntouch "' + str(root / 'refreshed') + '"\n')
            (root / 'bin/refresh-iptsd-input-nodes').chmod(0o755)

            script = (R / 'probe/test2/touch-services').read_text()
            for old, new in [
                ('/dev/uinput', '/dev/null'),
                ('/sys/', str(root / 'sys') + '/'),
                ('/run/', str(root / 'run') + '/'),
                ('/logs/', str(root / 'logs') + '/'),
                ('node=/dev/', 'node=' + str(root / 'dev') + '/'),
                ('iptsd-check-device', 'probe_device'),
                ('iptsd "$selected"', str(root / 'bin/mock_iptsd') + ' "$selected"'),
                ('spx-event-wait', str(root / 'bin/spx-event-wait')),
                ('if command -v spx-event-wait >/dev/null 2>&1; then',
                 'if true; then'),
                ('refresh-iptsd-input-nodes', str(root / 'bin/refresh-iptsd-input-nodes')),
                ('if [ -x /proc/1/root/system/bin/getprop ] && command -v',
                 f'if true; then {root / "bin/refresh-iptsd-input-nodes"} >> {root / "logs/touch-service.txt"} 2>&1 || exit $?; fi; if false &&'),
                ('if command -v renice >/dev/null 2>&1; then',
                 'if true; then\n    renice() { "' + str(root / 'bin/renice') + '" "$@"; }'),
                ('chrt -f -p 1 "$iptsd_pid"', ':'),
            ]:
                script = script.replace(old, new)

            def populate_evdev():
                time.sleep(0.12)
                for idx, label in ((19, 'IPTSD Virtual Touchscreen 045E:0C21'),
                                   (20, 'IPTSD Virtual Stylus 045E:0C21')):
                    d = root / f'sys/class/input/event{idx}/device'
                    d.mkdir(parents=True, exist_ok=True)
                    (d / 'name').write_text(label + '\n')

            t = threading.Thread(target=populate_evdev)
            t.start()
            t0 = time.monotonic()
            stubs = (
                'timeout() { shift; "$@"; }\n'
                'probe_device() { [ "$1 $2" = "-t touchscreen" ] && [ "$(cat "$3")" = IPTS ]; }\n'
            )
            p = subprocess.run(['sh'], input=stubs + script, text=True, capture_output=True)
            elapsed = time.monotonic() - t0
            t.join()
            try:
                pid = int((root / 'run/iptsd.pid').read_text().strip())
                os.kill(pid, 15)
            except Exception:
                pass
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertLess(elapsed, 1.5)
            self.assertTrue((root / 'refreshed').exists())
            self.assertIn(f'--sched-pid {pid} --fifo 1 --uclamp-min 384', sched_log.read_text())
            self.assertIn(f'-n -10 {pid}', renice_log.read_text())

    def test_post_launch_evdev_polling_fails_fast_if_iptsd_exits(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for path in ('bin', 'run', 'logs', 'dev', 'sys/class/hidraw', 'sys/class/input'):
                (root / path).mkdir(parents=True, exist_ok=True)
            hid_dev = root / 'sys/devices/spi7.19/hid'
            hid_dev.mkdir(parents=True)
            (hid_dev.parent / 'ready').write_text('ready\n')
            (hid_dev / 'uevent').write_text('HID_ID=001C:0000045E:00000996\n')
            (hid_dev / 'report_descriptor').write_bytes(b'fixture')
            (root / 'sys/class/hidraw/hidraw19').mkdir()
            (root / 'sys/class/hidraw/hidraw19/device').symlink_to(hid_dev)
            (root / 'dev/hidraw19').write_text('IPTS')
            (root / 'bin/mock_iptsd').write_text('#!/bin/sh\nexit 1\n')
            (root / 'bin/mock_iptsd').chmod(0o755)
            script = (R / 'probe/test2/touch-services').read_text()
            for old, new in [
                ('/dev/uinput', '/dev/null'),
                ('/sys/', str(root / 'sys') + '/'),
                ('/run/', str(root / 'run') + '/'),
                ('/logs/', str(root / 'logs') + '/'),
                ('node=/dev/', 'node=' + str(root / 'dev') + '/'),
                ('iptsd-check-device', 'probe_device'),
                ('iptsd "$selected"', str(root / 'bin/mock_iptsd') + ' "$selected"'),
            ]:
                script = script.replace(old, new)
            t0 = time.monotonic()
            stubs = (
                'timeout() { shift; "$@"; }\n'
                'probe_device() { [ "$1 $2" = "-t touchscreen" ] && [ "$(cat "$3")" = IPTS ]; }\n'
            )
            p = subprocess.run(['sh'], input=stubs + script, text=True, capture_output=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertLess(time.monotonic() - t0, 1.0)

    def test_touch_idc_configs_and_full_image_wiring(self):
        for fname, is_touch in (
            ('IPTSD_Virtual_Touchscreen_045E_0C21.idc', True),
            ('IPTSD_Virtual_Touchscreen_045E_0996.idc', True),
            ('IPTSD_Virtual_Stylus_045E_0C21.idc', False),
            ('IPTSD_Virtual_Stylus_045E_0996.idc', False),
        ):
            text = (R / 'configs/idc' / fname).read_text()
            self.assertIn('device.internal = 1', text)
            self.assertIn('touch.deviceType = touchScreen', text)
            self.assertIn('touch.orientationAware = 1', text)
            if is_touch:
                self.assertIn('touch.size.calibration = geometric', text)
            else:
                self.assertIn('touch.pressure.calibration = amplitude', text)
        self.assertFalse((R / 'configs/idc/Vendor_045e_Product_0c21.idc').exists())
        self.assertIn('restorecon_recursive /vendor/usr/idc', (R / 'configs/sq2-qti-system-composer.rc').read_text())

        records, bodies = {}, {}
        fi_mod.install_touch_idc(records, bodies)
        fi_mod.install_touch_runtime_helpers(records, bodies)
        for name in fi_mod.TOUCH_IDC_FILES:
            self.assertIn(f'etc/googlebook-security/usr/idc/{name}', bodies)
        for name in fi_mod.TOUCH_RUNTIME_HELPERS:
            self.assertIn(f'bin/{name}', bodies)
        self.assertIn('install_touch_idc(records, bodies)', (R / 'scripts/full_image.py').read_text())
        self.assertIn('install_touch_runtime_helpers(records, bodies)', (R / 'scripts/full_image.py').read_text())

    @unittest.skipUnless(shutil.which('g++'), 'requires native C++ compiler')
    def test_iptsd_touch_patch_synthetic_compile_and_smoothing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'src/core/generic').mkdir(parents=True)
            (root / 'src/core/linux').mkdir(parents=True)
            (root / 'src/apps/daemon').mkdir(parents=True)
            (root / 'src/core/generic/config.hpp').write_text('struct C { f64 touchscreen_overshoot = 0.5; };\n')
            (root / 'src/core/linux/config-loader.hpp').write_text(
                'void load() {\nthis->get(ini, "Touchscreen", "Overshoot", m_config.touchscreen_overshoot);\n}\n'
            )
            synthetic_touch = """#pragma once
#include <algorithm>
#include <memory>
#include <optional>
#include <vector>
using usize = std::size_t;
using f64 = double;
namespace iptsd::contacts {
template <class T> struct Pt { T m_x=0,m_y=0; T &x(){return m_x;} T &y(){return m_y;} const T &x()const{return m_x;} const T &y()const{return m_y;} };
template <class T> struct Contact {
    std::optional<usize> index;
    Pt<T> mean;
    std::optional<bool> valid, stable;
};
}
namespace iptsd::apps::daemon {
struct TouchInfo { int vendor=0x045e, product=0x0c21; std::optional<int> meta=1; bool is_touchscreen() const { return true; } };
struct TouchConfig { f64 width=27.3, height=18.2; };
class TouchDevice {
public:
\tTouchInfo m_info {};
\tTouchConfig m_config {};
\tf64 m_overshoot = 0.5;
\tstd::vector<usize> m_lift {};
\tusize m_single_index = 0;
\tstd::vector<std::pair<f64,f64>> emitted {};
\tbool single_active = false;
\tbool m_enabled = true;
\t// Whether the device is enabled.
\ttemplate <class Cfg> TouchDevice(const TouchInfo &info, const Cfg &config) {
\t\tif (info.is_touchscreen())
\t\t\tm_enabled = true;
\t}
\tvoid process(const std::vector<contacts::Contact<f64>> &contacts)
\t{
\t\t(void)contacts;
\t}
\tvoid emit_multitouch(const contacts::Contact<f64> &c) {
\t\tauto mean = c.mean;
\t\tmean.y() = std::clamp(mean.y(), 0.0, 1.0);
\t\temitted.push_back({mean.x(), mean.y()});
\t}
\tvoid emit_singletouch(const contacts::Contact<f64> &c) {
\t\tauto mean = c.mean;
\t\tmean.y() = std::clamp(mean.y(), 0.0, 1.0);
\t\tsingle_active = true;
\t}
\tvoid lift_multitouch(const usize index) const { (void)index; }
\tvoid lift_singletouch() { single_active = false; }
\tvoid lift_all() const
\t{
\t}
};
}
"""
            # Wrap global `namespace contacts = iptsd::contacts;` before applying patches
            synthetic_touch = synthetic_touch.replace('namespace iptsd::apps::daemon {', 'namespace contacts = iptsd::contacts;\nnamespace iptsd::apps::daemon {')
            (root / 'src/apps/daemon/touch.hpp').write_text(synthetic_touch)
            subprocess.run(['python3', str(R / 'scripts/patch-iptsd-sq2-touch.py'), str(root)], check=True)
            subprocess.run(['python3', str(R / 'scripts/patch-iptsd-sq2-calibration.py'), str(root)], check=True)

            patched_hpp = (root / 'src/apps/daemon/touch.hpp').read_text().replace(
                '#include "sq2-touch-calibration.hpp"',
                f'#include "{R / "probe/test2/sq2-touch-calibration.hpp"}"',
            )
            (root / 'src/apps/daemon/touch.hpp').write_text(patched_hpp)
            harness = f"""#include "{root / 'src/apps/daemon/touch.hpp'}"
#include <cassert>
#include <cmath>
struct Cfg {{
    std::string touchscreen_calibration_x="", touchscreen_calibration_y="", touchscreen_calibration_x_top="";
    double touchscreen_calibration_top_start=0.1, touchscreen_calibration_top_end=0.3;
}};
int main() {{
    iptsd::apps::daemon::TouchInfo info; Cfg cfg;
    iptsd::apps::daemon::TouchDevice td(info, cfg);
    iptsd::contacts::Contact<f64> c;
    c.index = 0; c.valid = true;
    // 1. Brand-new unstable contact must not emit
    c.stable = false; c.mean = {{0.5, 0.5}};
    td.process({{c}});
    assert(td.emitted.empty() && !td.single_active);
    // 2. First stable sample emits raw position and keeps BTN_TOUCH active
    c.stable = true; c.mean = {{0.5, 0.5}};
    td.process({{c}});
    assert(td.emitted.size() == 1 && td.single_active);
    // 3. Subsequent unstable drag on existing contact smoothly moves instead of freezing!
    c.stable = false; c.mean = {{0.52, 0.50}};
    td.process({{c}});
    assert(td.emitted.size() == 2);
    assert(td.emitted.back().first > 0.50 && td.emitted.back().first < 0.52);
    assert(td.single_active);
    // 4. Explicit lift releases cleanly
    c.valid = false;
    td.process({{c}});
    assert(!td.single_active);
    return 0;
}}
"""
            (root / 'test.cpp').write_text(harness)
            subprocess.run(['g++', '-std=c++17', '-O2', '-Wall', '-Wextra', str(root / 'test.cpp'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)