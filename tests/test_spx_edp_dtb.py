"""Tests for Surface Pro X eDP 2.7 Gbps link cap and panel timing patches."""
import importlib.util
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
import libfdt

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("edp_dt", ROOT / "scripts/prepare-spx-edp-dtb.py")
edp_dt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edp_dt)

PATCH_0002 = ROOT / "patches/spx-portable-boot/0002-panel-power-handoff.patch"
PATCH_0020 = ROOT / "patches/spx-portable-boot/0020-spx-edp-2.7g-and-panel-timing.patch"
SOURCE_ARCHIVE = ROOT / "private/build-inputs/kernel-6.18/source/source.tar.gz"
BOARD_DTS = ROOT / "private/build-inputs/kernel-6.18/board.dts"


def compile_dts(dts_text):
    with tempfile.TemporaryDirectory(prefix="spx-edp-dt-") as td:
        src = Path(td) / "test.dts"
        dst = Path(td) / "test.dtb"
        src.write_text(dts_text)
        subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", str(dst), str(src)], check=True)
        return dst.read_bytes()


def fixture(
    *,
    board="microsoft,surface-pro-x",
    edp_compat="qcom,sc8180x-edp",
    panel_compat="edp-panel",
    endpoint_extra="",
    panel_extra="",
):
    return f"""/dts-v1/;
/memreserve/ 0x99000000 0x1400000;
/ {{
    compatible = "{board}", "qcom,sc8180x";
    #address-cells = <2>;
    #size-cells = <2>;
    unrelated {{ keep = <42>; }};
    soc@0 {{
        #address-cells = <2>;
        #size-cells = <2>;
        display-subsystem@ae00000 {{
            #address-cells = <2>;
            #size-cells = <2>;
            displayport-controller@ae9a000 {{
                compatible = "{edp_compat}";
                data-lanes = <0 1 2 3>;
                ports {{
                    #address-cells = <1>;
                    #size-cells = <0>;
                    port@0 {{
                        reg = <0>;
                        endpoint {{
                            remote-endpoint = <0x81>;
                        }};
                    }};
                    port@1 {{
                        reg = <1>;
                        endpoint {{
                            remote-endpoint = <0x82>;
                            phandle = <0x85>;
                            {endpoint_extra}
                        }};
                    }};
                }};
                aux-bus {{
                    panel {{
                        compatible = "{panel_compat}";
                        enable-gpios = <0x32 0x82 0x00>;
                        {panel_extra}
                        ports {{
                            #address-cells = <1>;
                            #size-cells = <0>;
                            port@0 {{
                                reg = <0>;
                                endpoint {{
                                    remote-endpoint = <0x85>;
                                    phandle = <0x82>;
                                }};
                            }};
                        }};
                    }};
                }};
            }};
        }};
    }};
}};
"""


class SpxEdpDtbTests(unittest.TestCase):
    def test_caps_edp_link_frequency_and_adds_hpd_delay_idempotently(self):
        before = compile_dts(fixture())
        after = edp_dt.prepare(before)
        props_before = edp_dt.dt.properties(libfdt.Fdt(before))
        props_after = edp_dt.dt.properties(libfdt.Fdt(after))

        ep_path = "/soc@0/display-subsystem@ae00000/displayport-controller@ae9a000/ports/port@1/endpoint"
        panel_path = "/soc@0/display-subsystem@ae00000/displayport-controller@ae9a000/aux-bus/panel"
        self.assertEqual(
            props_after[ep_path, "link-frequencies"],
            struct.pack(">Q", 2_700_000_000),
        )
        self.assertEqual(props_after[panel_path, "no-hpd"], b"")
        self.assertEqual(
            props_after[panel_path, "hpd-absent-delay-ms"],
            struct.pack(">I", 200),
        )
        for key, value in props_before.items():
            self.assertEqual(props_after[key], value)
        self.assertEqual(edp_dt.prepare(after), after)

    def test_rejects_invalid_board_or_conflicting_properties(self):
        with self.assertRaisesRegex(ValueError, "Surface Pro X"):
            edp_dt.prepare(compile_dts(fixture(board="other,board")))
        with self.assertRaisesRegex(ValueError, "qcom,sc8180x-edp"):
            edp_dt.prepare(compile_dts(fixture(edp_compat="qcom,other-dp")))
        with self.assertRaisesRegex(ValueError, "edp-panel"):
            edp_dt.prepare(compile_dts(fixture(panel_compat="other,panel")))
        with self.assertRaisesRegex(ValueError, "existing link-frequencies"):
            edp_dt.prepare(compile_dts(fixture(endpoint_extra="link-frequencies = /bits/ 64 <5400000000>;")))
        with self.assertRaisesRegex(ValueError, "existing no-hpd"):
            edp_dt.prepare(compile_dts(fixture(panel_extra="no-hpd = <1>;")))
        with self.assertRaisesRegex(ValueError, "existing hpd-absent-delay-ms"):
            edp_dt.prepare(compile_dts(fixture(panel_extra="hpd-absent-delay-ms = <100>;")))

    def test_full_image_wires_prepare_spx_edp_dtb(self):
        text = (ROOT / "scripts/full_image.py").read_text(encoding="utf-8")
        self.assertIn("prepare-spx-edp-dtb.py", text)

    def test_kernel_patch_content_matches_expected_settings(self):
        patch_text = PATCH_0020.read_text(encoding="utf-8")
        self.assertIn("link-frequencies = /bits/ 64 <2700000000>;", patch_text)
        self.assertIn("no-hpd;", patch_text)
        self.assertIn("hpd-absent-delay-ms = <200>;", patch_text)
        self.assertIn(
            '-	EDP_PANEL_ENTRY(\'L\', \'G\', \'D\', 0x0555, &delay_200_500_e50, "LP129WT112684"),',
            patch_text,
        )
        self.assertIn(
            '+	EDP_PANEL_ENTRY(\'L\', \'G\', \'D\', 0x0555, &delay_200_500_e200_d200, "LP129WT112684"),',
            patch_text,
        )

    @unittest.skipUnless(BOARD_DTS.is_file(), "requires private board.dts")
    def test_transforms_real_board_dts_and_matches_hardware_panel_profiles(self):
        raw = subprocess.check_output(["dtc", "-q", "-I", "dts", "-O", "dtb", str(BOARD_DTS)])
        after = edp_dt.prepare(raw)
        props = edp_dt.dt.properties(libfdt.Fdt(after))
        ep_path = "/soc@0/display-subsystem@ae00000/displayport-controller@ae9a000/ports/port@1/endpoint"
        panel_path = "/soc@0/display-subsystem@ae00000/displayport-controller@ae9a000/aux-bus/panel"
        self.assertEqual(props[ep_path, "link-frequencies"], struct.pack(">Q", 2_700_000_000))
        self.assertEqual(props[panel_path, "no-hpd"], b"")
        self.assertEqual(props[panel_path, "hpd-absent-delay-ms"], struct.pack(">I", 200))
        self.assertEqual(edp_dt.prepare(after), after)

    @unittest.skipUnless(SOURCE_ARCHIVE.is_file(), "requires private kernel source.tar.gz")
    def test_kernel_patch_applies_cleanly_after_0002_with_fuzz_zero(self):
        with tempfile.TemporaryDirectory(prefix="spx-edp-patch-") as td:
            td = Path(td)
            with tarfile.open(SOURCE_ARCHIVE, "r:gz") as tf:
                for member in (
                    "kernel/drivers/gpu/drm/panel/panel-edp.c",
                    "kernel/arch/arm64/boot/dts/qcom/sc8180x-surface-pro-x.dts",
                ):
                    tf.extract(member, td, filter="data")
            for patch in (PATCH_0002, PATCH_0020):
                subprocess.run(
                    ["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", str(patch)],
                    cwd=td / "kernel",
                    check=True,
                    capture_output=True,
                )
            panel_src = (td / "kernel/drivers/gpu/drm/panel/panel-edp.c").read_text(encoding="utf-8")
            dts_src = (td / "kernel/arch/arm64/boot/dts/qcom/sc8180x-surface-pro-x.dts").read_text(encoding="utf-8")
            self.assertIn(
                "EDP_PANEL_ENTRY('L', 'G', 'D', 0x0555, &delay_200_500_e200_d200, \"LP129WT112684\")",
                panel_src,
            )
            self.assertIn("link-frequencies = /bits/ 64 <2700000000>;", dts_src)
            self.assertIn("no-hpd;", dts_src)
            self.assertIn("hpd-absent-delay-ms = <200>;", dts_src)


if __name__ == "__main__":
    unittest.main()
