# SQ1/SQ2 LTE: Product Path

This document supersedes older LTE instructions covering the Radio04 donor, single-unit serial gating, manual FSG porting, Java NetworkAgent, and experimental observers.

## Runtime Chain

1. `scripts/build.py` enables LTE by default, sharing the source and runtime bundle; the non-LTE Mesa fallback remains unchanged.
2. Before entering EL2, the default EFI router reads the local SMBIOS UUID. A valid `EFI/SPX/LTE/<uuid>.bin` cache is reused directly; if missing or corrupted, it locates and reads the local FSG via native SCM `GET_INFO` and a CRC-checked primary GPT, saving the private cache only on the boot medium without writing physical baseband NV. The format capacity limit is 2 MiB.
3. `lte-unit-seed` verifies the local cache source, length, and CRC, then atomically updates `/run/rmtfs/modem_fsg` in RAM while preserving original MPSS, FS1/FS2, and boot order.
4. IPA4.1/DPM/WDA/WDS/RMNET provide the IPv4 bearer; Radio AIDL (`sq2-radio`) is the sole controller, reading QMI UIM dual physical SIM slots (`QMI_UIM_GET_SLOTS_STATUS` `0x0047` / `QMI_UIM_SWITCH_SLOT` `0x0046` for physical Nano-SIM and embedded eSIM/eUICC), projecting the currently active slot (with its real ATR, EID, ICCID, and card state) onto Android's single `physicalSlotId=0` slot (`config_num_physical_slots=1`), and exposing logical-channel APDU transport (`0x0042` / `0x003B` / `0x003F`). Android manages subscriptions, network, APN, and mobile data; the AOSP APN table and pinned sources reside in `probe/lte/overlay/`, preserving existing user APN edits.
5. `spx-esim-cli` (`/bin/spx-esim-cli`) paired with **Settings -> Network & internet -> SIM & eSIM** (also reachable from **Advanced Settings -> SIM & eSIM**, and automatically hidden on Wi-Fi-only Model 2010) provides persistent Nano-SIM / eSIM slot switching (`/data/vendor/spx-advanced-control/sim_slot`) and GSMA SGP.22 eSIM profile management (chip info/EID, profile list, enable/disable/delete/nickname, ES9+ SM-DP+ download & installation, and notification delivery).

## Build Inputs and Limitations

- The UUID identifies the dynamic cache source and must not be distributed with images; CRC only detects corruption.
- Proprietary firmware, driver modules, and Binder link libraries must be supplied by the operator; missing required inputs fail the build.
- `ipa_sq2_lab.ko` is the current active driver name.
- LTE IPv4 data over physical Nano-SIM or built-in eSIM (single active slot) is supported; voice, SMS, IMS, 5G, and IPv6 are not supported.
