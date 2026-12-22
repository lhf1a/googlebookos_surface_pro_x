"""Validation tests for configs/powerhint.sq2.json and full_image power/EAS wiring."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import full_image as fi_mod


class SpxPowerhintTests(unittest.TestCase):
    def test_powerhint_schema_values_and_priority_order(self):
        path = ROOT / "configs/powerhint.sq2.json"
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw)
        cfg = json.loads(raw.decode("utf-8"))

        nodes = {n["Name"]: n for n in cfg["Nodes"]}
        self.assertEqual(len(nodes), len(cfg["Nodes"]), "Duplicate Node names")
        for req_node in (
            "TopAppSchedulerWeight",
            "TopAppUclampMin",
            "TopAppUclampMax",
            "ForegroundUclampMin",
            "ForegroundUclampMax",
            "BackgroundUclampMax",
            "SystemBackgroundUclampMax",
            "Dex2oatUclampMax",
            "GpuMinFreq",
        ):
            self.assertIn(req_node, nodes)

        for name, node in nodes.items():
            if name == "GpuMinFreq":
                self.assertEqual(node["Path"], "/sys/class/devfreq/2c00000.gpu/min_freq")
            else:
                self.assertTrue(node["Path"].startswith("/dev/cpuctl/"), f"Unexpected path on {name}")
            self.assertNotIn("latency_sensitive", node["Path"], "Mainline 6.18 lacks latency_sensitive")
            self.assertTrue(node.get("ResetOnInit"), f"{name} must ResetOnInit")
            vals = node["Values"]
            idx = node["DefaultIndex"]
            self.assertIsInstance(vals, list)
            self.assertTrue(0 <= idx < len(vals))

        # Verify libperfmgr priority ordering (index 0 = highest priority).
        self.assertEqual(nodes["TopAppUclampMin"]["Values"], ["80", "50", "40", "15", "0"])
        self.assertEqual(nodes["TopAppUclampMin"]["DefaultIndex"], 4)
        self.assertEqual(nodes["ForegroundUclampMin"]["Path"], "/dev/cpuctl/foreground/cpu.uclamp.min")
        self.assertEqual(nodes["ForegroundUclampMin"]["Values"], ["50", "40", "0"])
        self.assertEqual(nodes["ForegroundUclampMin"]["DefaultIndex"], 2)
        self.assertEqual(nodes["BackgroundUclampMax"]["Values"][nodes["BackgroundUclampMax"]["DefaultIndex"]], "35")
        self.assertEqual(nodes["BackgroundUclampMax"]["Values"][0], "20")
        self.assertEqual(nodes["GpuMinFreq"]["Values"], ["590000000", "500000000", "405000000", "177000000"])
        self.assertEqual(nodes["GpuMinFreq"]["DefaultIndex"], 3)

        seen_hints = set()
        for act in cfg["Actions"]:
            self.assertIn(act["Node"], nodes)
            self.assertIn(act["Value"], nodes[act["Node"]]["Values"])
            self.assertIsInstance(act["Duration"], int)
            self.assertGreaterEqual(act["Duration"], 0)
            seen_hints.add(act["PowerHint"])

        # EXPENSIVE_RENDERING fires continuously during desktop RenderEngine/blur composition;
        # keep TopAppUclampMin below SC8180X Silver core 80% EAS misfit ceiling (~26% of 337 cap)
        # and avoid continuous ForegroundUclampMin pinning.
        exp_min = [
            act["Value"]
            for act in cfg["Actions"]
            if act["PowerHint"] == "EXPENSIVE_RENDERING" and act["Node"] == "TopAppUclampMin"
        ]
        self.assertEqual(exp_min, ["15"])
        exp_fg_min = [
            act["Value"]
            for act in cfg["Actions"]
            if act["PowerHint"] == "EXPENSIVE_RENDERING" and act["Node"] == "ForegroundUclampMin"
        ]
        self.assertEqual(exp_fg_min, [])

        # LAUNCH and INTERACTION must lift both top-app and foreground above Silver misfit ceiling.
        def hint_val(hint, node):
            return [a["Value"] for a in cfg["Actions"] if a["PowerHint"] == hint and a["Node"] == node]

        self.assertEqual(hint_val("INTERACTION", "TopAppUclampMin"), ["40"])
        self.assertEqual(hint_val("INTERACTION", "ForegroundUclampMin"), ["40"])
        self.assertEqual(hint_val("INTERACTION", "GpuMinFreq"), ["500000000"])
        self.assertEqual(hint_val("LAUNCH", "TopAppUclampMin"), ["80"])
        self.assertEqual(hint_val("LAUNCH", "ForegroundUclampMin"), ["50"])
        self.assertEqual(hint_val("LAUNCH", "GpuMinFreq"), ["590000000"])

        for req_hint in (
            "INTERACTION",
            "LAUNCH",
            "LOW_POWER",
            "PROFILE_VIDEO_PLAYBACK",
            "PROFILE_AC_POLICY",
            "DISPLAY_INACTIVE",
            "DEVICE_IDLE",
        ):
            self.assertIn(req_hint, seen_hints)

        adpf_list = cfg.get("AdpfConfig")
        self.assertIsInstance(adpf_list, list)
        self.assertTrue(adpf_list)
        adpf = adpf_list[0]
        self.assertEqual(adpf["Name"], "ADPF_DEFAULT")
        self.assertIs(adpf["PID_On"], True)
        self.assertIs(adpf["UclampMin_On"], True)
        for key in (
            "PID_Po", "PID_Pu", "PID_I", "PID_I_Init", "PID_I_High", "PID_I_Low",
            "PID_Do", "PID_Du", "SamplingWindow_P", "SamplingWindow_I", "SamplingWindow_D",
            "UclampMin_Init", "UclampMin_High", "UclampMin_Low",
            "UclampMin_LoadUp", "UclampMin_LoadReset", "UclampMin_LoadSpike",
            "ReportingRateLimitNs", "TargetTimeFactor", "StaleTimeFactor",
        ):
            self.assertIn(key, adpf, f"Missing AdpfConfig field {key}")
        self.assertTrue(0 <= adpf["UclampMin_Low"] <= adpf["UclampMin_Init"] <= adpf["UclampMin_High"] <= 1024)
        self.assertGreaterEqual(adpf["UclampMin_Init"], 270)
        self.assertGreaterEqual(adpf["UclampMin_LoadUp"], 270)
        self.assertGreaterEqual(adpf["UclampMin_LoadReset"], 270)
        self.assertTrue(adpf["PID_I_Low"] <= adpf["PID_I_Init"] <= adpf["PID_I_High"])
        self.assertGreater(adpf["ReportingRateLimitNs"], 0)
        self.assertGreater(adpf["TargetTimeFactor"], 0.0)
        self.assertGreater(adpf["StaleTimeFactor"], 0.0)

    def test_full_image_installs_powerhint_and_eas_dtb(self):
        records, bodies = {}, {}
        fi_mod.install_powerhint(records, bodies)
        key = "etc/googlebook-security/etc/powerhint.json"
        self.assertIn(key, bodies)
        self.assertEqual(
            json.loads(bodies[key].decode("utf-8")),
            json.loads((ROOT / "configs/powerhint.sq2.json").read_text("utf-8")),
        )
        fi_src = (ROOT / "scripts/full_image.py").read_text("utf-8")
        self.assertIn("prepare-spx-cpu-eas-dtb.py", fi_src)
        self.assertIn("install_powerhint(records, bodies)", fi_src)
        self.assertIn("install_task_profiles(records, bodies)", fi_src)
        self.assertIn("install_event_watchers(records, bodies", fi_src)

    def test_task_profiles_override_and_display_rc_affinity(self):
        tp_path = ROOT / "configs/task_profiles.sq2.json"
        tp_raw = tp_path.read_bytes()
        self.assertNotIn(b"\r\n", tp_raw)
        tp_cfg = json.loads(tp_raw.decode("utf-8"))
        by_name = {p["Name"]: p for p in tp_cfg["Profiles"]}
        for name in ("SFMainPolicy", "SFRenderEnginePolicy"):
            self.assertIn(name, by_name)
            self.assertEqual(
                by_name[name]["Actions"],
                [{"Name": "JoinCgroup", "Params": {"Controller": "cpuset", "Path": "top-app"}}],
            )
        records, bodies = {}, {}
        fi_mod.install_task_profiles(records, bodies)
        key = "etc/googlebook-security/etc/task_profiles.json"
        self.assertIn(key, bodies)
        self.assertEqual(json.loads(bodies[key].decode("utf-8")), tp_cfg)

        composer_rc = (ROOT / "configs/sq2-qti-system-composer.rc").read_text("utf-8")
        self.assertIn("restorecon /vendor/etc/task_profiles.json", composer_rc)
        self.assertIn("restorecon /vendor/etc/powerhint.json", composer_rc)
        self.assertIn("task_profiles ProcessCapacityMax HighPerformance", composer_rc)
        self.assertNotIn("ServiceCapacityLow", composer_rc)

        allocator_rc = (ROOT / "configs/sq2-qti-system-allocator.rc").read_text("utf-8")
        self.assertIn("task_profiles ProcessCapacityHigh HighPerformance", allocator_rc)
        self.assertNotIn("ServiceCapacityLow", allocator_rc)


if __name__ == "__main__":
    unittest.main()
