"""Port the am64x-evm sbl_ospi scratch buffer to TI's am64x-sk sbl_ospi example.

TI's am64x-sk sbl_ospi (MCU+ SDK 11.01.00.17) never sets scratchMemPtr, while
the SysConfig template forces enableScratchMem on for every am64x bootloader
instance. After a signed appimage is authenticated the bootloader therefore
switches its boot media to NULL + certLen and hangs silently. The am64x-evm
variant of the same example carries the buffer; this mirrors it.

Usage:
    python patch_sbl_scratch_fix.py <MCU_PLUS_SDK_PATH>

Then rebuild the example (see README.md next to this script). Idempotent:
originals are kept as main.c.orig / example.syscfg.orig and the patch is
always applied to those.
"""
import pathlib
import shutil
import sys


def keep_original(path: pathlib.Path) -> pathlib.Path:
    backup = path.with_suffix(path.suffix + ".orig")
    if not backup.exists():
        shutil.copyfile(path, backup)
    return backup


def replace_once(text: str, old: str, new: str, where: str) -> str:
    if text.count(old) != 1:
        sys.exit(f"anchor not found exactly once in {where}: {old!r}")
    return text.replace(old, new, 1)


def patch_main(base: pathlib.Path) -> None:
    main_c = base / "main.c"
    orig = keep_original(main_c).read_text(encoding="utf-8")
    if "scratchMemPtr" in orig:
        sys.exit("main.c.orig already contains the fix; nothing to do")

    decl_anchor = "#define FLASH_RESET_USEC (100U)\n"
    decl_new = decl_anchor + """
/* This buffer needs to be defined for OSPI boot in case of HS device for
 * image decryption and authentication
 * The size of the buffer should be large enough to accomodate the appimage
 * (same as the am64x-evm sbl_ospi; the am64x-sk example shipped without it)
 */
uint8_t gAppimage[0x800000] __attribute__ ((section (".app"), aligned (4096)));
"""
    set_anchor = "            Bootloader_Config *cfg = (Bootloader_Config *)bootHandle;\n"
    set_new = set_anchor + "            cfg->scratchMemPtr = gAppimage;\n"

    src = replace_once(orig, decl_anchor, decl_new, "main.c")
    src = replace_once(src, set_anchor, set_new, "main.c")
    main_c.write_text(src, encoding="utf-8", newline="\n")


def patch_syscfg(base: pathlib.Path) -> None:
    syscfg = base / "example.syscfg"
    text = keep_original(syscfg).read_text(encoding="utf-8")
    if "APPIMAGE" in text:
        sys.exit("example.syscfg.orig already contains the fix; nothing to do")

    # $name must be assigned AFTER type, or SysConfig renames the region.
    edits = [
        ("const section4        = section.addInstance();\n",
         "const section4        = section.addInstance();\n"
         "const section5        = section.addInstance();\n"),
        ("region1.memory_region.create(6);\n",
         "region1.memory_region.create(7);\n"),
        ("region1.memory_region[5].manualStartAddress = 0x70070000;\n",
         "region1.memory_region[5].manualStartAddress = 0x70070000;\n"
         "region1.memory_region[6].size               = 0x800000;\n"
         "region1.memory_region[6].type               = \"CUSTOM_ALL\";\n"
         "region1.memory_region[6].auto               = false;\n"
         "region1.memory_region[6].manualStartAddress = 0x82000000;\n"
         "region1.memory_region[6].$name              = \"APPIMAGE\";\n"),
        ("section4.output_section[4].input_section[0].$name = \". = . + __UNDEFINED_STACK_SIZE;\";\n",
         "section4.output_section[4].input_section[0].$name = \". = . + __UNDEFINED_STACK_SIZE;\";\n"
         "\n"
         "section5.$name                        = \"DDR\";\n"
         "section5.type                         = \"NOLOAD\";\n"
         "section5.load_memory                  = \"APPIMAGE\";\n"
         "section5.group                        = false;\n"
         "section5.output_section.create(1);\n"
         "section5.output_section[0].$name      = \".bss.app\";\n"
         "section5.output_section[0].alignment  = 0;\n"
         "section5.output_section[0].macro_name = \"BSSAPP_SECTION\";\n"),
    ]
    for old, new in edits:
        text = replace_once(text, old, new, "example.syscfg")
    syscfg.write_text(text, encoding="utf-8", newline="\n")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sdk = pathlib.Path(sys.argv[1])
    base = sdk / "examples/drivers/boot/sbl_ospi/am64x-sk/r5fss0-0_nortos"
    if not (base / "main.c").exists():
        sys.exit(f"not an MCU+ SDK tree: {base}")
    patch_main(base)
    patch_syscfg(base)
    print(f"patched {base / 'main.c'} and {base / 'example.syscfg'}")


if __name__ == "__main__":
    main()
