#!/usr/bin/env python3
"""Cap Surface Pro X internal eDP link rate at 2.7 Gbps and add HPD delay fallback.

Without `link-frequencies` on `qcom,sc8180x-edp`'s `ports/port@1/endpoint`,
`msm_dp_panel_parse_dt()` defaults `max_dp_link_rate` to HBR2 (5.4 Gbps).
The native 2880x1920@60 panel mode (355.50 MHz @ 24 bpp = 8.532 Gbps) fits
within 4 lanes of HBR (2.7 Gbps = 8.64 Gbps effective) with better signal
margin and reliable post-reset HPD recovery.

Also adds `no-hpd` and `hpd-absent-delay-ms = <200>` on `aux-bus/panel`
(`edp-panel`) so panels whose HPD line stays low in Linux wait a fixed 200 ms
instead of timing out 5 times and powering the panel off.
"""
import argparse
import importlib.util
from pathlib import Path
import struct
import libfdt

spec = importlib.util.spec_from_file_location("dt", Path(__file__).with_name("spx-dt.py"))
dt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dt)

EDP_LINK_FREQ_HZ = 2_700_000_000
HPD_ABSENT_DELAY_MS = 200


def prepare(data):
    fdt = libfdt.Fdt(data)
    before = dt.properties(fdt)
    boards = before.get(("/", "compatible"), b"").split(b"\0")
    if b"microsoft,surface-pro-x" not in boards or b"qcom,sc8180x" not in boards:
        raise ValueError("Surface Pro X / SC8180X required")

    edp_paths = [
        p for (p, n), v in before.items()
        if n == "compatible" and b"qcom,sc8180x-edp" in v.split(b"\0")
    ]
    if len(edp_paths) != 1:
        raise ValueError("expected one qcom,sc8180x-edp node")
    edp_path = edp_paths[0]

    port1_path = f"{edp_path}/ports/port@1"
    if before.get((port1_path, "reg")) != struct.pack(">I", 1):
        raise ValueError(f"expected reg = <1> on {port1_path}")

    endpoint_path = f"{port1_path}/endpoint"
    if (endpoint_path, "remote-endpoint") not in before:
        raise ValueError(f"expected remote-endpoint on {endpoint_path}")

    panel_path = f"{edp_path}/aux-bus/panel"
    panel_compat = before.get((panel_path, "compatible"), b"").split(b"\0")
    if b"edp-panel" not in panel_compat:
        raise ValueError(f"expected edp-panel compatible on {panel_path}")

    expected_link_freq = struct.pack(">Q", EDP_LINK_FREQ_HZ)
    expected_hpd_delay = struct.pack(">I", HPD_ABSENT_DELAY_MS)

    existing_link_freq = before.get((endpoint_path, "link-frequencies"))
    if existing_link_freq is not None and existing_link_freq != expected_link_freq:
        raise ValueError(f"unexpected existing link-frequencies on {endpoint_path}")

    existing_no_hpd = before.get((panel_path, "no-hpd"))
    if existing_no_hpd is not None and existing_no_hpd != b"":
        raise ValueError(f"unexpected existing no-hpd on {panel_path}")

    existing_hpd_delay = before.get((panel_path, "hpd-absent-delay-ms"))
    if existing_hpd_delay is not None and existing_hpd_delay != expected_hpd_delay:
        raise ValueError(f"unexpected existing hpd-absent-delay-ms on {panel_path}")

    if (
        existing_link_freq == expected_link_freq
        and existing_no_hpd == b""
        and existing_hpd_delay == expected_hpd_delay
    ):
        return data

    fdt.resize(len(data) + 512)
    if existing_link_freq is None:
        fdt.setprop(fdt.path_offset(endpoint_path), "link-frequencies", expected_link_freq)
    if existing_no_hpd is None:
        fdt.setprop(fdt.path_offset(panel_path), "no-hpd", b"")
    if existing_hpd_delay is None:
        fdt.setprop(fdt.path_offset(panel_path), "hpd-absent-delay-ms", expected_hpd_delay)
    fdt.pack()

    expected = dict(before)
    expected[endpoint_path, "link-frequencies"] = expected_link_freq
    expected[panel_path, "no-hpd"] = b""
    expected[panel_path, "hpd-absent-delay-ms"] = expected_hpd_delay
    assert dt.properties(fdt) == expected
    original = libfdt.Fdt(data)
    assert [fdt.get_mem_rsv(i) for i in range(fdt.num_mem_rsv())] == [
        original.get_mem_rsv(i) for i in range(original.num_mem_rsv())
    ]
    return bytes(fdt.as_bytearray())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = prepare(args.input.read_bytes())
    with args.output.open("xb") as output:
        output.write(result)
