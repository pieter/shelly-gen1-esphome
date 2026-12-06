/*
 * Linker script for the freestanding stub.
 *
 * rboot's stage 2 copies the image's sections to RAM and jumps to the entry
 * point, so everything here lives in RAM: code in IRAM (below rboot's own loader
 * at 0x4010FC00), data in DRAM. IRAM only allows 32-bit accesses, so read-only
 * data (format strings!) must be in DRAM, not next to the code.
 *
 * ROM function addresses are from rboot_rom.ld (Cesanta rboot fork).
 */
ENTRY(_start)

PROVIDE ( ets_delay_us   = 0x40002ecc );
PROVIDE ( ets_memcpy     = 0x400018b4 );
PROVIDE ( ets_memset     = 0x400018a4 );
PROVIDE ( ets_printf     = 0x400024cc );
PROVIDE ( SPIEraseSector = 0x40004a00 );
PROVIDE ( SPIRead        = 0x40004b1c );
PROVIDE ( SPIWrite       = 0x40004a4c );
PROVIDE ( uart_div_modify = 0x400039d8 );

MEMORY
{
  iram : org = 0x40100000, len = 0xF000
  dram : org = 0x3FFE8000, len = 0x14000
}

SECTIONS
{
  .text : ALIGN(4)
  {
    /* l32r can only reach literals that come before it. */
    *(.entry.literal)
    *(.entry)
    *(.literal .literal.*)
    *(.text .text.*)
  } > iram

  .rodata : ALIGN(4)
  {
    *(.rodata .rodata.* .rodata1)
  } > dram

  .data : ALIGN(4)
  {
    *(.data .data.*)
  } > dram

  .bss (NOLOAD) : ALIGN(4)
  {
    *(.bss .bss.* COMMON)
  } > dram
}
