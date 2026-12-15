# SQ1/SQ2 LTE: Product Path

This document supersedes older LTE instructions covering the Radio04 donor, single-unit serial gating, manual FSG porting, Java NetworkAgent, and experimental observers.

## Runtime Chain

1. `scripts/build.py` enables LTE by default, sharing the source and runtime bundle; the non-LTE Mesa fallback remains unchanged.
2. Before entering EL2, the default EFI router reads the local SMBIOS UUID. A valid `EFI/SPX/LTE/<uuid>.bin` cache is reused directly; if missing or corrupted, it locates and reads the local FSG via native SCM `GET_INFO` and a CRC-checked primary GPT, saving the private cache only on the boot medium without writing physical baseband NV. The format capacity limit is 2 MiB.
3. `lte-unit-seed` verifies the local cache source, length, and CRC, then atomically updates `/run/rmtfs/modem_fsg` in RAM while preserving original MPSS, FS1/FS2, and boot order.
4. IPA4.1/DPM/WDA/WDS/RMNET provide IPv4 connectivity. Radio AIDL (`sq2-radio`) exposes one logical modem, Android slot 0 and port 0, with logical-channel APDU transport. Never expose the QMI input number as the Android slot or advertise DSDS/MEP.
5. **Settings → Network & internet → SIM & eSIM** (also available in **Advanced Settings**) selects the hardware input: Nano-SIM 1 or embedded eUICC 2. Switching interrupts current mobile data and requires confirmation. Save the choice in `/data/vendor/spx-advanced-control/sim_slot` only after modem readback. An old eSIM preference must not displace an active inserted nano-SIM.
6. Select the eUICC and **Open Android eSIM manager**. `org.surface.euicc` (`SurfaceEuiccService`) is the sole profile manager. Android manages subscriptions via `EuiccManager`; the LPA uses `EuiccCardManager` for chip access. Neither Advanced Settings nor the root bridge processes activation codes or offers an alternate download path. No eSIM declaration without both the chip and the staged system LPA.

## Build Inputs and Limitations

- The UUID identifies the dynamic cache source and must not be distributed with images; CRC only detects corruption.
- Proprietary firmware, driver modules, and Binder link libraries must be supplied by the operator; missing required inputs fail the build.
- `ipa_sq2_lab.ko` is the current active driver name.
- LTE IPv4 data over physical Nano-SIM or built-in eSIM (single active slot) is supported; voice, SMS, IMS, 5G, and IPv6 are not supported.

- The native LPA and its privileged permission allowlist must be on the same system partition. Sideloading is not equivalent. HTTPS uses system certificate and hostname verification. Device detection does not establish profile activation or mobile data connectivity.
