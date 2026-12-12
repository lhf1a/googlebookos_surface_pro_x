"""Unit tests for Surface Pro X Wi-Fi (Model 2010 / 8180_CAS) MPSS support
and non-blocking peripheral / Rescue Mode boot sequencing.
"""
import ctypes.util
import importlib.util
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_mpss_elf(base_addr=0x8D800000, memsz=0x3000000, machine=164, filesz=4):
    buf = bytearray(88)
    buf[:7] = b"\x7fELF\x01\x01\x01"
    struct.pack_into("<H", buf, 18, machine)
    struct.pack_into("<I", buf, 28, 52)
    struct.pack_into("<HH", buf, 42, 32, 1)
    struct.pack_into("<8I", buf, 52, 1, 84, base_addr, base_addr, filesz, memsz, 5, 0x1000)
    return bytes(buf)


def build_smbios_type1(sku: str | None) -> bytes:
    """Build a minimal SMBIOS Type 1 (System Information) + Type 127 table."""
    # Type 1 formatted area is 0x1b (27) bytes in SMBIOS 2.4+; SKU index is at offset 0x19.
    hdr = bytearray(0x1B)
    hdr[0] = 1
    hdr[1] = 0x1B
    strings = b"Microsoft Corporation\0Surface Pro X\0"
    if sku is not None:
        hdr[0x19] = 3
        strings += sku.encode("ascii") + b"\0"
    else:
        hdr[0x19] = 0
    # Double-NUL terminator after strings + Type 127 End-of-Table
    return bytes(hdr) + strings + b"\0" + bytes([127, 4, 0, 0, 0, 0])


class WifiMpssFirmwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fw_mod = load_script("prepare-spx-wifi-mpss-fw")

    def test_validates_apq_elf_bounds_and_rejects_bad_inputs(self):
        meta = self.fw_mod.validate_wifi_mpss_bytes(make_mpss_elf())
        self.assertEqual(meta["base_addr"], 0x8D800000)
        self.assertEqual(meta["span"], 0x3000000)
        self.assertEqual(meta["esp_relpath"], "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn")

        # Reject wrong base, overflowing 150 MiB LTE span, wrong arch, and bad SHA-256
        with self.assertRaisesRegex(ValueError, "base address"):
            self.fw_mod.validate_wifi_mpss_bytes(make_mpss_elf(base_addr=0x8D000000))
        with self.assertRaisesRegex(ValueError, "exceeds APQ"):
            self.fw_mod.validate_wifi_mpss_bytes(make_mpss_elf(memsz=0x9600000))
        with self.assertRaisesRegex(ValueError, "Qualcomm DSP"):
            self.fw_mod.validate_wifi_mpss_bytes(make_mpss_elf(machine=183))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.fw_mod.validate_wifi_mpss_bytes(make_mpss_elf(), require_known_sha256=True)

    def test_staged_private_wifi_mpss_if_present(self):
        staged = ROOT / "private/build-inputs/wifi-mpss/qcmpss8180_nm.mbn"
        if not staged.is_file():
            self.skipTest("private wifi-mpss firmware not staged")
        meta = self.fw_mod.validate_wifi_mpss_bytes(
            staged.read_bytes(), require_known_sha256=True
        )
        self.assertEqual(meta["bytes"], 5217520)
        self.assertEqual(meta["span"], 0x3000000)


class WifiMpssEfiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.efi_mod = load_script("prepare-spx-wifi-mpss-efi")

    @unittest.skipUnless(shutil.which("cc"), "host C compiler required")
    def test_smbios_sku_parser_and_per_node_fdt_publish_c_harness(self):
        sku_c = self.efi_mod.SPX_SKU_C
        sku_fn = sku_c[sku_c.index("static UINT64 spx_le") : sku_c.index("BOOLEAN spx_is_wifi_only_sku")]
        pub_c = self.efi_mod.PUBLISH_REPLACEMENT
        pub_fn = pub_c[: pub_c.index("EFI_STATUS sq2_preboot_publish_results")]

        t_wifi = build_smbios_type1("Surface_Pro_X_2010")
        t_sq1_lte = build_smbios_type1("Surface_Pro_X_1876")
        t_sq2_lte = build_smbios_type1("Surface_Pro_X_H_1876")
        t_prefix = build_smbios_type1("Surface_Pro_X_2010_X")
        t_none = build_smbios_type1(None)

        def c_arr(name: str, data: bytes) -> str:
            return f"static const uint8_t {name}[] = {{" + ",".join(str(b) for b in data) + "};"

        self.assertNotIn("!CompareGuid", sku_c)
        self.assertIn("spx_guid_eq", sku_c)
        harness = (
            r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <libfdt.h>
typedef uint8_t UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef size_t UINTN;
typedef int BOOLEAN;
typedef int EFI_STATUS;
typedef struct { UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8]; } EFI_GUID;
#define TRUE 1
#define FALSE 0
#define EFI_SUCCESS 0
#define EFI_INVALID_PARAMETER 1
#define CopyMem(d, s, l) memcpy((d), (s), (l))
static void *result_dtb;
"""
            + sku_fn
            + "\n"
            + pub_fn
            + "\n"
            + "\n".join(
                [
                    c_arr("t_wifi", t_wifi),
                    c_arr("t_sq1_lte", t_sq1_lte),
                    c_arr("t_sq2_lte", t_sq2_lte),
                    c_arr("t_prefix", t_prefix),
                    c_arr("t_none", t_none),
                ]
            )
            + r"""
static void make_rproc(void *b, const char *name, const char *fw, uint32_t done, uint32_t st0) {
    int soc = fdt_path_offset(b, "/soc@0");
    if (soc < 0) soc = fdt_add_subnode(b, 0, "soc@0");
    int n = fdt_add_subnode(b, soc, name);
    assert(n >= 0);
    assert(!fdt_setprop(b, n, "microsoft,el2-preboot", NULL, 0));
    assert(!fdt_setprop_u32(b, n, "microsoft,el2-preboot-complete", done));
    uint32_t tr[6] = {st0, 0x11, 0x22, 0x33, 0x44, 0x55};
    assert(!fdt_setprop(b, n, "microsoft,el2-preboot-status", tr, sizeof(tr)));
    if (fw) assert(!fdt_setprop_string(b, n, "firmware-name", fw));
}

int main(void) {
    uint8_t sum_ok[4] = {0x10, 0x20, 0xd0, 0x00};
    EFI_GUID ga = {0xf2fd1544, 0x9794, 0x4a2c, {0x99, 0x2e, 0xe5, 0xbb, 0xcf, 0x20, 0xe3, 0x94}};
    EFI_GUID gb = {0xf2fd1544, 0x9794, 0x4a2c, {0x99, 0x2e, 0xe5, 0xbb, 0xcf, 0x20, 0xe3, 0x94}};
    EFI_GUID gc = {0xeb9d2d31, 0x2d88, 0x11d3, {0x9a, 0x16, 0x00, 0x90, 0x27, 0x3f, 0xc1, 0x4d}};
    assert(spx_guid_eq(&ga, &gb) == 1);
    assert(spx_guid_eq(&ga, &gc) == 0);
    assert(spx_sumok(sum_ok, 4) == 1);
    assert(spx_le(sum_ok, 2) == 0x2010ULL);
    assert(spx_smbios_table_is_wifi_only(t_wifi, sizeof(t_wifi)) == 1);
    assert(spx_smbios_table_is_wifi_only(t_sq1_lte, sizeof(t_sq1_lte)) == 0);
    assert(spx_smbios_table_is_wifi_only(t_sq2_lte, sizeof(t_sq2_lte)) == 0);
    assert(spx_smbios_table_is_wifi_only(t_prefix, sizeof(t_prefix)) == 0);
    assert(spx_smbios_table_is_wifi_only(t_none, sizeof(t_none)) == 0);
    assert(spx_smbios_table_is_wifi_only(t_wifi, 10) == 0);

    uint64_t src[512], dst[512];
    result_dtb = src;
    assert(!fdt_create_empty_tree(src, sizeof(src)));
    assert(!fdt_create_empty_tree(dst, sizeof(dst)));
    make_rproc(src, "remoteproc@4080000", "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn", 1, 11);
    make_rproc(dst, "remoteproc@4080000", "qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn", 0, 0);
    make_rproc(src, "remoteproc@2400000", NULL, 0, 12);
    make_rproc(dst, "remoteproc@2400000", NULL, 0, 0);

    /* Completed MPSS copies status, complete=1, and updated Wi-Fi firmware-name */
    assert(spx_publish_one_node(dst, "/soc@0/remoteproc@4080000", "microsoft,el2-preboot", TRUE) == EFI_SUCCESS);
    int n = fdt_path_offset(dst, "/soc@0/remoteproc@4080000");
    int len = 0;
    const fdt32_t *done = fdt_getprop(dst, n, "microsoft,el2-preboot-complete", &len);
    assert(done && len == 4 && fdt32_to_cpu(*done) == 1);
    const char *fw = fdt_getprop(dst, n, "firmware-name", &len);
    assert(fw && strcmp(fw, "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn") == 0);

    /* Failed SLPI publishes diagnostic status (12) but keeps complete=0 without failing publish */
    assert(spx_publish_one_node(dst, "/soc@0/remoteproc@2400000", "microsoft,el2-preboot", FALSE) == EFI_SUCCESS);
    n = fdt_path_offset(dst, "/soc@0/remoteproc@2400000");
    done = fdt_getprop(dst, n, "microsoft,el2-preboot-complete", &len);
    assert(done && len == 4 && fdt32_to_cpu(*done) == 0);
    const uint32_t *tr = fdt_getprop(dst, n, "microsoft,el2-preboot-status", &len);
    assert(tr && len == 24 && tr[0] == 12);
    return 0;
}
"""
        )

        with tempfile.TemporaryDirectory(prefix="spx-wifi-efi-test-") as td:
            root = Path(td)
            (root / "test.c").write_text(harness, encoding="utf-8")
            cc_cmd = [
                "cc", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                "-fno-pie", "-no-pie", str(root / "test.c"),
            ]
            if Path("/usr/include/libfdt.h").is_file():
                cc_cmd += ["-lfdt"]
            else:
                fdt_so = ctypes.util.find_library("fdt")
                lib_path = next(
                    (
                        p
                        for p in (
                            Path("/usr/lib/x86_64-linux-gnu/libfdt.so.1"),
                            Path("/lib/x86_64-linux-gnu/libfdt.so.1"),
                        )
                        if p.is_file()
                    ),
                    Path(fdt_so) if fdt_so else None,
                )
                if lib_path is None:
                    self.skipTest("libfdt unavailable")
                (root / "libfdt.h").write_text(
                    r"""
#pragma once
#include <stdint.h>
#include <string.h>
typedef uint32_t fdt32_t;
#define FDT_ERR_NOTFOUND 1
static inline uint32_t fdt32_to_cpu(fdt32_t x) { return __builtin_bswap32(x); }
static inline fdt32_t cpu_to_fdt32(uint32_t x) { return __builtin_bswap32(x); }
int fdt_create_empty_tree(void *buf, int bufsize);
int fdt_add_subnode(void *fdt, int parentoffset, const char *name);
int fdt_path_offset(const void *fdt, const char *path);
const void *fdt_getprop(const void *fdt, int nodeoffset, const char *name, int *lenp);
int fdt_setprop(void *fdt, int nodeoffset, const char *name, const void *val, int len);
int fdt_setprop_inplace(void *fdt, int nodeoffset, const char *name, const void *val, int len);
static inline int fdt_setprop_string(void *fdt, int nodeoffset, const char *name, const char *str) {
    return fdt_setprop(fdt, nodeoffset, name, str, (int)strlen(str) + 1);
}
static inline int fdt_setprop_u32(void *fdt, int nodeoffset, const char *name, uint32_t val) {
    fdt32_t tmp = cpu_to_fdt32(val);
    return fdt_setprop(fdt, nodeoffset, name, &tmp, sizeof(tmp));
}
static inline int fdt_setprop_inplace_u32(void *fdt, int nodeoffset, const char *name, uint32_t val) {
    fdt32_t tmp = cpu_to_fdt32(val);
    return fdt_setprop_inplace(fdt, nodeoffset, name, &tmp, sizeof(tmp));
}
""",
                    encoding="utf-8",
                )
                cc_cmd += ["-I", str(root), str(lib_path)]
            subprocess.run(cc_cmd + ["-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)


class RuntimeGuardsAndPeripheralBootTests(unittest.TestCase):
    def test_el2_rmtfs_accepts_lte_caspar_and_nm_mpss(self):
        source = (ROOT / "probe/virtualization/el2-rmtfs-start").read_text(encoding="utf-8")
        for fw, ok in (
            ("qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn", True),
            ("qcom/msft/surface/pro-x-cas/qcmpss8180.mbn", True),
            ("qcom/msft/surface/pro-x/qcmpss8180_nm.mbn", True),
            ("qcom/msft/surface/pro-x/unknown.mbn", False),
        ):
            with self.subTest(fw=fw), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "cmdline").write_text("sq2.el2=1\n", encoding="utf-8")
                (root / "bin").mkdir()
                p = root / "sys/remoteproc0"
                dt = p / "device/of_node"
                dt.mkdir(parents=True)
                (p / "state").write_text("attached\n", encoding="utf-8")
                (p / "firmware").write_text(fw + "\n", encoding="utf-8")
                (dt / "compatible").write_bytes(b"qcom,sc8180x-mpss-pas\0")
                (dt / "firmware-name").write_bytes(fw.encode() + b"\0")
                (root / "rmtfs_mem").symlink_to("/dev/null")
                stub = root / "bin/rmtfs"
                stub.write_text('#!/bin/sh\nprintf "RMTFS %s\\n" "$*"\n', encoding="utf-8")
                stub.chmod(0o755)
                code = (
                    source.replace("/proc/cmdline", str(root / "cmdline"))
                    .replace("/sys/class/remoteproc", str(root / "sys"))
                    .replace("/dev/qcom_rmtfs_mem1", str(root / "rmtfs_mem"))
                )
                res = subprocess.run(
                    ["sh", "-c", code],
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, PATH=str(root / "bin") + ":" + os.environ["PATH"]),
                )
                self.assertEqual(res.returncode == 0, ok, res.stderr)

    def test_lte_unit_guard_skips_wifi_only_2010_and_nm_mpss(self):
        source = (ROOT / "probe/lte/lte-unit-guard").read_text(encoding="utf-8")
        cases = [
            ("Surface_Pro_X_1876", "qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn", True),
            ("Surface_Pro_X_H_1876", "qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn", True),
            ("Surface_Pro_X_2010", "qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn", False),
            ("Surface_Pro_X_1876", "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn", False),
            ("Surface_Pro_X_1876", "qcom/msft/surface/pro-x/qcmpss8180_nm.mbn", False),
        ]
        for sku, fw, expect_ok in cases:
            with self.subTest(sku=sku, fw=fw), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "cmdline").write_text("sq2.el2=1 nohibernate\n", encoding="utf-8")
                (root / "model").write_bytes(b"Microsoft Surface Pro X (SQ1)\0")
                (root / "sku").write_text(sku + "\n", encoding="utf-8")
                (root / "fw").write_bytes(fw.encode() + b"\0")
                code = (
                    source.replace("/proc/cmdline", str(root / "cmdline"))
                    .replace("/proc/device-tree/model", str(root / "model"))
                )
                env = dict(
                    os.environ,
                    SPX_DMI_SKU_FILE=str(root / "sku"),
                    SPX_MPSS_FW_NODE=str(root / "fw"),
                )
                res = subprocess.run(["sh", "-c", code], capture_output=True, text=True, env=env)
                self.assertEqual(res.returncode == 0, expect_ok, res.stderr)

    def test_spx_peripheral_boot_skips_rescue_respects_nowifi_and_is_idempotent(self):
        script = ROOT / "probe/test2/spx-peripheral-boot"
        subprocess.run(["sh", "-n", str(script)], check=True)
        for mode in ("normal", "rescue", "esp_nowifi", "cmdline_nowifi"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                bin_dir = root / "bin"
                bin_dir.mkdir()
                (root / "media/esp").mkdir(parents=True)
                (root / "run").mkdir()
                (root / "logs").mkdir()
                calls = root / "calls.log"
                for tool in ("modprobe", "hwclock", "cpu-frequency-start", "touch-services", "wifi-services"):
                    p = bin_dir / tool
                    p.write_text(f'#!/bin/sh\necho "{tool}:$*" >> "{calls}"\n', encoding="utf-8")
                    p.chmod(0o755)
                cmdline = "sq2.el2=1"
                if mode == "rescue":
                    cmdline += " sq2.rescue=1"
                elif mode == "cmdline_nowifi":
                    cmdline += " spx.nowifi=1"
                elif mode == "esp_nowifi":
                    (root / "media/esp/SPX-NO-WIFI-INIT").touch()
                (root / "cmdline").write_text(cmdline + "\n", encoding="utf-8")

                # Patch PATH inside script call so busybox sh uses stubbed tools
                body = script.read_text(encoding="utf-8").replace(
                    "export PATH=/bin:/sbin", f"export PATH={bin_dir}:/bin:/usr/bin:/sbin"
                )
                runner = root / "run-peripheral.sh"
                runner.write_text(body, encoding="utf-8")
                runner.chmod(0o755)
                env = dict(
                    os.environ,
                    SPX_PERIPHERAL_ROOT=str(root),
                    SPX_CMDLINE_FILE=str(root / "cmdline"),
                )
                res = subprocess.run(["sh", str(runner)], capture_output=True, text=True, env=env, check=True)
                log_text = calls.read_text(encoding="utf-8") if calls.exists() else ""
                if mode == "rescue":
                    self.assertEqual(log_text, "")
                elif mode == "normal":
                    self.assertIn("wifi-services:", log_text)
                    self.assertIn("modprobe:ath10k_snoc", log_text)
                    self.assertTrue((root / "run/spx-rmtfs-ready").exists())
                    self.assertTrue((root / "run/spx-peripheral-wifi-done").exists())
                    # Second call is a no-op due to lockdir (produces no stdout)
                    res2 = subprocess.run(["sh", str(runner)], capture_output=True, text=True, env=env, check=True)
                    self.assertEqual(res2.stdout, "")
                else:
                    self.assertNotIn("wifi-services:", log_text)
                    self.assertNotIn("ath10k_snoc", log_text)
                    self.assertIn("SPX_PERIPHERAL_WIFI_SKIPPED", res.stdout)
                    self.assertTrue((root / "run/spx-peripheral-wifi-done").exists())

    def test_rescue_net_skips_wifi_when_esp_marker_present(self):
        script = ROOT / "probe/rescue/spx-rescue-net"
        subprocess.run(["sh", "-n", str(script)], check=True)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "media/esp").mkdir(parents=True)
            (root / "media/esp/SPX-RESCUE-NOWIFI").touch()
            (root / "run").mkdir()
            (root / "logs").mkdir()
            (root / "sys/class/net").mkdir(parents=True)
            (root / "etc").mkdir()
            env = dict(
                os.environ,
                SPX_RESCUE_ROOT=str(root),
                SPX_RESCUE_PATH="/bin:/usr/bin:/sbin:/usr/sbin",
            )
            res = subprocess.run(["sh", str(script), "start"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("SPX_RESCUE_NET_STARTED", res.stdout)
            self.assertIn("SPX_RESCUE_WIFI_SKIPPED", (root / "logs/rescue-wifi-init.txt").read_text(encoding="utf-8"))
            # Clean up background usb-watch loop
            subprocess.run(["sh", str(script), "stop"], capture_output=True, text=True, env=env, check=True)


if __name__ == "__main__":
    unittest.main()
