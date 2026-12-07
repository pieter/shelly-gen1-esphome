/* Host test for the stub core, with a simulated NOR flash (writes can only clear bits). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../stub/core.h"

#define FLASH_BYTES (2u * 1024 * 1024)
static u8 flash[FLASH_BYTES];
static u32 erases, writes;
static int verbose;

static int s_read(void *c, u32 a, void *d, u32 n) { (void)c; if (a + n > FLASH_BYTES) return 1; memcpy(d, flash + a, n); return 0; }
static int s_erase(void *c, u32 s) { (void)c; if ((s + 1) * SECTOR > FLASH_BYTES) return 1; memset(flash + s * SECTOR, 0xFF, SECTOR); erases++; return 0; }
static int s_write(void *c, u32 a, const void *src, u32 n) {
  (void)c; if (a + n > FLASH_BYTES || (a & 3) || (n & 3) || ((size_t)src & 3)) return 1;
  for (u32 i = 0; i < n; i++) { flash[a + i] &= ((const u8 *)src)[i]; }
  writes++; return 0; }
static void s_log(void *c, const char *m, u32 a, u32 b) { (void)c; if (verbose) printf("    log: %s 0x%x 0x%x\n", m, a, b); }
static const flash_ops OPS = {s_read, s_erase, s_write, s_log, 0};

static u8 buf_a[SECTOR] __attribute__((aligned(4))), buf_b[SECTOR] __attribute__((aligned(4)));
static int failures;
#define CHECK(cond, msg) do { if (!(cond)) { printf("  FAIL: %s\n", msg); failures++; } else printf("  ok:   %s\n", msg); } while (0)

static u8 *load(const char *dir, const char *name, u32 *len) {
  char path[512]; snprintf(path, sizeof path, "%s/%s", dir, name);
  FILE *f = fopen(path, "rb"); if (!f) { perror(path); exit(2); }
  fseek(f, 0, SEEK_END); *len = (u32)ftell(f); rewind(f);
  u8 *b = malloc(*len); if (fread(b, 1, *len, f) != *len) exit(2); fclose(f); return b;
}

struct rboot_config { u8 magic, version, mode, current_rom, gpio_rom, count, previous_rom, is_first_boot, boot_attempts, fw_updated, pad[2]; u32 roms[4], roms_sizes[4], fs_addresses[4], fs_sizes[4], user_flags; };
#define CFG ((struct rboot_config *)(flash + CFG_ADDR))

/* Flash as the stock updater leaves it after landing the package in slot `cur`. */
static void setup(const u8 *slot, u32 slot_len, int cur) {
  memset(flash, 0xFF, sizeof flash);
  memset(flash, 0xAB, 2320);                       /* "old bootloader" */
  struct rboot_config c; memset(&c, 0, sizeof c);
  c.magic = 0xE1; c.version = 1; c.count = 2; c.current_rom = (u8)cur; c.previous_rom = (u8)(1 - cur);
  c.is_first_boot = 1; c.fw_updated = 1;
  c.roms[0] = 0x8000; c.roms[1] = 0x108000; c.roms_sizes[0] = c.roms_sizes[1] = 0xB2FF0;
  c.fs_addresses[0] = 0xBB000; c.fs_addresses[1] = 0x1BB000; c.fs_sizes[0] = c.fs_sizes[1] = 0x40000;
  memcpy(flash + CFG_ADDR, &c, sizeof c);
  memcpy(flash + c.roms[cur], slot, slot_len);
  memset(flash + c.roms[1 - cur], 0x5A, 4096);     /* the other slot holds "old stock" */
  erases = writes = 0;
}

static void scenario_install(const char *dir, const char *tag, const char *slotf, const char *payf) {
  u32 sl, pl; u8 *slot = load(dir, slotf, &sl), *pay = load(dir, payf, &pl);
  printf("[%s] landed in slot 1 -> install directly (payload %u bytes)\n", tag, pl);
  setup(slot, sl, 1);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_INSTALLED, "result is INSTALLED");
  CHECK(memcmp(flash, pay, pl) == 0, "flash [0, N) equals the payload (incl. new bootloader + app sectors)");
  u32 end = (pl + SECTOR - 1) & ~(SECTOR - 1); int pad_ok = 1; for (u32 i = pl; i < end; i++) if (flash[i] != 0xFF) pad_ok = 0;
  CHECK(pad_ok, "tail of the last sector is padded with 0xFF");
  CHECK(memcmp(flash + 0x108000, slot, sl) == 0, "slot 1 (stub + payload) untouched");
  free(slot); free(pay);
}

static void scenario_relocate(const char *dir, const char *tag, const char *slotf, const char *payf) {
  u32 sl, pl; u8 *slot = load(dir, slotf, &sl), *pay = load(dir, payf, &pl);
  printf("[%s] landed in slot 0 -> relocate to slot 1, then install\n", tag);
  setup(slot, sl, 0);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_RELOCATED, "first run: RELOCATED");
  CHECK(memcmp(flash + 0x108000, slot, sl) == 0, "slot 1 now holds a byte-identical copy of stub + payload");
  CHECK(CFG->current_rom == 1 && CFG->previous_rom == 0 && CFG->is_first_boot == 1 && CFG->boot_attempts == 0 && CFG->fw_updated == 1,
        "boot config: current=1 previous=0 first_boot=1 attempts=0 fw_updated=1");
  CHECK(flash[0] == 0xAB && flash[0x1000] == 0xE1, "old bootloader and config sector untouched so far");
  r = stub_run(&OPS, buf_a, buf_b);        /* the next boot runs the stub from slot 1 */
  CHECK(r == STUB_INSTALLED, "second run (from slot 1): INSTALLED");
  CHECK(memcmp(flash, pay, pl) == 0, "flash [0, N) equals the payload");
  free(slot); free(pay);
}

static void scenario_tamper(const char *dir) {
  u32 sl, pl; u8 *slot = load(dir, "slot_even.bin", &sl), *pay = load(dir, "payload_even.bin", &pl);
  printf("[tamper] one payload byte flipped\n");
  setup(slot, sl, 1); flash[0x108000 + BLOB_OFF + BLOB_HDR + 5000] ^= 0x01;
  static u8 snap[FLASH_BYTES]; memcpy(snap, flash, sizeof flash);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_ERR_HASH, "result is ERR_HASH");
  CHECK(memcmp(snap, flash, sizeof flash) == 0 && erases == 0 && writes == 0, "nothing was erased or written");
  free(slot); free(pay);
}

static void scenario_dry(const char *dir, int cur) {
  u32 sl, pl; u8 *slot = load(dir, "slot_even_dry.bin", &sl), *pay = load(dir, "payload_even.bin", &pl);
  printf("[dry-run] landed in slot %d\n", cur);
  setup(slot, sl, cur); static u8 snap[FLASH_BYTES]; memcpy(snap, flash, sizeof flash);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_DRY_RUN, "result is DRY_RUN");
  CHECK(memcmp(snap, flash, sizeof flash) == 0 && erases == 0 && writes == 0, "nothing was erased or written");
  free(slot); free(pay);
}

static void scenario_bad_config(const char *dir) {
  u32 sl, pl; u8 *slot = load(dir, "slot_even.bin", &sl), *pay = load(dir, "payload_even.bin", &pl);
  printf("[bad config] blank boot config sector\n");
  setup(slot, sl, 1); memset(flash + CFG_ADDR, 0xFF, SECTOR);
  CHECK(stub_run(&OPS, buf_a, buf_b) == STUB_ERR_CONFIG, "result is ERR_CONFIG");
  free(slot); free(pay);
}

int main(int argc, char **argv) {
  if (argc < 2) { fprintf(stderr, "usage: %s <fixture dir> [-v]\n", argv[0]); return 2; }
  verbose = argc > 2;
  scenario_install(argv[1], "install even", "slot_even.bin", "payload_even.bin");
  scenario_install(argv[1], "install odd size", "slot_odd.bin", "payload_odd.bin");
  scenario_relocate(argv[1], "relocate even", "slot_even.bin", "payload_even.bin");
  scenario_relocate(argv[1], "relocate odd size", "slot_odd.bin", "payload_odd.bin");
  scenario_tamper(argv[1]);
  scenario_dry(argv[1], 1);
  scenario_dry(argv[1], 0);
  scenario_bad_config(argv[1]);
  printf("\n%s (%d failure%s)\n", failures ? "FAILED" : "ALL PASSED", failures, failures == 1 ? "" : "s");
  return failures ? 1 : 0;
}
