"""Tests for drm/msm a680 UBWC highest_bank_bit=16 patch."""
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import full_image as fi

PATCH_DIR = ROOT / "patches/drm-618-a6xx-ubwc-hbb"
PATCH_FILE = PATCH_DIR / "0001-drm-msm-a6xx-Match-a680-highest_bank_bit-to-sc8180x-UBWC-config.patch"
SOURCE_ARCHIVE = ROOT / "private/build-inputs/kernel-6.18/source/source.tar.gz"


class DrmA680UbwcHbbPatchTests(unittest.TestCase):
    def test_patch_wired_in_full_image_and_touches_only_a6xx_gpu(self):
        self.assertEqual(fi.DEFAULT_A6XX_UBWC_HBB_PATCHES, PATCH_DIR)
        self.assertTrue(PATCH_FILE.is_file())
        fi_source = (ROOT / "scripts/full_image.py").read_text()
        self.assertIn("DEFAULT_A6XX_UBWC_HBB_PATCHES", fi_source)

        _, blocks = fi.split_git_diffs(PATCH_FILE.read_text())
        touched = [name for name, _ in blocks]
        self.assertEqual(touched, ["drivers/gpu/drm/msm/adreno/a6xx_gpu.c"])

    def test_patch_applies_cleanly_in_full_series_on_kernel_and_edp618(self):
        if not SOURCE_ARCHIVE.is_file():
            self.skipTest("private kernel source archive not present")
        with tempfile.TemporaryDirectory(prefix="a680-ubwc-hbb-test-") as td:
            td = Path(td)
            kernel = td / "kernel"
            external = td / "external"
            out = td / "out"
            out.mkdir()

            with tarfile.open(SOURCE_ARCHIVE) as tf:
                members = [
                    m for m in tf.getmembers()
                    if m.name.startswith("kernel/drivers/gpu/drm/msm/")
                    or m.name.startswith("external/edp-618/drivers/gpu/drm/msm/")
                ]
                tf.extractall(td, members=members, filter="data")

            def run(cmd, cwd=None):
                res = subprocess.run(
                    [str(c) for c in cmd],
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, f"cmd={cmd}\n{res.stdout}\n{res.stderr}")
                return res

            extra = (
                fi.DEFAULT_A6XX_MMIO_FIX_PATCHES,
                fi.DEFAULT_DPU_CRTC_KICKOFF_PATCHES,
                ROOT / "patches/drm-618-msm-submit",
                ROOT / "patches/drm-618-msm-vmbind-resv",
                fi.DEFAULT_MSM_ASYNC_CLOSE_PATCHES,
                fi.DEFAULT_A6XX_UBWC_HBB_PATCHES,
            )
            report = fi.apply_kernel_patches(
                fi.DEFAULT_A6XX_PATCHES,
                kernel,
                out,
                run,
                external_source=external,
                extra_patch_dirs=extra,
            )
            self.assertIn(str(PATCH_DIR), report["extra_directories"])

            rel = "drivers/gpu/drm/msm/adreno/a6xx_gpu.c"
            k_txt = (kernel / rel).read_text()
            e_txt = (external / "edp-618" / rel).read_text()
            self.assertEqual(k_txt, e_txt, f"diverged: {rel}")

            start = k_txt.index("static int a6xx_calc_ubwc_config(")
            end = k_txt.index("static void a6xx_set_ubwc_config(", start)
            body = k_txt[start:end]
            self.assertIn("adreno_is_a680(gpu) ||", body)
            self.assertIn("cfg->highest_bank_bit = 16;", body)


if __name__ == "__main__":
    unittest.main()
