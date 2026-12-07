# Fixed `sbl_ospi` for the SK-AM64B

`sbl_ospi.release.hs_fs.tiimage` in this directory is the SBL that
`../flash_ospi.cfg` writes to OSPI offset 0x0. It is TI's own
`examples/drivers/boot/sbl_ospi/am64x-sk/r5fss0-0_nortos` from
**MCU+ SDK 11.01.00.17**, rebuilt with one fix. The SDK's prebuilt
`tools/boot/sbl_prebuilt/am64x-sk/sbl_ospi.*.hs_fs.tiimage` do **not** boot a
signed appimage on this board.

## Symptom

In OSPI boot mode the console (115200) shows only

```text
DMSC Firmware Version 11.0.7--v11.00.07 (Fancy Rat)
DMSC Firmware revision 0xb
DMSC ABI revision 4.0
```

and then nothing: no `[BOOTLOADER PROFILE]`, no `Some tests have failed`, no
application banner. The same appimage boots fine through `sbl_uart`, because
UART boot hands the bootloader a memory buffer and never takes the failing
path. Both the release and the debug prebuilt SBL behave the same.

## Root cause

1. The SysConfig template
   `source/sysconfig/drivers/.meta/bootloader/templates/bootloader_config.c.xdt`
   emits `BOOTLOADER_SCRATCH_MEM_ENABLE` for every am64x bootloader instance,
   and `bootloader_soc.h` defines `BOOTLOADER_SCRATCH_MEM_SUPPORT`.
2. On an HS-FS device with a signed appimage,
   `Bootloader_verifyMulticoreImage()` authenticates the image through TIFS
   and then switches the boot media from flash to memory at
   `scratchMemPtr + certLen`.
3. The **am64x-evm** example sets `bootConfig->scratchMemPtr = gAppimage`, an
   8 MiB buffer in a DDR region at `0x82000000`. The **am64x-sk** example does
   not, so `scratchMemPtr` stays `NULL`. The SBL then parses the multicore
   header from address `0x676` and hangs.

An instrumented build confirmed the sequence on the board: flash read, DAC
enable, certificate length 1654, message length 239256 and TIFS
authentication (status 0, 5 ms) all succeed, and the output stops inside
`Bootloader_parseMultiCoreAppImage()`.

## Fix

Port the evm example's buffer to the sk example:

- `main.c`: declare `uint8_t gAppimage[0x800000]` in section `.app` and set
  `cfg->scratchMemPtr = gAppimage;` right after `Bootloader_open()`.
- `example.syscfg`: add memory region `APPIMAGE` (`CUSTOM_ALL`, `0x82000000`,
  `0x800000`) and a `NOLOAD` section placing `.bss.app` in it.

`sbl_ospi_am64x-sk_scratch_fix.patch` is the unified diff against the SDK
sources. `patch_sbl_scratch_fix.py` applies the same change and keeps the
originals as `*.orig`.

The buffer does not overlap the A53 image, which lives in
`0x80000000`–`0x82000000`.

## Rebuilding

```sh
python patch_sbl_scratch_fix.py <MCU_PLUS_SDK_PATH>
cd <MCU_PLUS_SDK_PATH>/examples/drivers/boot/sbl_ospi/am64x-sk/r5fss0-0_nortos/ti-arm-clang
gmake TOOLS_PATH=... CCS_PATH=... SYSCFG_PATH=... SYSCFG_NODE=... CGT_TI_ARM_CLANG_PATH=...
cp sbl_ospi.release.hs_fs.tiimage <repo>/am64x/a53/sbl/
```

On this machine the overrides are `TOOLS_PATH=D:/ti`,
`CCS_PATH=D:/ti/ccs2030/ccs`,
`SYSCFG_PATH=D:/ti/ccs2030/ccs/utils/sysconfig_1.25.0`,
`SYSCFG_NODE=D:/ti/ccs2030/ccs/tools/node/node.exe` and
`CGT_TI_ARM_CLANG_PATH=D:/ti/ccs2030/ccs/tools/compiler/ti-cgt-armllvm_4.0.3.LTS`,
with `openssl` on `PATH` for signing.

The build also copies its output over
`tools/boot/sbl_prebuilt/am64x-sk/sbl_ospi.release.hs_fs.tiimage`, so after a
rebuild the SDK's "prebuilt" release SBL is the fixed one.

In `example.syscfg` the region's `$name` must be assigned **after** its
`type`. In the other order SysConfig renames the region `CUSTOM_ALL_X` and
the link fails with `memory range not found: APPIMAGE`.

## Verified

2026-09-15 on an SK-AM64B (HS-FS): flashed with `../flash_ospi.cfg`, booted in
OSPI mode without a PC-side loader, and recorded
`../captures/2026-09-15_ospiboot_scale2_aff0_120s.log`. All drop counters are
zero, 120 drop reports were seen and the rate check reads +0.00 %.
