import hashlib
import base64
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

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
                str(ROOT / 'probe/advanced-control/EsimPolicy.java'),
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
                '  list-profiles)\n'
                '    printf \'{"profiles":[{"iccid":"89104100000018032071","state":"disabled","provider":"Test"}]}\\n\'\n'
                '    ;;\n'
                '  enable-profile)\n'
                '    printf \'{"ok":true,"result":0}\\n\'\n'
                '    ;;\n'
                '  *)\n'
                '    exit 1\n'
                '    ;;\n'
                'esac\n'
            )
            mock_esim.chmod(0o755)

            env = os.environ.copy()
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

            # 4. Reject invalid ICCID
            (files_dir / 'request').write_text('esim-enable-profile\nnonce2\nnotanumber\n')
            run_once()
            reply = (files_dir / 'reply').read_text()
            self.assertIn('ERROR', reply)
            self.assertIn('invalid_iccid', reply)

            # 5. Accept valid ICCID
            (files_dir / 'request').write_text('esim-enable-profile\nnonce3\n89104100000018032071\n')
            run_once()
            self.assertIn('OK', (files_dir / 'reply').read_text())
            self.assertIn('"ok":true', (files_dir / 'esim_result').read_text())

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
        self.assertIn('android:name=".QrScanActivity"', manifest)
        self.assertIn('android.permission.CAMERA', manifest)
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
                 str(ROOT / 'probe/advanced-control/QrCodec.java'),
                 str(ROOT / 'probe/advanced-control/EsimPolicy.java'),
                 str(test_src)],
                check=True, capture_output=True, text=True,
            )
            res = subprocess.run(
                ['java', '-cp', str(d), 'org.surface.advancedcontrol.QrAndVaultTest'],
                check=True, capture_output=True, text=True,
            )
            self.assertIn('PASS QrAndVaultTest', res.stdout)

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
