#!/usr/bin/env python3
"""Raise SC8180X Surface Pro X hid-over-spi bus frequency from 12.5 MHz to 19.2 MHz.

Surface Pro X (SQ1 and SQ2) defines `compatible = "hid-over-spi"` under the
QUPv3 SPI controller with `spi-max-frequency = <12500000>`. In
`drivers/clk/qcom/gcc-sc8180x.c`, `ftbl_gcc_qupv3_wrap0_s0_clk_src` provides an
exact 19.2 MHz direct `P_BI_TCXO` parent step (vs fractional PLL steps) that
increases SPI burst transfer throughput by ~53.6% while maintaining tight clock
margin. Applies uniformly to SQ1 and SQ2 via runtime `hid-over-spi` DT discovery.
"""
import argparse
import importlib.util
from pathlib import Path
import struct
import libfdt

spec = importlib.util.spec_from_file_location("dt", Path(__file__).with_name("spx-dt.py"))
dt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dt)

DEFAULT_SPI_HID_MAX_HZ = 19_200_000
MAX_SAFE_SPI_HID_HZ = 25_000_000


def _find_spi_hid_nodes(before):
    nodes = sorted(
        p for (p, n), v in before.items()
        if n == "compatible" and b"hid-over-spi" in v.split(b"\0")
    )
    if not nodes:
        raise ValueError('no "hid-over-spi" DT nodes found')
    return nodes


def prepare(data, target_hz=DEFAULT_SPI_HID_MAX_HZ):
    if target_hz <= 0 or target_hz > MAX_SAFE_SPI_HID_HZ:
        raise ValueError(f"unsupported spi-max-frequency target: {target_hz}")

    fdt = libfdt.Fdt(data)
    before = dt.properties(fdt)
    boards = before.get(("/", "compatible"), b"").split(b"\0")
    if b"microsoft,surface-pro-x" not in boards or b"qcom,sc8180x" not in boards:
        raise ValueError("Surface Pro X / SC8180X required")

    nodes = _find_spi_hid_nodes(before)
    pending = {}
    desired = struct.pack(">I", target_hz)
    for path in nodes:
        raw = before.get((path, "spi-max-frequency"))
        if raw is None or len(raw) != 4:
            raise ValueError(f"missing or invalid spi-max-frequency on {path}")
        current_hz = struct.unpack(">I", raw)[0]
        if current_hz == 0:
            raise ValueError(f"zero spi-max-frequency on {path}")
        if current_hz < target_hz:
            pending[path] = desired

    if not pending:
        return data

    fdt.resize(len(data) + 256 + 64 * len(pending))
    for path, val in pending.items():
        off = fdt.path_offset(path)
        fdt.setprop(off, "spi-max-frequency", val)
    fdt.pack()

    expected = dict(before)
    for path, val in pending.items():
        expected[path, "spi-max-frequency"] = val
    assert dt.properties(fdt) == expected

    original = libfdt.Fdt(data)
    assert [fdt.get_mem_rsv(i) for i in range(fdt.num_mem_rsv())] == [
        original.get_mem_rsv(i) for i in range(original.num_mem_rsv())
    ]
    return bytes(fdt.as_bytearray())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--freq-hz", type=int, default=DEFAULT_SPI_HID_MAX_HZ)
    args = parser.parse_args()
    args.output.write_bytes(prepare(args.input.read_bytes(), target_hz=args.freq_hz))


if __name__ == "__main__":
    main()
