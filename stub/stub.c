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

/* Hardware watchdog registers (as in the Arduino core: 0x900 bit 0 enables, writing 0x73 to 0x914 feeds). */
#define WDT_CTL (*(volatile u32 *)0x60000900)
#define WDT_REG1 (*(volatile u32 *)0x60000904)
#define WDT_OP (*(volatile u32 *)0x60000908)
#define WDT_OP_ND (*(volatile u32 *)0x6000090C)
#define WDT_FEED (*(volatile u32 *)0x60000914)
static void feed(void) { WDT_FEED = 0x73; }

static u8 buf_a[SECTOR] __attribute__((aligned(4)));
static u8 buf_b[SECTOR] __attribute__((aligned(4)));

static int rom_read(void *ctx, u32 addr, void *dst, u32 len) {
  (void)ctx;
  feed();
  return SPIRead(addr, dst, len);
}
static int rom_erase(void *ctx, u32 sector) {
  (void)ctx;
  feed();
  return SPIEraseSector(sector);
}
static int rom_write(void *ctx, u32 addr, const void *src, u32 len) {
  (void)ctx;
  feed();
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

/* A fixed string, not __DATE__/__TIME__: the same sources must build to the same bytes, so anyone can
   rebuild the stub and compare it with the published one. Bump it when the stub's behaviour changes. */
#define STUB_VERSION "1.0"

void stub_main(void) {
  /* After the stock updater's reset the APB clock is 80 MHz (measured on the rig). */
  uart_div_modify(0, 80000000u / 115200u);
  ets_printf("\r\n[stub] Shelly -> ESPHome stub " STUB_VERSION "\r\n");
  ets_printf("[stub] watchdog registers: ctl 0x%x reg1 0x%x op 0x%x op_nd 0x%x\r\n", WDT_CTL, WDT_REG1, WDT_OP, WDT_OP_ND);

  static const flash_ops ops = {rom_read, rom_erase, rom_write, rom_log, 0};
  stub_result r = stub_run(&ops, buf_a, buf_b);
  ets_printf("[stub] result: %s (%d)\r\n", stub_result_name(r), (int)r);

  if (r == STUB_INSTALLED) {
    /*
     * Reset through the hardware watchdog: stop feeding it and shrink its timing registers
     * so it bites within a moment instead of after 8 to 28 s. (An RTC software reset
     * left the chip unable to boot the new bootloader on the rig; a watchdog reset boots
     * fine. The watchdog is armed when we start, in both flows we run in.)
     */
    ets_printf("[stub] done; resetting through the watchdog\r\n");
    for (volatile u32 i = 0; i < 3000000; i++) { /* let the UART drain */
    }
    WDT_CTL |= 1;
    WDT_REG1 = 1;
    WDT_OP = 1;
    WDT_OP_ND = 1;
    feed();
  } else {
    ets_printf("[stub] nothing more to do; the watchdog will reset the board\r\n");
  }
  for (;;) {
    __asm__ volatile("nop");
  }
}
