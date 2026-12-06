/*
 * Spike 1: hello-world stub.
 *
 * Purpose: find out, on real hardware, whether the stock updater accepts our
 * package, whether rboot validates and starts our image, what the boot config
 * looks like when we run, and whether rboot's first-boot fallback returns to the
 * stock firmware when we never confirm. Nothing here writes to flash.
 *
 * Freestanding: ROM functions only (addresses in stub.ld), no SDK, no libc.
 */
typedef unsigned char u8;
typedef unsigned int u32;

extern int ets_printf(const char *fmt, ...);
extern int SPIRead(u32 addr, void *dst, u32 len);
extern void uart_div_modify(u32 uart_no, u32 divisor);

#define CFG_ADDR 0x1000u  /* rboot config sector (BOOT_CONFIG_ADDR) */
#define BLOB_OFF 0x4000u  /* the packager puts the payload header here */

/* Layout of rboot_config, from rboot.h (Cesanta fork, no BOOT_CONFIG_CHKSUM). */
struct rboot_config {
  u8 magic, version, mode, current_rom, gpio_rom, count, previous_rom;
  u8 is_first_boot, boot_attempts, fw_updated, padding[2];
  u32 roms[4];
  u32 roms_sizes[4];
  u32 fs_addresses[4];
  u32 fs_sizes[4];
  u32 user_flags;
};

static u8 sector[4096] __attribute__((aligned(4)));
static u8 blob[64] __attribute__((aligned(4)));

/* Entry: same stack top the SDK and eboot use, then straight into C. */
__asm__(
    ".section .entry,\"ax\",@progbits\n"
    ".align 4\n"
    ".global _start\n"
    "_start:\n"
    "  movi a1, 0x3ffffff0\n"
    "  movi a0, 0\n"
    "  call0 stub_main\n"
    "1: j 1b\n");

static void report(const char *tag) {
  ets_printf("\r\n[stub %s] hello from the stub (built " __DATE__ " " __TIME__ ")\r\n", tag);

  SPIRead(CFG_ADDR, sector, sizeof(sector));
  const struct rboot_config *c = (const struct rboot_config *)sector;
  ets_printf("[stub %s] boot config: magic=0x%x version=%d count=%d current=%d previous=%d\r\n", tag,
             c->magic, c->version, c->count, c->current_rom, c->previous_rom);
  ets_printf("[stub %s]   first_boot=%d attempts=%d fw_updated=%d mode=%d\r\n", tag,
             c->is_first_boot, c->boot_attempts, c->fw_updated, c->mode);
  ets_printf("[stub %s] roms: 0x%x 0x%x sizes: 0x%x 0x%x fs: 0x%x 0x%x\r\n", tag, c->roms[0],
             c->roms[1], c->roms_sizes[0], c->roms_sizes[1], c->fs_addresses[0], c->fs_addresses[1]);

  for (u32 i = 0; i < c->count && i < 4; i++) {
    SPIRead(c->roms[i] + BLOB_OFF, blob, sizeof(blob));
    int ours = blob[0] == 'S' && blob[1] == 'H' && blob[2] == 'F' && blob[3] == 'E' &&
               blob[4] == 'B' && blob[5] == 'L' && blob[6] == 'O' && blob[7] == 'B';
    u32 version = *(u32 *)(blob + 8), size = *(u32 *)(blob + 12);
    if (ours) {
      ets_printf("[stub %s] slot %d (0x%x): OUR BLOB, version %d, payload %d bytes\r\n", tag, (int)i,
                 c->roms[i], version, size);
    } else {
      ets_printf("[stub %s] slot %d (0x%x): no blob\r\n", tag, (int)i, c->roms[i]);
    }
  }
}

void stub_main(void) {
  /*
   * After a soft reset rboot may have picked the wrong UART divider (its
   * 80 MHz / 52 MHz guess), so the text can come out at the wrong speed. Print
   * everything once per candidate divider; one of the two is readable.
   */
  uart_div_modify(0, 80000000u / 115200u);
  report("apb80");
  uart_div_modify(0, 52000000u / 115200u);
  report("apb52");

  ets_printf("[stub] spinning now; the watchdog should reset the board\r\n");
  for (;;) {
    __asm__ volatile("nop");
  }
}
