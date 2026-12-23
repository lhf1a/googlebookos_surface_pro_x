"""Host unit tests for probe/test2/spx-power-tune-boot and full_image wiring."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import full_image as fi_mod
import runtime_boot_policy as rbp_mod


def _make_fake_sys(base: Path):
    nvme_p = base / "class/nvme/nvme0/power"
    nvme_p.mkdir(parents=True)
    (nvme_p / "pm_qos_latency_tolerance_us").write_text("0\n")

    gpu_p = base / "class/devfreq/2c00000.gpu"
    gpu_p.mkdir(parents=True)
    (gpu_p / "polling_interval").write_text("50\n")

    hid_dev = base / "devices/platform/884000.spi/spi_master/spi2/spi2.0/001C:045E:0C21.0002"
    hid_dev.mkdir(parents=True)
    hid_link = base / "class/hidraw/hidraw1"
    hid_link.mkdir(parents=True)
    (hid_link / "device").symlink_to(hid_dev)

    drv = base / "bus/platform/drivers/dwc3-qcom-legacy"
    w_host = drv / "a4f8800.usb"
    (w_host / "power").mkdir(parents=True)
    (w_host / "power/control").write_text("on\n")
    (w_host / "power/wakeup").write_text("enabled\n")
    c_host = w_host / "a400000.usb"
    (c_host / "power").mkdir(parents=True)
    (c_host / "power/control").write_text("on\n")
    (c_host / "of_node").mkdir(parents=True)
    (c_host / "of_node/dr_mode").write_bytes(b"host\x00")
    xhci0 = c_host / "xhci-hcd.0.auto"
    (xhci0 / "power").mkdir(parents=True)
    (xhci0 / "power/control").write_text("on\n")

    w_otg = drv / "a6f8800.usb"
    (w_otg / "power").mkdir(parents=True)
    (w_otg / "power/control").write_text("on\n")
    (w_otg / "power/wakeup").write_text("enabled\n")
    c_otg = w_otg / "a600000.usb"
    (c_otg / "power").mkdir(parents=True)
    (c_otg / "power/control").write_text("on\n")
    (c_otg / "of_node").mkdir(parents=True)
    (c_otg / "of_node/dr_mode").write_bytes(b"otg\x00")
    xhci1 = c_otg / "xhci-hcd.1.auto"
    (xhci1 / "power").mkdir(parents=True)
    (xhci1 / "power/control").write_text("on\n")

    w_nowake = drv / "a8f8800.usb"
    (w_nowake / "power").mkdir(parents=True)
    (w_nowake / "power/control").write_text("on\n")
    (w_nowake / "power/wakeup").write_text("disabled\n")
    c_nw = w_nowake / "a800000.usb"
    (c_nw / "power").mkdir(parents=True)
    (c_nw / "power/control").write_text("on\n")
    (c_nw / "of_node").mkdir(parents=True)
    (c_nw / "of_node/dr_mode").write_bytes(b"host\x00")


class SpxPowerTuneTests(unittest.TestCase):
    def _run_helper(self, tmp: Path, cmdline: str, extra_env=None):
        sys_root = tmp / "sys"
        if not sys_root.exists():
            _make_fake_sys(sys_root)
        proc_root = tmp / "proc"
        if not proc_root.exists():
            (proc_root / "sys/kernel").mkdir(parents=True)
            (proc_root / "sys/kernel/sched_util_clamp_min_rt_default").write_text("0\n")
            (proc_root / "259").mkdir(parents=True)
            (proc_root / "259/comm").write_text("spi2\n")
            (proc_root / "9838").mkdir(parents=True)
            (proc_root / "9838/comm").write_text("iptsd\n")
        run_root = tmp / "run"
        if not run_root.exists():
            run_root.mkdir(parents=True)
            (run_root / "iptsd-hidraw").write_text("/dev/hidraw1\n")
            (run_root / "iptsd.pid").write_text("9838\n")
        cmd_file = tmp / "cmdline"
        cmd_file.write_text(cmdline + "\n")
        env = dict(os.environ)
        env.update({
            "SQ2_SYS_ROOT": str(sys_root),
            "SQ2_PROC_ROOT": str(proc_root),
            "SQ2_RUN_ROOT": str(run_root),
            "SQ2_DATA_ROOT": str(tmp / "data"),
            "SQ2_CMDLINE": str(cmd_file),
            "SQ2_POWER_TUNE_LOCK": str(tmp / "lock"),
            "SQ2_POWER_TUNE_SKIP_BOOT_WAIT": "1",
            "SQ2_POWER_TUNE_SKIP_DEXOPT": "1",
            "SQ2_TEST_PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        })
        if extra_env:
            env.update(extra_env)
        res = subprocess.run(
            ["sh", str(ROOT / "probe/test2/spx-power-tune-boot")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return sys_root, res.stdout

    def test_enables_nvme_apst_and_host_only_usb_rpm(self):
        with tempfile.TemporaryDirectory() as td:
            sys_root, out = self._run_helper(
                Path(td),
                "sq2.native=ssd nvme_core.default_ps_max_latency_us=0",
            )
            self.assertIn("NVME_APST_ENABLED:nvme0:25000us", out)
            self.assertIn("USB_HOST_RPM_AUTO:a4f8800.usb", out)
            self.assertIn("RT_UCLAMP_MIN_SET:384", out)
            self.assertIn("GPU_POLL_MS_SET:2c00000.gpu:10", out)
            self.assertEqual(
                (Path(td) / "proc/sys/kernel/sched_util_clamp_min_rt_default").read_text().strip(),
                "384",
            )
            self.assertEqual(
                (sys_root / "class/devfreq/2c00000.gpu/polling_interval").read_text().strip(),
                "10",
            )
            self.assertEqual(
                (sys_root / "class/nvme/nvme0/power/pm_qos_latency_tolerance_us").read_text().strip(),
                "25000",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a4f8800.usb/power/control").read_text().strip(),
                "auto",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a4f8800.usb/a400000.usb/power/control").read_text().strip(),
                "auto",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a4f8800.usb/a400000.usb/xhci-hcd.0.auto/power/control").read_text().strip(),
                "auto",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a6f8800.usb/power/control").read_text().strip(),
                "on",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a6f8800.usb/a600000.usb/xhci-hcd.1.auto/power/control").read_text().strip(),
                "on",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a8f8800.usb/power/control").read_text().strip(),
                "on",
            )

    def test_respects_rescue_and_opt_out_flags(self):
        with tempfile.TemporaryDirectory() as td:
            sys_root, out = self._run_helper(Path(td), "sq2.rescue=1")
            self.assertEqual(out, "")
            self.assertEqual(
                (sys_root / "class/nvme/nvme0/power/pm_qos_latency_tolerance_us").read_text().strip(),
                "0",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a4f8800.usb/power/control").read_text().strip(),
                "on",
            )

        with tempfile.TemporaryDirectory() as td:
            sys_root, out = self._run_helper(
                Path(td),
                "sq2.nvme_apst=0 sq2.usb_rpm=0 sq2.rt_uclamp=0 sq2.gpu_poll=0 sq2.touch_prio=0 sq2.desktop_dexopt=0",
            )
            self.assertIn("NVME_APST_DISABLED_BY_CMDLINE", out)
            self.assertIn("USB_RPM_DISABLED_BY_CMDLINE", out)
            self.assertIn("RT_UCLAMP_DISABLED_BY_CMDLINE", out)
            self.assertIn("GPU_POLL_DISABLED_BY_CMDLINE", out)
            self.assertIn("TOUCH_PRIO_DISABLED_BY_CMDLINE", out)
            self.assertIn("DESKTOP_DEXOPT_DISABLED_BY_CMDLINE", out)
            self.assertEqual(
                (Path(td) / "proc/sys/kernel/sched_util_clamp_min_rt_default").read_text().strip(),
                "0",
            )
            self.assertEqual(
                (sys_root / "class/devfreq/2c00000.gpu/polling_interval").read_text().strip(),
                "50",
            )
            self.assertEqual(
                (sys_root / "class/nvme/nvme0/power/pm_qos_latency_tolerance_us").read_text().strip(),
                "0",
            )
            self.assertEqual(
                (sys_root / "bus/platform/drivers/dwc3-qcom-legacy/a4f8800.usb/power/control").read_text().strip(),
                "on",
            )

    def test_touch_prio_and_desktop_dexopt_with_mock_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mock_bin = root / "mockbin"
            mock_bin.mkdir()
            renice_log = root / "renice.log"
            (mock_bin / "renice").write_text(
                f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"{renice_log}\"\nexit 0\n"
            )
            (mock_bin / "renice").chmod(0o755)
            dex_log = root / "dex.log"
            (mock_bin / "nsenter").write_text(
                f"""#!/bin/sh
while [ $# -gt 0 ]; do
    case "$1" in
        --) shift; break;;
        *) shift;;
    esac
done
case "$1" in
    /system/bin/getprop)
        echo "CL3B.260622.301.R2.test"
        exit 0
        ;;
    /system/bin/dumpsys)
        case "$3" in
            com.android.systemui|com.google.android.apps.nexuslauncher)
                echo "      arm64: [status=verify] [reason=boot-after-ota]"
                ;;
            com.google.android.documentsui)
                echo "Unable to find package: $3"
                ;;
            *)
                echo "      arm64: [status=speed-profile] [reason=cmdline]"
                ;;
        esac
        exit 0
        ;;
    /system/bin/cmd)
        echo "$@" >> "{dex_log}"
        exit 0
        ;;
esac
exit 1
"""
            )
            (mock_bin / "nsenter").chmod(0o755)
            for tool in ("grep", "mkdir", "mv", "readlink", "rmdir", "timeout", "tr"):
                for cand in (Path("/bin") / tool, Path("/usr/bin") / tool):
                    if cand.exists():
                        (mock_bin / tool).symlink_to(cand)
                        break

            _, out = self._run_helper(
                root,
                "sq2.native=ssd",
                extra_env={
                    "SQ2_TEST_PATH": f"{mock_bin}:/bin:/usr/bin",
                    "SQ2_POWER_TUNE_SKIP_DEXOPT": "0",
                },
            )
            self.assertIn("SPI_PRIO_SET:spi2:259:-10", out)
            self.assertIn("IPTSD_PRIO_SET:9838:-10", out)
            self.assertIn("DESKTOP_DEXOPT_OK:com.android.systemui", out)
            self.assertIn("DESKTOP_DEXOPT_OK:com.google.android.apps.nexuslauncher", out)
            self.assertIn("DESKTOP_DEXOPT_SKIP:com.android.settings", out)
            self.assertIn("DESKTOP_DEXOPT_ABSENT:com.google.android.documentsui", out)
            self.assertEqual(renice_log.read_text().splitlines(), ["-n -10 259", "-n -10 9838"])
            self.assertEqual(
                dex_log.read_text().splitlines(),
                [
                    "/system/bin/cmd package compile -m speed-profile com.android.systemui",
                    "/system/bin/cmd package compile -m speed-profile com.google.android.apps.nexuslauncher",
                ],
            )
            stamp = root / "data/vendor/spx-power-tune/dexopt-v2-done-CL3B.260622.301.R2.test"
            self.assertTrue(stamp.is_file())
            # Second run must skip dexopt because stamp exists
            _, out2 = self._run_helper(
                root,
                "sq2.native=ssd",
                extra_env={
                    "SQ2_TEST_PATH": f"{mock_bin}:/bin:/usr/bin",
                    "SQ2_POWER_TUNE_SKIP_DEXOPT": "0",
                },
            )
            self.assertNotIn("DESKTOP_DEXOPT_OK", out2)

    def test_mock_sched_promotes_spi_and_iptsd_rt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mock_bin = root / "mockbin"
            mock_bin.mkdir()
            sched_log = root / "sched.log"
            (mock_bin / "renice").write_text("#!/bin/sh\nexit 0\n")
            (mock_bin / "renice").chmod(0o755)
            (mock_bin / "spx-event-wait").write_text(
                f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"{sched_log}\"\nexit 0\n"
            )
            (mock_bin / "spx-event-wait").chmod(0o755)
            for tool in ("grep", "mkdir", "mv", "readlink", "rmdir", "timeout", "tr"):
                for cand in (Path("/bin") / tool, Path("/usr/bin") / tool):
                    if cand.exists():
                        (mock_bin / tool).symlink_to(cand)
                        break

            _, out = self._run_helper(
                root,
                "sq2.native=ssd",
                extra_env={
                    "SQ2_TEST_PATH": f"{mock_bin}:/bin:/usr/bin",
                    "SQ2_TEST_MOCK_SCHED": "1",
                    "SQ2_POWER_TUNE_SKIP_DEXOPT": "1",
                },
            )
            self.assertIn("SPI_RT_SET:spi2:259", out)
            self.assertIn("IPTSD_RT_SET:9838", out)
            self.assertEqual(
                sched_log.read_text().splitlines(),
                [
                    "--sched-pid 259 --fifo 1 --uclamp-min 384",
                    "--sched-pid 9838 --fifo 1 --uclamp-min 384",
                ],
            )

    def test_runtime_boot_policy_and_full_image_wiring(self):
        bodies = {"init": b"header\n" + fi_mod.ANCHOR + b"tail\n"}
        records = {}
        fi_mod.install_power_tune(records, bodies)
        self.assertIn("bin/spx-power-tune-boot", bodies)
        self.assertIn(fi_mod.POWER_TUNE_HOOK, bodies["init"])
        rbp_mod.apply({"bin/spx-power-tune-boot": bodies["bin/spx-power-tune-boot"]})
        fi_src = (ROOT / "scripts/full_image.py").read_text("utf-8")
        self.assertIn("    install_power_tune(records, bodies)\n", fi_src)
        self.assertIn("probe/lte/lte-framework-boot", fi_src)


    def test_power_input_boot_preserves_ssam_wakeup_default_and_wired(self):
        helper = ROOT / "probe/test2/power-input-boot"
        raw = helper.read_bytes()
        subprocess.run(["sh", "-n"], input=raw, check=True)
        text = raw.decode("utf-8")
        self.assertIn("surface_aggregator_tabletsw gpio_keys pm8941-pwrkey", text)
        self.assertNotIn("power/wakeup", text)
        self.assertNotIn("Csurface,aggregator", text)
        import runtime_boot_policy
        runtime_boot_policy.without_hash_checks("bin/power-input-boot", raw)
        fi = (ROOT / "scripts/full_image.py").read_text(encoding="utf-8")
        self.assertIn("bodies['bin/power-input-boot'] = power_input_boot", fi)

if __name__ == "__main__":
    unittest.main()
