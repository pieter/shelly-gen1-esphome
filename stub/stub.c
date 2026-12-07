/*
 * The stub as it runs on the ESP8266: ROM flash functions, ROM UART printing, no
 * SDK. rboot's stage 2 copies our sections to RAM and jumps to _start.
 * ROM function addresses come from stub.ld.
 */
#include "core.h"

extern int ets_printf(const char *fmt, ...);
extern int SPIRead(u32 addr, void *dst, u32 len);
extern int SPIWrite(u32 addr, void *src, u32 len);
extern int SPIEraseSector(u32 sector);
extern void uart_div_modify(u32 uart_no, u32 divisor);

static u8 buf_a[SECTOR] __attribute__((aligned(4)));
static u8 buf_b[SECTOR] __attribute__((aligned(4)));

static int rom_read(void *ctx, u32 addr, void *dst, u32 len) {
  (void)ctx;
  return SPIRead(addr, dst, len);
}
static int rom_erase(void *ctx, u32 sector) {
  (void)ctx;
  return SPIEraseSector(sector);
}
static int rom_write(void *ctx, u32 addr, const void *src, u32 len) {
  (void)ctx;
  return SPIWrite(addr, (void *)src, len);
}
static void rom_log(void *ctx, const char *msg, u32 a, u32 b) {
  (void)ctx;
  ets_printf("[stub] %s: 0x%x 0x%x\r\n", msg, a, b);
}

/* Entry: the same stack top the SDK and eboot use, then straight into C. */
__asm__(
    ".section .entry,\"ax\",@progbits\n"
    ".align 4\n"
    ".global _start\n"
    "_start:\n"
    "  movi a1, 0x3ffffff0\n"
    "  movi a0, 0\n"
    "  call0 stub_main\n"
    "1: j 1b\n");

void stub_main(void) {
  /* After the stock updater's reset the APB clock is 80 MHz (measured on the rig). */
  uart_div_modify(0, 80000000u / 115200u);
  ets_printf("\r\n[stub] Shelly -> ESPHome stub, built " __DATE__ " " __TIME__ "\r\n");

  static const flash_ops ops = {rom_read, rom_erase, rom_write, rom_log, 0};
  stub_result r = stub_run(&ops, buf_a, buf_b);
  ets_printf("[stub] result: %s (%d)\r\n", stub_result_name(r), (int)r);

  if (r == STUB_RELOCATED || r == STUB_INSTALLED) {
    /*
     * Do not reset by writing the RTC software-reset bit: on the rig the chip then
     * failed to boot the new bootloader (only a hardware or watchdog reset worked).
     * The hardware watchdog resets the spinning stub after about 28 s.
     */
    ets_printf("[stub] done; waiting for the watchdog reset (about 30 s)\r\n");
  } else {
    ets_printf("[stub] nothing more to do; the watchdog will reset the board\r\n");
  }
  for (;;) {
    __asm__ volatile("nop");
  }
}
