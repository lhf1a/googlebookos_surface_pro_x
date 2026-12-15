import hashlib
import base64
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


class EsimTests(unittest.TestCase):
    def test_spx_esim_cli_host_selftest_asan_ubsan(self):
        with tempfile.TemporaryDirectory(prefix='spx-esim-test-') as tmp:
            binary = Path(tmp) / 'spx-esim-cli'
            subprocess.run([
                'g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-g',
                str(ROOT / 'probe/lte/spx-esim-cli.cpp'), '-o', str(binary),
            ], check=True)
            res = subprocess.run([str(binary), 'selftest'], check=True, capture_output=True, text=True)
            self.assertIn('PASS spx-esim-cli selftest', res.stdout)

    def test_esim_policy_java_validation_and_cc_hash(self):
        with tempfile.TemporaryDirectory(prefix='spx-esim-java-') as tmp:
            work = Path(tmp)
            expected_cc = base64.b64encode(
                hashlib.sha256(
                    hashlib.sha256(b'1234').digest() + bytes.fromhex('01020304AABBCCDD')
                ).digest()
            ).decode()
            harness = work / 'EsimPolicyTest.java'
            harness.write_text(f"""
package org.surface.advancedcontrol;

public class EsimPolicyTest {{
    private static void check(boolean cond, String msg) {{
        if (!cond) throw new AssertionError(msg);
    }}
    public static void main(String[] args) throws Exception {{
        EsimPolicy.ActivationCode ac = EsimPolicy.parseActivationCode("LPA:1$rsp.example.com$MATCH-001$1.2.3$1");
        check("rsp.example.com".equals(ac.smdpAddress), "smdp mismatch");
        check("MATCH-001".equals(ac.matchingId), "matchingId mismatch");
        check("1.2.3".equals(ac.oid), "oid mismatch");
        check(ac.confirmationCodeRequired, "cc flag mismatch");

        EsimPolicy.ActivationCode ac2 = EsimPolicy.parseActivationCode("lpa:1$smdp.carrier.net:8443$ABC");
        check("smdp.carrier.net:8443".equals(ac2.smdpAddress), "smdp port mismatch");
        check(!ac2.confirmationCodeRequired, "cc flag should be false");

        String[] badCodes = {{
            "", "HTTP://evil.com", "LPA:1$https://evil.com$abc",
            "LPA:1$evil.com/path$abc", "LPA:1$nodot$abc", "LPA:1$evil.com:99999$abc"
        }};
        for (String b : badCodes) {{
            boolean threw = false;
            try {{ EsimPolicy.parseActivationCode(b); }} catch (IllegalArgumentException e) {{ threw = true; }}
            check(threw, "expected rejection for: " + b);
        }}

        check(EsimPolicy.isValidIccid("89104100000018032071"), "valid iccid");
        check(!EsimPolicy.isValidIccid("8910"), "short iccid");
        check(!EsimPolicy.isValidIccid("8910410000001803207A"), "non-digit iccid");
        check(EsimPolicy.isValidSlotMode("physical") && EsimPolicy.isValidSlotMode("esim"), "slot modes");
        check(!EsimPolicy.isValidSlotMode("other"), "bad slot mode");
        check(EsimPolicy.isValidNickname("Work eSIM"), "valid nick");
        check(!EsimPolicy.isValidNickname("bad\\nline"), "control char nick");

        String hash = EsimPolicy.computeConfirmationCodeHashB64("1234", "01020304AABBCCDD");
        check("{expected_cc}".equals(hash), "cc hash mismatch: " + hash);
        check("8903 3023 4243".equals(EsimPolicy.formatEid("890330234243")), "eid format");
        System.out.println("PASS EsimPolicyTest");
    }}
}}
""", encoding='utf-8')
            subprocess.run([
                'javac', '--release', '8', '-encoding', 'UTF-8',
                '-d', str(work),
                str(ROOT / 'probe/euicc/EsimPolicy.java'),
                str(harness),
            ], check=True)
            res = subprocess.run(
                ['java', '-cp', str(work), 'org.surface.advancedcontrol.EsimPolicyTest'],
                check=True, capture_output=True, text=True,
            )
            self.assertIn('PASS EsimPolicyTest', res.stdout)

    def test_bridge_esim_state_switch_and_restore(self):
        with tempfile.TemporaryDirectory(prefix='spx-esim-bridge-') as tmp:
            root = Path(tmp)
            data_root = root / 'android'
            files_dir = data_root / 'data/user_de/0/org.surface.advancedcontrol/files'
            files_dir.mkdir(parents=True)
            (data_root / 'data/vendor/spx-advanced-control').mkdir(parents=True)
            (data_root / 'system/bin').mkdir(parents=True)
            run_dir = root / 'run'
            run_dir.mkdir()
            (run_dir / 'lte-unit-seeded').write_text('')
            cmdline = root / 'cmdline'
            cmdline.write_text('sq2.el2=1 nohibernate\n')

            # Minimal stub android helper recording pm tile enable/disable calls
            pm_log = root / 'pm-calls.log'
            android_stub = root / 'android-stub'
            android_stub.write_text(
                '#!/bin/sh\n'
                f'PM_LOG="{pm_log}"\n'
                'if [ "$1" = "pm" ]; then\n'
                '  printf "%s\\n" "$*" >> "$PM_LOG"\n'
                '  exit 0\n'
                'fi\n'
                'case "$1 $2 $3" in\n'
                '  "cmd activity get-current-user") echo 0 ;;\n'
                '  "getprop sys.boot_completed") echo 1 ;;\n'
                '  *) exit 0 ;;\n'
                'esac\n'
            )
            android_stub.chmod(0o755)

            slot_state_file = root / 'mock-active-slot'
            slot_state_file.write_text('1\n')
            mock_esim = root / 'mock-esim-cli'
            mock_esim.write_text(
                '#!/bin/sh\n'
                f'SLOT_FILE="{slot_state_file}"\n'
                'cur=$(cat "$SLOT_FILE")\n'
                'case "$1" in\n'
                '  status)\n'
                '    printf \'{"active_physical_slot":%s,"euicc_slot":2,"euicc_eid":"89033023424310000000001516132641","card_state":1,"card_apps":0,"modem_mode":0,"slots":[{"physical_slot":1,"card_state":"absent","slot_state":"active","logical_slot":1,"is_euicc":false,"atr":"","eid":"","iccid":""},{"physical_slot":2,"card_state":"present","slot_state":"inactive","logical_slot":1,"is_euicc":true,"atr":"3B9F","eid":"89033023424310000000001516132641","iccid":""}]}\\n\' "$cur"\n'
                '    ;;\n'
                '  switch-slot)\n'
                '    printf "%s\\n" "$2" > "$SLOT_FILE"\n'
                '    printf \'{"active_physical_slot":%s,"euicc_slot":2,"euicc_eid":"89033023424310000000001516132641","card_state":1,"card_apps":0,"modem_mode":0,"slots":[]}\\n\' "$2"\n'
                '    ;;\n'
                '  *)\n'
                '    exit 1\n'
                '    ;;\n'
                'esac\n'
            )
            mock_esim.chmod(0o755)

            (root / 'home').mkdir()
            env = os.environ.copy()
            env['SPX_AC_HOME_ROOT'] = str(root / 'home')
            env.update({
                'SPX_AC_ROOT': str(data_root),
                'SPX_AC_RUN': str(run_dir),
                'SPX_AC_LOCK_DIR': str(run_dir / 'lock'),
                'SPX_AC_TMP_REQ': str(run_dir / 'req.tmp'),
                'SPX_AC_TMP_TOUCH': str(run_dir / 'touch.tmp'),
                'SPX_AC_CMDLINE': str(cmdline),
                'SPX_AC_SYSFS': str(root / 'sys'),
                'SPX_AC_BOOT_WAIT': '0',
                'SPX_AC_ONCE': '1',
                'SPX_AC_ANDROID_WRAPPER': str(android_stub),
                'SPX_AC_ESIM_CLI': str(mock_esim),
            })

            def run_once():
                subprocess.run(['sh', str(ROOT / 'probe/test2/spx-advanced-control-boot')],
                               env=env, check=True, capture_output=True, text=True)

            # 1. Initial publish_state
            run_once()
            st = (files_dir / 'state').read_text()
            self.assertIn('esim_available=1', st)
            self.assertIn('esim_active_slot=1', st)
            self.assertIn('esim_euicc_slot=2', st)
            self.assertIn('esim_eid=89033023424310000000001516132641', st)
            self.assertIn('esim_saved_slot=physical', st)

            # 2. Switch to eSIM slot via bridge request
            (files_dir / 'request').write_text('esim-switch-slot\nnonce1\nesim\n')
            run_once()
            self.assertIn('OK', (files_dir / 'reply').read_text())
            self.assertEqual(slot_state_file.read_text().strip(), '2')
            self.assertEqual(
                (data_root / 'data/vendor/spx-advanced-control/sim_slot').read_text().strip(),
                'esim',
            )
            self.assertIn('esim_active_slot=2', (files_dir / 'state').read_text())

            # 3. Simulate reboot back to slot 1 -> restore_sim_slot_on_boot switches back to 2
            slot_state_file.write_text('1\n')
            run_once()
            self.assertEqual(slot_state_file.read_text().strip(), '2')

            # Profile operations may never bypass the Android subscription controller.
            for command in ['esim-enable-profile', 'esim-list-profiles', 'esim-download-init']:
                (files_dir / 'request').write_text(command + '\nnonce2\n89104100000018032071\n')
                run_once()
                self.assertIn('unknown_command', (files_dir / 'reply').read_text())

            # A stale saved eSIM preference must not displace an inserted pSIM.
            mock_esim.write_text(mock_esim.read_text().replace('"absent"', '"present"'))
            slot_state_file.write_text('1\n')
            (files_dir / 'request').write_text('esim-status\nnonce3\n')
            run_once()
            self.assertIn('OK', (files_dir / 'reply').read_text())
            self.assertEqual(slot_state_file.read_text().strip(), '1')
            self.assertIn('esim_phys_present=1', (files_dir / 'state').read_text())

            # Positive command result but unchanged modem: no preference update.
            pref = data_root / 'data/vendor/spx-advanced-control/sim_slot'
            pref.write_text('physical\n')
            mock_esim.write_text(mock_esim.read_text().replace('> "$SLOT_FILE"', '> /dev/null'))
            (files_dir / 'request').write_text('esim-switch-slot\nnonce4\nesim\n')
            run_once()
            self.assertIn('esim_switch_unconfirmed', (files_dir / 'reply').read_text())
            self.assertEqual(pref.read_text().strip(), 'physical')

            # 6. Verify Settings IA tile was enabled once for user 0 on LTE/eUICC
            pm_lines = [ln for ln in pm_log.read_text().splitlines() if ln.strip()]
            self.assertEqual(
                pm_lines,
                ['pm enable --user 0 org.surface.advancedcontrol/.EsimSettingsTile'],
            )
            self.assertEqual((run_dir / 'spx-esim-tile-state.0').read_text().strip(), '1')

            # 7. Simulate non-LTE / absent eUICC -> tile disabled once
            mock_esim.write_text('#!/bin/sh\nexit 1\n')
            mock_esim.chmod(0o755)
            run_once()
            pm_lines = [ln for ln in pm_log.read_text().splitlines() if ln.strip()]
            self.assertEqual(
                pm_lines[-1],
                'pm disable-user --user 0 org.surface.advancedcontrol/.EsimSettingsTile',
            )
            self.assertEqual((run_dir / 'spx-esim-tile-state.0').read_text().strip(), '0')

    def test_esim_settings_ia_tile_manifest_and_resources(self):
        manifest = (ROOT / 'probe/advanced-control/AndroidManifest.xml').read_text(encoding='utf-8')
        self.assertIn('android:name=".EsimSettingsTile"', manifest)
        self.assertIn('android:targetActivity=".EsimActivity"', manifest)
        self.assertIn('android:enabled="false"', manifest)
        self.assertIn('com.android.settings.action.IA_SETTINGS', manifest)
        self.assertIn('com.android.settings.category.ia.wireless', manifest)
        self.assertIn('@drawable/ic_sim_esim', manifest)
        self.assertNotIn('android.permission.CAMERA', manifest)
        self.assertIn('org.surface.euicc.OPEN_MANAGER', manifest)
        lpa = (ROOT / 'probe/euicc/AndroidManifest.xml').read_text()
        self.assertIn('org.surface.advancedcontrol.QrScanActivity', lpa)
        self.assertIn('android.permission.CAMERA', lpa)
        self.assertTrue((ROOT / 'probe/advanced-control/res/drawable/ic_sim_esim.xml').is_file())
        en = (ROOT / 'probe/advanced-control/res/values/strings.xml').read_text(encoding='utf-8')
        zh = (ROOT / 'probe/advanced-control/res/values-zh/strings.xml').read_text(encoding='utf-8')
        self.assertIn('esim_settings_title', en)
        self.assertIn('esim_settings_summary', en)
        self.assertIn('esim_settings_title', zh)
        self.assertIn('esim_settings_summary', zh)

    def test_qr_codec_and_transfer_vault_host(self):
        java_test = r'''
package org.surface.advancedcontrol;
import java.util.*;

public class QrAndVaultTest {
    static void check(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
    }
    static byte[] argbToLuma(int[] argb) {
        byte[] l = new byte[argb.length];
        for (int i = 0; i < argb.length; i++) {
            int p = argb[i];
            l[i] = (byte) ((77 * ((p >>> 16) & 0xff) + 150 * ((p >>> 8) & 0xff) + 29 * (p & 0xff)) >>> 8);
        }
        return l;
    }
    static byte[] rotate90(byte[] src, int w, int h) {
        byte[] dst = new byte[w * h];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
                dst[x * h + (h - 1 - y)] = src[y * w + x];
        return dst;
    }
    static byte[] warp(byte[] src, int sw, int sh, int dw, int dh,
                       double angleDeg, double perspX, double perspY, boolean grad) {
        byte[] dst = new byte[dw * dh];
        Arrays.fill(dst, (byte) 225);
        double rad = Math.toRadians(angleDeg), cos = Math.cos(rad), sin = Math.sin(rad);
        double cx = dw / 2.0, cy = dh / 2.0, scx = sw / 2.0, scy = sh / 2.0;
        for (int y = 0; y < dh; y++) {
            for (int x = 0; x < dw; x++) {
                double dx = x - cx, dy = y - cy;
                double denom = 1.0 + perspX * dx / dw + perspY * dy / dh;
                int sx = (int) Math.round((dx / denom) * cos + (dy / denom) * sin + scx);
                int sy = (int) Math.round(-(dx / denom) * sin + (dy / denom) * cos + scy);
                int v = (sx >= 0 && sx < sw && sy >= 0 && sy < sh) ? (src[sy * sw + sx] & 0xff) : 230;
                if (grad) v = Math.max(0, Math.min(255, (int) (v * (0.45 + 0.65 * ((double) x / dw)))));
                dst[y * dw + x] = (byte) v;
            }
        }
        return dst;
    }
    public static void main(String[] args) {
        // 1. EsimPolicy buildActivationCode + transfer vault round-trip & sanitization
        String built = EsimPolicy.buildActivationCode("smdp.example.com", "MATCH-123", "", true);
        check("LPA:1$smdp.example.com$MATCH-123$$1".equals(built), "built=" + built);
        EsimPolicy.ActivationCode ac = EsimPolicy.parseLpaCode(built);
        check(ac != null && "smdp.example.com".equals(ac.smdpAddress)
                && "MATCH-123".equals(ac.matchingId) && ac.confirmationCodeRequired, "parseLpaCode");
        check(EsimPolicy.parseLpaCode("https://example.com") == null, "reject non-LPA");

        Map<String, String> vault = new LinkedHashMap<>();
        vault.put("89104100000018032071", built);
        vault.put("bad-iccid", built);
        vault.put("89104100000018032072", "not-lpa");
        String ser = EsimPolicy.serializeTransferVault(vault);
        Map<String, String> parsed = EsimPolicy.parseTransferVault(ser + "\n#comment\nbad=line\n");
        check(parsed.size() == 1 && built.equals(parsed.get("89104100000018032071")), "vault sanitize");

        // 2. QrCodec encode/decode across V1..V13, L/M/Q/H, RS error correction, rotations, skew, dark mode
        String[] payloads = {
            "89033023424310000000001516132641",
            "LPA:1$rsp.truphone.com$QRF-SPEEDTEST-001",
            built,
            "LPA:1$prod.smdp-plus.rsp.goog$" + String.join("", Collections.nCopies(10, "0123456789ABCDEF")),
        };
        for (String p : payloads) {
            for (int ec = 0; ec < 4; ec++) {
                QrCodec.Matrix m = QrCodec.encode(p, ec);
                check(p.equals(QrCodec.decodeGrid(m.modules, m.size)), "grid V" + m.version + " EC" + ec);
                boolean[] noisy = m.modules.clone();
                noisy[(m.size / 2) * m.size + (m.size / 2)] = !noisy[(m.size / 2) * m.size + (m.size / 2)];
                noisy[(m.size - 3) * m.size + (m.size - 3)] = !noisy[(m.size - 3) * m.size + (m.size - 3)];
                check(p.equals(QrCodec.decodeGrid(noisy, m.size)), "RS fix V" + m.version + " EC" + ec);
                int px = (m.size + 8) * 6;
                check(p.equals(QrCodec.decodeArgb(QrCodec.renderArgb(m, 6, 4, 0xFF000000, 0xFFFFFFFF), px, px)),
                        "img V" + m.version + " EC" + ec);
            }
        }
        String lpa = "LPA:1$smdp.carrier.com$MATCH-9988776655$1";
        QrCodec.Matrix m = QrCodec.encode(lpa, QrCodec.EC_M);
        int px = (m.size + 8) * 8;
        byte[] luma = argbToLuma(QrCodec.renderArgb(m, 8, 4, 0xFF000000, 0xFFFFFFFF));
        byte[] r90 = rotate90(luma, px, px);
        byte[] r180 = rotate90(r90, px, px);
        byte[] r270 = rotate90(r180, px, px);
        check(lpa.equals(QrCodec.decodeLuma(r90, px, px)), "rot90");
        check(lpa.equals(QrCodec.decodeLuma(r180, px, px)), "rot180");
        check(lpa.equals(QrCodec.decodeLuma(r270, px, px)), "rot270");
        byte[] skewed = warp(luma, px, px, px + 160, px + 160, -7.0, 0.14, -0.10, true);
        check(lpa.equals(QrCodec.decodeLuma(skewed, px + 160, px + 160)), "skew+gradient");
        int[] dark = QrCodec.renderArgb(m, 8, 4, 0xFFFFFFFF, 0xFF121212);
        check(lpa.equals(QrCodec.decodeArgb(dark, px, px)), "dark-mode");
        System.out.println("PASS QrAndVaultTest");
    }
}
'''
        with tempfile.TemporaryDirectory(prefix='spx-qr-test-') as tmp:
            d = Path(tmp)
            test_src = d / 'QrAndVaultTest.java'
            test_src.write_text(java_test, encoding='utf-8')
            subprocess.run(
                ['javac', '--release', '8', '-encoding', 'UTF-8', '-d', str(d),
                 str(ROOT / 'probe/euicc/QrCodec.java'),
                 str(ROOT / 'probe/euicc/EsimPolicy.java'),
                 str(test_src)],
                check=True, capture_output=True, text=True,
            )
            res = subprocess.run(
                ['java', '-cp', str(d), 'org.surface.advancedcontrol.QrAndVaultTest'],
                check=True, capture_output=True, text=True,
            )
            self.assertIn('PASS QrAndVaultTest', res.stdout)


    def test_native_lpa_manifest_and_boundaries(self):
        ns = '{http://schemas.android.com/apk/res/android}'
        folder = ROOT / 'probe/euicc'
        manifest = ET.parse(folder / 'AndroidManifest.xml')
        service = manifest.find('application/service')
        self.assertEqual(service.get(ns + 'permission'), 'android.permission.BIND_EUICC_SERVICE')
        self.assertEqual(service.find('intent-filter/action').get(ns + 'name'),
                         'android.service.euicc.EuiccService')
        self.assertGreater(int(service.find('intent-filter').get(ns + 'priority')), 0)
        for activity in manifest.findall('application/activity'):
            if activity.get(ns + 'exported') == 'true':
                self.assertEqual(activity.get(ns + 'permission'), 'android.permission.BIND_EUICC_SERVICE')
        entry = manifest.find('application/activity-alias')
        self.assertEqual(entry.get(ns + 'permission'), 'org.surface.euicc.OPEN_MANAGER')
        self.assertEqual(manifest.find('permission').get(ns + 'protectionLevel'), 'signature')
        allow = ET.parse(folder / 'privapp-permissions-surface-euicc.xml').find('privapp-permissions')
        self.assertEqual(allow.get('package'), manifest.getroot().get('package'))
        privileged = {p.get('name') for p in allow.findall('permission')}
        self.assertEqual(privileged, {'android.permission.' + name for name in
                                      ('WRITE_EMBEDDED_SUBSCRIPTIONS', 'READ_PRIVILEGED_PHONE_STATE')})
        self.assertTrue(privileged.issubset({v.get(ns + 'name') for v in manifest.findall('uses-permission')}))
        for src in folder.glob('*.java'):
            code = src.read_text()
            for banned in ('BridgeClient', 'setHostnameVerifier', 'X509TrustManager', 'setSimSlotMapping('):
                self.assertNotIn(banned, code, src.name)
        self.assertNotIn('esim-download-', (ROOT / 'probe/test2/spx-advanced-control-boot').read_text())
        self.assertNotIn('openLogicalChannelRequest', (ROOT / 'probe/lte/spx-esim-cli.cpp').read_text())
        self.assertNotIn('switchSlotRequest', (ROOT / 'probe/lte/sq2-radio.cpp').read_text())

    def test_euicc_metadata_rejects_malformed_and_duplicate_tlvs(self):
        java = r"""
package org.surface.advancedcontrol;
import java.io.IOException;
public class BerTest {
    public static void main(String[] args) throws Exception {
        String id = Ber.parse(EsimPolicy.hexToBytes("BF250C5A0A981014000000813002F7"), 0xbf25).iccid();
        if (!id.equals("8901410000001803207")) throw new AssertionError("ICCID");
        for (String raw : new String[]{"BF250A5A", "BF25800000", "BF250C5A0A981014000000813002A7",
                "BF25045A005A00", "BF25005A00", "BF2500", "1F80"}) {
            try {
                Ber.parse(EsimPolicy.hexToBytes(raw), 0xbf25).iccid();
                throw new AssertionError(raw);
            } catch (IOException expected) {}
        }
        byte[] longForm = new byte[132];
        longForm[0]=(byte)0xbf; longForm[1]=0x22; longForm[2]=(byte)0x81; longForm[3]=(byte)128;
        if (Ber.parse(longForm, 0xbf22).value.length != 128) throw new AssertionError();
    }
}
"""
        with tempfile.TemporaryDirectory() as d:
            test = Path(d) / 'BerTest.java'
            test.write_text(java)
            subprocess.run(['javac', '--release', '8', '-d', d, str(ROOT / 'probe/euicc/Ber.java'),
                            str(ROOT / 'probe/euicc/EsimPolicy.java'), str(test)], check=True)
            subprocess.run(['java', '-cp', d, 'org.surface.advancedcontrol.BerTest'], check=True)

    def test_euicc_stage_publishes_only_after_both_mounts(self):
        # Replace only the absolute path prefix and the mount/guard commands.
        # Run in a disposable tree; fixtures cannot change host mounts.
        import re
        import shutil
        stage = (ROOT / 'probe/euicc/spx-euicc-stage').read_text()
        feature = 'android.hardware.telephony.euicc'
        for mode in ('physical', 'esim', 'wifi', 'no-chip', 'failed-mount', 'gnss', 'face',
                     'foreign-feature', 'other-permission', 'priv-app-child', 'rebind-fail',
                     'app-fail-after-rebind'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp)
                vendor = d / 'newroot/vendor'
                perm = vendor / 'etc/permissions'
                system = d / 'newroot/system'
                for path in (perm / 'noRil', vendor / 'etc/vintf/manifest', d / 'bin', d / 'etc/spx-euicc',
                             d / 'newroot/debug_ramdisk', d / 'proc', d / 'run', system / 'priv-app',
                             system / 'etc/permissions'):
                    path.mkdir(parents=True, exist_ok=True)
                mount_lines = ['overlay ' + str(vendor) + ' overlay rw\n']
                mounted = system / 'etc/permissions/features.xml'
                if mode in ('gnss', 'face', 'foreign-feature', 'rebind-fail', 'app-fail-after-rebind'):
                    earlier = d / 'newroot/debug_ramdisk' / ('spx-face-features.xml' if mode == 'face'
                                                              else 'spx-gnss-features.xml')
                    earlier.write_text('<permissions><!-- merged features --></permissions>\n')
                    if mode == 'foreign-feature':
                        shutil.copyfile(earlier, mounted)  # identical bytes, different inode
                    else:
                        os.link(earlier, mounted)
                    mount_lines.append('tmpfs ' + str(mounted) + ' tmpfs rw 0 0\n')
                if mode in ('other-permission', 'priv-app-child'):
                    conflict = 'priv-app/Existing' if mode == 'priv-app-child' else 'etc/permissions/other.xml'
                    mount_lines.append('tmpfs ' + str(system / conflict) + ' tmpfs rw 0 0\n')
                (d / 'proc/mounts').write_text(''.join(mount_lines))
                (vendor / 'etc/vintf/manifest/sq2-radio.xml').touch()
                (d / 'run/lte-unit-seeded').touch()
                (d / 'etc/spx-euicc/SurfaceEuicc.apk').write_bytes(b'apk fixture')
                xml = 'privapp-permissions-surface-euicc.xml'
                shutil.copyfile(ROOT / 'probe/euicc' / xml, d / 'etc/spx-euicc' / xml)
                f = perm / 'sq2-radio-features.xml'
                x = perm / 'noRil/apq_excluded_telephony_features.xml'
                f.write_text('<permissions>\n</permissions>\n')
                x.write_text('<permissions>\n<unavailable-feature name="' + feature + '"/>\n'
                             '<unavailable-feature name="' + feature + '.mep"/>\n</permissions>\n')
                slot = 2 if mode == 'esim' else 1
                chip = 0 if mode == 'no-chip' else 2
                for name, text in {
                    'lte-unit-guard': 'exit 1' if mode == 'wifi' else 'exit 0',
                    'spx-advanced-control-boot': 'exit 99',
                    'spx-esim-cli': 'test "$*" = status || exit 2\necho \'{"active_physical_slot":%s,'
                                    '"euicc_slot":%s,"slots":[]}\'' % (slot, chip)
                }.items():
                    dest = d / 'bin' / name
                    dest.write_text('#!/bin/sh\n' + text + '\n')
                    dest.chmod(0o755)
                script = re.sub(r'(?<![\w$])/(?:newroot|etc/spx-euicc|proc/mounts|run/lte-unit-seeded|bin/spx-[a-z-]+)\b',
                                lambda m: tmp + m[0], stage)
                fake = r'''
mount() {
    printf '%s\n' "$*" >> "$LOG"
    case "$*" in
        *priv-app*) [ "$MODE" != failed-mount ] && [ "$MODE" != app-fail-after-rebind ] || return 1;;
        --bind*) [ "$MODE" != rebind-fail ] || return 1;;
    esac
    return 0
}
umount() { echo "unmount $*" >> "$LOG"; }
'''
                log = d / 'mounts.log'
                result = subprocess.run(['sh', '-c', fake + script], timeout=10,
                                        env={'PATH': str(d / 'bin') + ':/usr/bin:/bin',
                                             'MODE': mode, 'LOG': str(log)})
                failed = mode in ('failed-mount', 'foreign-feature', 'other-permission',
                                  'priv-app-child', 'rebind-fail', 'app-fail-after-rebind')
                self.assertEqual(result.returncode, int(failed), mode)
                enabled = mode in ('physical', 'esim', 'gnss', 'face')
                have = [v.get('name') for v in ET.parse(f).findall('feature')]
                veto = [v.get('name') for v in ET.parse(x).findall('unavailable-feature')]
                self.assertEqual(have.count(feature), int(enabled))
                self.assertEqual(feature in veto, not enabled)
                self.assertIn(feature + '.mep', veto)
                if not enabled and mode not in ('failed-mount', 'rebind-fail', 'app-fail-after-rebind'):
                    self.assertFalse(log.exists())
                    continue
                lines = log.read_text().splitlines()
                self.assertIn('etc/permissions', lines[0])
                if mode in ('gnss', 'face', 'rebind-fail', 'app-fail-after-rebind'):
                    self.assertEqual(lines[1], f'--bind {earlier} {mounted}')
                    if mode == 'rebind-fail':
                        self.assertEqual(lines[2:], ['unmount ' + str(mounted.parent)])
                        continue
                    self.assertIn('priv-app', lines[2])
                    if mode == 'app-fail-after-rebind':
                        self.assertEqual(lines[3:], ['unmount ' + str(mounted), 'unmount ' + str(mounted.parent)])
                else:
                    self.assertIn('priv-app', lines[1])
                    if not enabled:
                        self.assertTrue(lines[-1].startswith('unmount '))

    def test_sq2_radio_projects_active_slot_to_single_android_slot(self):
        src = (ROOT / 'probe/lte/sq2-radio.cpp').read_text(encoding='utf-8')
        # Android 17 mica sets config_num_physical_slots=1; reporting
        # physicalSlotId >= 1 or >1 SimSlotStatus crashes com.android.phone
        # with ArrayIndexOutOfBoundsException in UiccController.
        self.assertIn('config_num_physical_slots', src)
        self.assertIn('s.slotMap.physicalSlotId=0;s.slotMap.portId=0;', src)
        self.assertNotIn('s.slotMap.physicalSlotId=int32_t(i);', src)
        self.assertIn('return {std::move(s)};', src)


if __name__ == '__main__':
    unittest.main()
