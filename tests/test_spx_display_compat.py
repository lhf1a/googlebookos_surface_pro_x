"""Host unit tests for probe/test2/spx-display-compat-boot and full_image wiring."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import full_image as fi_mod
import runtime_boot_policy as rbp_mod


def _make_wrapper(path: Path, calls_file: Path, packages: list[str], fail_marker: Path):
    pkg_lines = "\\n".join(f"package:{p}" for p in packages)
    path.write_text(
        f"""#!/bin/sh
set -eu
case "$1" in
getprop)
    echo 1
    ;;
pm)
    if [ "$2" = "list" ] && [ "$3" = "packages" ]; then
        printf '{pkg_lines}\\n'
    fi
    ;;
am)
    echo "$*" >> "{calls_file}"
    [ ! -f "{fail_marker}" ]
    ;;
esac
""",
        encoding="utf-8",
    )
    path.chmod(0o755)


class SpxDisplayCompatTests(unittest.TestCase):
    def _run(self, tmp: Path, packages: list[str], cmdline: str = "", fail: bool = False):
        data_root = tmp / "root"
        data_root.mkdir(exist_ok=True)
        cmd_file = tmp / "cmdline"
        cmd_file.write_text(cmdline + "\n", encoding="utf-8")
        calls_file = tmp / "calls"
        fail_marker = tmp / "fail"
        if fail:
            fail_marker.touch()
        elif fail_marker.exists():
            fail_marker.unlink()
        wrapper = tmp / "android-wrapper.sh"
        _make_wrapper(wrapper, calls_file, packages, fail_marker)
        env = dict(os.environ)
        env.update({
            "SPX_DISPLAY_COMPAT_PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "SPX_DISPLAY_COMPAT_ROOT": str(data_root),
            "SPX_DISPLAY_COMPAT_CMDLINE": str(cmd_file),
            "SPX_DISPLAY_COMPAT_LOCK_DIR": str(tmp / "lock"),
            "SPX_DISPLAY_COMPAT_ANDROID_WRAPPER": str(wrapper),
            "SPX_DISPLAY_COMPAT_SKIP_BOOT_WAIT": "1",
        })
        res = subprocess.run(
            ["sh", str(ROOT / "probe/test2/spx-display-compat-boot")],
            env=env,
            capture_output=True,
            text=True,
        )
        return res, data_root, calls_file

    def test_enables_once_and_retries_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pkgs = ["android", "com.google.ambient.streaming"]

            res, data_root, calls_file = self._run(tmp, pkgs, fail=True)
            self.assertNotEqual(res.returncode, 0)
            stamp = data_root / "data/vendor/spx-display-compat/done-v1"
            self.assertFalse(stamp.exists())
            self.assertFalse((tmp / "lock").exists())
            calls_file.unlink()

            res, data_root, calls_file = self._run(tmp, pkgs, fail=False)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("SPX_DISPLAY_COMPAT_SETUP_COMPLETE", res.stdout)
            calls = calls_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                calls,
                ["am compat enable OVERRIDE_ENABLE_DISPLAY_COMPAT_MODE com.google.ambient.streaming"],
            )
            self.assertEqual(stamp.read_text(encoding="utf-8"), "com.google.ambient.streaming\n")

            # Second run is a no-op so later user `am compat reset` is preserved.
            res2, _, _ = self._run(tmp, pkgs, fail=False)
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(calls_file.read_text(encoding="utf-8").splitlines(), calls)

    def test_skips_when_package_absent_or_rescue(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            res, data_root, calls_file = self._run(tmp, ["android"], cmdline="sq2.rescue=1")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(calls_file.exists())
            self.assertFalse((data_root / "data/vendor/spx-display-compat/done-v1").exists())

            res, data_root, calls_file = self._run(tmp, ["android"], cmdline="sq2.native=ssd")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(calls_file.exists())
            self.assertTrue((data_root / "data/vendor/spx-display-compat/done-v1").exists())

    def test_runtime_boot_policy_and_full_image_wiring(self):
        helper = ROOT / "probe/test2/spx-display-compat-boot"
        raw = helper.read_bytes()
        subprocess.run(["sh", "-n"], input=raw, check=True)
        self.assertTrue(bool(helper.stat().st_mode & stat.S_IXUSR))
        bodies = {"init": b"header\n" + fi_mod.ANCHOR + b"tail\n"}
        records = {}
        fi_mod.install_display_compat(records, bodies)
        self.assertIn("bin/spx-display-compat-boot", bodies)
        self.assertIn(fi_mod.DISPLAY_COMPAT_HOOK, bodies["init"])
        rbp_mod.apply({"bin/spx-display-compat-boot": bodies["bin/spx-display-compat-boot"]})
        fi_src = (ROOT / "scripts/full_image.py").read_text(encoding="utf-8")
        self.assertIn("    install_display_compat(records, bodies)\n", fi_src)


if __name__ == "__main__":
    unittest.main()
