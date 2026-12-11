#!/usr/bin/env python3
"""Extend a prepared SC8180X SLPI qebspil EFI source tree with:
1. Runtime SMBIOS Type 1 SKU detection for Surface Pro X Wi-Fi (Model 2010,
   SKU `Surface_Pro_X_2010`, codename Caspar / 8180_CAS): automatically selects
   `qcom/msft/surface/pro-x-cas/qcmpss8180.mbn` (`qcmpss8180_nm.mbn`, 48 MiB at
   0x8d800000 per `[SubsysReg_APQ]`) instead of the 150 MiB LTE MPSS image, and
   propagates the actual `firmware-name` into the kernel DTB in-place.
2. Non-blocking per-PAS result publication: a failing optional peripheral DSP
   (e.g., SLPI or an incompatible MPSS) records its diagnostic trace and leaves
   `microsoft,el2-preboot-complete = 0` without aborting remaining DSPs or
   forcing a cold reboot before Linux can reach the desktop or Rescue Mode.
"""
import argparse
from pathlib import Path
import shutil

SPX_WIFI_MPSS_FW = "qcom/msft/surface/pro-x-cas/qcmpss8180.mbn"
SPX_LTE_MPSS_FW = "qcom/msft/surface/pro-x-sq2/qcmpss8180.mbn"
assert len(SPX_WIFI_MPSS_FW) == len(SPX_LTE_MPSS_FW), "in-place DT firmware-name length must match"

SPX_SKU_C = r'''// SPDX-License-Identifier: GPL-2.0-only
/* Checksum-validated SMBIOS Type 1 SKU detection for Surface Pro X Wi-Fi (2010). */
#include <efi.h>
#include <efilib.h>
#include <string.h>
#include "qebspil.h"

static UINT64 spx_le(const UINT8 *p, UINTN n)
{
	UINT64 v = 0;
	for (UINTN i = 0; i < n; i++)
		v |= (UINT64)p[i] << (8 * i);
	return v;
}

static int spx_sumok(const UINT8 *p, UINTN n)
{
	UINT8 s = 0;
	while (n--)
		s += *p++;
	return s == 0;
}

static int spx_begins(const UINT8 *p, UINTN n, const char *s)
{
	UINTN i = 0;
	while (s[i]) {
		if (i >= n || p[i] != (UINT8)s[i])
			return 0;
		i++;
	}
	return 1;
}

/* Parse SMBIOS structures for Type 1 System Information -> SKU Number (offset 0x19).
 * Returns 1 iff exact SKU "Surface_Pro_X_2010" is present; 0 otherwise (fail-safe to LTE). */
int spx_smbios_table_is_wifi_only(const UINT8 *p, UINTN bytes)
{
	UINTN off = 0, records = 0;
	while (off + 4 <= bytes && records++ < 8192) {
		UINT8 type = p[off];
		UINTN len = p[off + 1];
		UINTN end, s, idx;
		if (len < 4 || off + len > bytes)
			return 0;
		end = off + len;
		while (end + 1 < bytes && (p[end] || p[end + 1]))
			end++;
		if (end + 1 >= bytes)
			return 0;
		/* SMBIOS 2.4+ Type 1 has SKU Number string index at offset 0x19 (len >= 0x1a). */
		if (type == 1 && len >= 0x1a && p[off + 0x19]) {
			UINT8 target = p[off + 0x19];
			s = off + len;
			idx = 1;
			while (s < end && idx < target) {
				while (s < end && p[s])
					s++;
				s++;
				idx++;
			}
			if (idx == target && s < end) {
				UINTN rem = end - s;
				if (spx_begins(p + s, rem, "Surface_Pro_X_2010") &&
				    (rem == 18 || p[s + 18] == 0))
					return 1;
				return 0;
			}
		}
		if (type == 127)
			break;
		off = end + 2;
	}
	return 0;
}

static int spx_guid_eq(const EFI_GUID *a, const EFI_GUID *b)
{
	const UINT8 *pa = (const UINT8 *)a;
	const UINT8 *pb = (const UINT8 *)b;
	for (UINTN i = 0; i < sizeof(EFI_GUID); i++) {
		if (pa[i] != pb[i])
			return 0;
	}
	return 1;
}

BOOLEAN spx_is_wifi_only_sku(void)
{
	static int cached = -1;
	EFI_GUID g2 = {0xeb9d2d31, 0x2d88, 0x11d3, {0x9a, 0x16, 0x00, 0x90, 0x27, 0x3f, 0xc1, 0x4d}};
	EFI_GUID g3 = {0xf2fd1544, 0x9794, 0x4a2c, {0x99, 0x2e, 0xe5, 0xbb, 0xcf, 0x20, 0xe3, 0x94}};

	if (cached >= 0)
		return cached ? TRUE : FALSE;
	cached = 0;
	if (!ST)
		return FALSE;

	for (UINTN i = 0; i < ST->NumberOfTableEntries; i++) {
		EFI_CONFIGURATION_TABLE *t = &ST->ConfigurationTable[i];
		const UINT8 *p = t->VendorTable;
		UINT64 addr = 0;
		UINTN size = 0;

		if (!p)
			continue;
		if (spx_guid_eq(&t->VendorGuid, &g3) &&
		    spx_begins(p, 5, "_SM3_") && p[6] >= 24 && p[6] <= 32 &&
		    spx_sumok(p, p[6])) {
			size = (UINTN)spx_le(p + 12, 4);
			addr = spx_le(p + 16, 8);
		} else if (spx_guid_eq(&t->VendorGuid, &g2) &&
		           spx_begins(p, 4, "_SM_") && p[5] >= 31 && p[5] <= 32 &&
		           spx_sumok(p, p[5])) {
			size = (UINTN)spx_le(p + 22, 2);
			addr = spx_le(p + 24, 4);
		}
		if (!addr || size < 4 || size > 1048576)
			continue;
		if (spx_smbios_table_is_wifi_only((const UINT8 *)(UINTN)addr, size)) {
			cached = 1;
			break;
		}
	}
	return cached ? TRUE : FALSE;
}
'''

PUBLISH_REPLACEMENT = r'''/* Copy each node's diagnostic status independently; only completed nodes get
 * microsoft,el2-preboot-complete = 1. A failed optional peripheral DSP never
 * invalidates other completed DSPs or blocks Linux from booting to desktop. */
static EFI_STATUS spx_publish_one_node(void *dest, const char *path, const char *opt, BOOLEAN copy_fw_name)
{
	int src = fdt_path_offset(result_dtb, path);
	int dst = fdt_path_offset(dest, path);
	int len;
	const fdt32_t *done;
	const void *trace;
	fdt32_t trace_buf[6];

	if (src == -FDT_ERR_NOTFOUND && dst == -FDT_ERR_NOTFOUND)
		return EFI_SUCCESS;
	if (src < 0 || dst < 0 ||
	    !fdt_getprop(result_dtb, src, opt, NULL) ||
	    !fdt_getprop(dest, dst, opt, NULL))
		return EFI_INVALID_PARAMETER;
	done = fdt_getprop(dest, dst, "microsoft,el2-preboot-complete", &len);
	if (!done || len != 4 || fdt32_to_cpu(*done) > 1)
		return EFI_INVALID_PARAMETER;
	trace = fdt_getprop(dest, dst, "microsoft,el2-preboot-status", &len);
	if (!trace || len != sizeof(trace_buf))
		return EFI_INVALID_PARAMETER;
	trace = fdt_getprop(result_dtb, src, "microsoft,el2-preboot-status", &len);
	if (!trace || len != sizeof(trace_buf))
		return EFI_INVALID_PARAMETER;
	CopyMem(trace_buf, (void *)trace, sizeof(trace_buf));
	if (fdt_setprop_inplace(dest, dst, "microsoft,el2-preboot-status", trace_buf, sizeof(trace_buf)))
		return EFI_INVALID_PARAMETER;

	if (copy_fw_name) {
		int slen = 0, dlen = 0;
		const char *sfw = fdt_getprop(result_dtb, src, "firmware-name", &slen);
		const char *dfw = fdt_getprop(dest, dst, "firmware-name", &dlen);
		if (sfw && dfw && slen > 0 && slen == dlen) {
			if (fdt_setprop_inplace(dest, dst, "firmware-name", sfw, slen))
				return EFI_INVALID_PARAMETER;
		}
	}

	done = fdt_getprop(result_dtb, src, "microsoft,el2-preboot-complete", &len);
	if (!done || len != 4)
		return EFI_INVALID_PARAMETER;
	if (fdt32_to_cpu(*done) == 1) {
		if (fdt_setprop_inplace_u32(dest, dst, "microsoft,el2-preboot-complete", 1))
			return EFI_INVALID_PARAMETER;
	}
	return EFI_SUCCESS;
}

EFI_STATUS sq2_preboot_publish_results(void)
{
	static const char *paths[] = {
		"/soc@0/remoteproc@17300000", "/soc@0/remoteproc@8300000",
		"/soc@0/remoteproc@4080000", "/reserved-memory/memory@85500000",
	};
	const fdt64_t *address;
	void *dest;
	int len, i;

	if (!result_dtb)
		return EFI_NOT_READY;
	address = fdt_getprop(result_dtb, 0, "microsoft,el2-kernel-fdt", &len);
	if (!address || len != 8 || !fdt64_ld(address))
		return EFI_INVALID_PARAMETER;
	dest = (void *)(UINTN)fdt64_ld(address);
	if (dest == result_dtb || ((UINTN)dest & 7) || fdt_check_header(dest) ||
	    fdt_totalsize(dest) > 2 * 1024 * 1024 ||
	    fdt_node_check_compatible(dest, 0, "microsoft,surface-pro-x"))
		return EFI_INVALID_PARAMETER;

	for (i = 0; i < 4; i++) {
		const char *opt = i == 3 ? "microsoft,el2-preboot-rmtfs" : "microsoft,el2-preboot";
		BOOLEAN copy_fw = (i == 2) ? TRUE : FALSE;
		EFI_STATUS st = spx_publish_one_node(dest, paths[i], opt, copy_fw);
		if (EFI_ERROR(st))
			return st;
	}
	{
		EFI_STATUS status = spx_publish_one_node(dest, "/soc@0/remoteproc@2400000",
							 "microsoft,el2-preboot", FALSE);
		if (EFI_ERROR(status))
			return status;
	}
	{
		fdt64_t trace[3][4][5];
		unsigned row, op, word;
		for (row = 0; row < 3; row++)
			for (op = 0; op < 4; op++)
				for (word = 0; word < 5; word++)
					trace[row][op][word] = cpu_to_fdt64(sq2_pas_trace[row][op][word]);
		if (fdt_setprop_inplace(dest, 0, "microsoft,el2-pas-trace", trace, sizeof(trace)))
			return EFI_INVALID_PARAMETER;
	}
	if (EFI_ERROR(sq2_venus_publish(dest)))
		return EFI_INVALID_PARAMETER;
	WriteBackInvalidateDataCacheRange(dest, fdt_totalsize(dest));
	return EFI_SUCCESS;
}'''


def change(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"unexpected EFI source anchor ({label}): count={text.count(old)}")
    return text.replace(old, new, 1)


def prepare(source: Path, output: Path) -> None:
    shutil.copytree(source, output, ignore=shutil.ignore_patterns("out", ".git"))

    # 1. Add src/spx-sku.c and wire Makefile + header
    (output / "src/spx-sku.c").write_text(SPX_SKU_C, encoding="utf-8")

    makefile = (output / "Makefile").read_text(encoding="utf-8")
    makefile = change(
        makefile,
        "\tsrc/sq2-preboot-rmtfs.o \\\n",
        "\tsrc/sq2-preboot-rmtfs.o \\\n\tsrc/spx-sku.o \\\n",
        "Makefile spx-sku.o",
    )
    (output / "Makefile").write_text(makefile, encoding="utf-8")

    header = (output / "src/qebspil.h").read_text(encoding="utf-8")
    header = change(
        header,
        "EFI_STATUS sq2_preboot_publish_results(void);\n",
        "EFI_STATUS sq2_preboot_publish_results(void);\n"
        "BOOLEAN spx_is_wifi_only_sku(void);\n"
        "int spx_smbios_table_is_wifi_only(const UINT8 *p, UINTN bytes);\n",
        "qebspil.h spx_is_wifi_only_sku",
    )
    (output / "src/qebspil.h").write_text(header, encoding="utf-8")

    # 2. Override MPSS firmware & APQ 48 MiB reservation in src/dtb.c on Surface_Pro_X_2010
    dtb_c = (output / "src/dtb.c").read_text(encoding="utf-8")
    dtb_c = change(
        dtb_c,
        '\tfw_name = fdt_stringlist_get(ctx->dtb, node, "firmware-name", idx, NULL);\n'
        "\tif (!fw_name)\n"
        "\t\treturn EFI_INVALID_PARAMETER;\n",
        '\tfw_name = fdt_stringlist_get(ctx->dtb, node, "firmware-name", idx, NULL);\n'
        "\tif (!fw_name)\n"
        "\t\treturn EFI_INVALID_PARAMETER;\n"
        '\tif (idx == 0 && !fdt_node_check_compatible(ctx->dtb, node, "qcom,sc8180x-mpss-pas") &&\n'
        "\t    spx_is_wifi_only_sku()) {\n"
        f'\t\tstatic const char wifi_fw[] = "{SPX_WIFI_MPSS_FW}";\n'
        "\t\tfw_name = wifi_fw;\n"
        "\t\tfw->mem_size = 0x3000000ULL;\n"
        '\t\tfdt_setprop_inplace((void *)ctx->dtb, node, "firmware-name", wifi_fw, sizeof(wifi_fw));\n'
        '\t\tPrint(u"qebspil: Surface_Pro_X_2010 Wi-Fi SKU detected; MPSS=%a size=0x%x\\n",\n'
        "\t\t      fw_name, fw->mem_size);\n"
        "\t}\n",
        "dtb.c wifi mpss override",
    )
    (output / "src/dtb.c").write_text(dtb_c, encoding="utf-8")

    # 3. Non-blocking per-PAS loop in src/pil.c: record failure on that DSP and continue others
    pil_c = (output / "src/pil.c").read_text(encoding="utf-8")
    pil_c = change(
        pil_c,
        "\t\t\tsq2_preboot_note(loaded_pil[i].dtb, loaded_pil[i].dt_node,\n"
        "\t\t\t\t12, status, NULL);\n"
        "\t\t\t/* Preserve failure rather than hiding it behind another DSP. */\n"
        "\t\t\treturn status;\n",
        "\t\t\tsq2_preboot_note(loaded_pil[i].dtb, loaded_pil[i].dt_node,\n"
        "\t\t\t\t12, status, sq2_pas_result);\n"
        '\t\t\tPrint(u"qebspil: non-fatal PAS %u failure (%r); continuing remaining DSPs\\n",\n'
        "\t\t\t      loaded_pil[i].type->id[PIL_MAIN].full, status);\n",
        "pil.c non-blocking per-pas",
    )
    (output / "src/pil.c").write_text(pil_c, encoding="utf-8")

    # 4. Non-blocking EBS publish in src/main.c: never hard-reboot on peripheral RMTFS/PAS failure
    main_c = (output / "src/main.c").read_text(encoding="utf-8")
    main_c = change(
        main_c,
        "\tstatus = sq2_rmtfs_finish();\n"
        "\tif (EFI_ERROR(status)) {\n"
        '\t\tPrint(u"SQ2 preboot: RMTFS handoff failed: %r\\n", status);\n'
        '\t\tPrint(u"Preboot failed; rebooting to original default in 5 seconds.\\n");\n'
        "\t\tBS->Stall(5 * 1000 * 1000);\n"
        "\t\tRT->ResetSystem(EfiResetCold, status, 0, NULL);\n"
        "\t\treturn status;\n"
        "\t}\n",
        "\tstatus = sq2_rmtfs_finish();\n"
        "\tif (EFI_ERROR(status)) {\n"
        '\t\tPrint(u"SQ2 preboot: RMTFS handoff failed (%r); continuing non-blocking boot\\n", status);\n'
        "\t}\n",
        "main.c non-blocking rmtfs",
    )
    main_c = change(
        main_c,
        "\tif (!EFI_ERROR(status)) status = sq2_venus_finish();\n"
        "\tif (!EFI_ERROR(status)) {\n"
        "\t\tstatus = sq2_preboot_publish_results();\n"
        '\t\tPrint(u"SQ2 kernel DT handoff returned %r\\n", status);\n'
        "\t\tif (!EFI_ERROR(status)) return status;\n"
        "\t}\n\n"
        "\t/*\n"
        "\t * Wait a bit to let remoteprocs finish handover.\n"
        "\t * FIXME: Wait for the SMP2P signals instead\n"
        "\t */\n"
        '\tPrint(u"Preboot PAS failed; rebooting to original default in 5 seconds.\\n");\n'
        "\tBS->Stall(5 * 1000 * 1000);\n"
        "\tRT->ResetSystem(EfiResetCold, status, 0, NULL);\n"
        "\treturn status;\n",
        "\tif (EFI_ERROR(sq2_venus_finish()))\n"
        '\t\tPrint(u"SQ2 preboot: Venus metadata handoff warning; continuing\\n");\n'
        "\tstatus = sq2_preboot_publish_results();\n"
        '\tPrint(u"SQ2 kernel DT handoff returned %r\\n", status);\n'
        "\treturn EFI_SUCCESS;\n",
        "main.c always publish and return",
    )
    (output / "src/main.c").write_text(main_c, encoding="utf-8")

    # 5. Per-node non-blocking publish + MPSS firmware-name sync in src/sq2-preboot-rmtfs.c
    rmtfs_c = (output / "src/sq2-preboot-rmtfs.c").read_text(encoding="utf-8")
    slpi_marker = "/* Optional SLPI must publish success from EFI"
    pub_start = (
        rmtfs_c.index(slpi_marker)
        if slpi_marker in rmtfs_c
        else rmtfs_c.index("EFI_STATUS sq2_preboot_publish_results(void)")
    )
    rmtfs_c = rmtfs_c[:pub_start] + PUBLISH_REPLACEMENT + "\n"
    (output / "src/sq2-preboot-rmtfs.c").write_text(rmtfs_c, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
