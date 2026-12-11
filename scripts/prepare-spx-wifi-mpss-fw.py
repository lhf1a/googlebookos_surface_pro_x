#!/usr/bin/env python3
"""Validate and stage the Surface Pro X Wi-Fi (Model 2010 / 8180_CAS) no-modem MPSS firmware.

Surface Pro X Wi-Fi-only units (SMBIOS Type 1 SKU `Surface_Pro_X_2010`, ACPI
`SUBSYS_MSNM8180`) do not carry an X24 LTE modem and load the Microsoft-signed
APQ/no-modem MPSS image `qcmpss8180_nm.mbn` (48 MiB at 0x8d800000, matching
`[SubsysReg_APQ]` in `SurfaceProX_subextmpss.inf`).

This helper validates the ELF32 Hexagon DSP load span and stages the private
binary outside Git (e.g. `private/build-inputs/wifi-mpss/qcmpss8180_nm.mbn`).
"""
import argparse
import ctypes
import ctypes.util
import hashlib
from pathlib import Path
import struct

MPSS_BASE_ADDR = 0x8D800000
MPSS_NM_MEM_SIZE = 0x3000000  # 48 MiB ([SubsysReg_APQ] MemoryReservation)
ESP_FIRMWARE_REL = "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn"
KNOWN_WIFI_MPSS_SHA256 = (
    "da7303ae94aee83f969c0218d8560b5de22119ac85b519117bafdc9ef5e3015c"
)


def inspect_mpss_elf(data: bytes) -> tuple[int, int]:
    """Validate an ELF32 Qualcomm Hexagon MPSS image and return (min_addr, span)."""
    if (
        len(data) < 52
        or data[:7] != b"\x7fELF\x01\x01\x01"
        or struct.unpack_from("<H", data, 18)[0] != 164
    ):
        raise ValueError("ELF32 little-endian Qualcomm DSP firmware required")
    phoff = struct.unpack_from("<I", data, 28)[0]
    phentsize, phnum = struct.unpack_from("<HH", data, 42)
    if phentsize != 32 or phnum == 0 or phoff + phentsize * phnum > len(data):
        raise ValueError("invalid firmware program headers")

    min_addr = None
    max_end = 0
    for idx in range(phnum):
        p_type, p_off, _, p_paddr, p_filesz, p_memsz, _, _ = struct.unpack_from(
            "<8I", data, phoff + idx * phentsize
        )
        if p_filesz and p_off + p_filesz > len(data):
            raise ValueError("truncated ELF segment")
        if p_type != 1 or p_memsz == 0:
            continue
        if p_memsz < p_filesz or p_paddr + p_memsz > 2**32:
            raise ValueError("invalid PT_LOAD segment bounds")
        if min_addr is None or p_paddr < min_addr:
            min_addr = p_paddr
        if p_paddr + p_memsz > max_end:
            max_end = p_paddr + p_memsz

    if min_addr is None:
        raise ValueError("no PT_LOAD segments in firmware")
    return min_addr, max_end - min_addr


def validate_wifi_mpss_bytes(data: bytes, *, require_known_sha256: bool = False) -> dict:
    """Verify `qcmpss8180_nm.mbn` fits the APQ 48 MiB MPSS window at 0x8d800000."""
    min_addr, span = inspect_mpss_elf(data)
    if min_addr != MPSS_BASE_ADDR:
        raise ValueError(
            f"unexpected MPSS base address {min_addr:#x} (expected {MPSS_BASE_ADDR:#x})"
        )
    if span <= 0 or span > MPSS_NM_MEM_SIZE:
        raise ValueError(
            f"MPSS no-modem span {span:#x} exceeds APQ reservation {MPSS_NM_MEM_SIZE:#x}"
        )
    digest = hashlib.sha256(data).hexdigest()
    if require_known_sha256 and digest != KNOWN_WIFI_MPSS_SHA256:
        raise ValueError(
            f"SHA-256 mismatch: got {digest}, expected {KNOWN_WIFI_MPSS_SHA256}"
        )
    return {
        "bytes": len(data),
        "sha256": digest,
        "base_addr": min_addr,
        "span": span,
        "mem_size": MPSS_NM_MEM_SIZE,
        "esp_relpath": ESP_FIRMWARE_REL,
    }


def extract_from_cab(cab_path: Path, member_name: str = "qcmpss8180_nm.mbn") -> bytes:
    """Extract `qcmpss8180_nm.mbn` from Microsoft's `SurfaceProX_subextmpss.cab`."""
    lib_name = ctypes.util.find_library("archive") or "libarchive.so.13"
    lib = ctypes.CDLL(lib_name)
    lib.archive_read_new.restype = ctypes.c_void_p
    lib.archive_read_support_format_all.argtypes = [ctypes.c_void_p]
    lib.archive_read_support_filter_all.argtypes = [ctypes.c_void_p]
    lib.archive_read_open_filename.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.archive_read_next_header.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.archive_entry_pathname.argtypes = [ctypes.c_void_p]
    lib.archive_entry_pathname.restype = ctypes.c_char_p
    lib.archive_read_data.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    lib.archive_read_data.restype = ctypes.c_ssize_t
    lib.archive_read_free.argtypes = [ctypes.c_void_p]

    archive = lib.archive_read_new()
    if not archive:
        raise RuntimeError("libarchive archive_read_new failed")
    try:
        lib.archive_read_support_format_all(archive)
        lib.archive_read_support_filter_all(archive)
        if lib.archive_read_open_filename(archive, str(cab_path).encode("utf-8"), 65536) != 0:
            raise ValueError(f"failed to open CAB archive: {cab_path}")
        entry = ctypes.c_void_p()
        buf = ctypes.create_string_buffer(65536)
        target = member_name.lower()
        while lib.archive_read_next_header(archive, ctypes.byref(entry)) == 0:
            raw_name = lib.archive_entry_pathname(entry).decode("utf-8", errors="replace")
            base_name = raw_name.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if base_name != target:
                continue
            chunks = []
            while True:
                n = lib.archive_read_data(archive, buf, 65536)
                if n < 0:
                    raise ValueError(f"error reading {member_name} from {cab_path}")
                if n == 0:
                    break
                chunks.append(buf.raw[:n])
            return b"".join(chunks)
    finally:
        lib.archive_read_free(archive)
    raise FileNotFoundError(f"{member_name} not found in {cab_path}")


def load_optional(private_root: Path) -> tuple[bytes, dict] | None:
    """Load validated optional Wi-Fi no-modem MPSS firmware from private_root if present."""
    candidates = (
        Path(private_root) / "wifi-mpss/qcmpss8180_nm.mbn",
        Path(private_root) / "firmware" / ESP_FIRMWARE_REL,
    )
    for path in candidates:
        if path.is_file():
            data = path.read_bytes()
            meta = validate_wifi_mpss_bytes(data)
            meta["source"] = str(path.resolve())
            return data, meta
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Path to SurfaceProX_subextmpss.cab or qcmpss8180_nm.mbn")
    parser.add_argument("output", type=Path, help="Destination path for validated qcmpss8180_nm.mbn")
    parser.add_argument(
        "--require-known-sha256",
        action="store_true",
        help="Require exact match against pinned Microsoft 10400.4.78.0 SHA-256",
    )
    args = parser.parse_args()

    raw = args.input.read_bytes()
    if raw[:4] == b"MSCF":
        data = extract_from_cab(args.input)
    else:
        data = raw
    meta = validate_wifi_mpss_bytes(data, require_known_sha256=args.require_known_sha256)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(
        f"STAGED {args.output} bytes={meta['bytes']} span={meta['span']:#x} sha256={meta['sha256']}"
    )


if __name__ == "__main__":
    main()
