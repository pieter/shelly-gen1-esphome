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
static u32 cfg_addr = CFG_ADDR_A;

/* Flash as the stock updater leaves it after landing the package in slot `cur`. */
static void setup(const u8 *slot, u32 slot_len, int cur) {
  memset(flash, 0xFF, sizeof flash);
  memset(flash, 0xAB, 2320);                       /* "old bootloader" */
  struct rboot_config c; memset(&c, 0, sizeof c);
  c.magic = 0xE1; c.version = 1; c.count = 2; c.current_rom = (u8)cur; c.previous_rom = (u8)(1 - cur);
  c.is_first_boot = 1; c.fw_updated = 1;
  c.roms[0] = 0x8000; c.roms[1] = 0x108000; c.roms_sizes[0] = c.roms_sizes[1] = 0xB2FF0;
  c.fs_addresses[0] = 0xBB000; c.fs_addresses[1] = 0x1BB000; c.fs_sizes[0] = c.fs_sizes[1] = 0x40000;
  memcpy(flash + cfg_addr, &c, sizeof c);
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

static void scenario_stage(const char *dir, const char *tag, const char *slotf, const char *payf) {
  u32 sl, pl; u8 *slot = load(dir, slotf, &sl), *pay = load(dir, payf, &pl);
  printf("[%s] landed in slot 0 -> stage the payload in slot 1, install in the same boot\n", tag);
  setup(slot, sl, 0);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_INSTALLED, "result is INSTALLED after a single run");
  CHECK(memcmp(flash + 0x108000, pay, pl) == 0, "slot 1 holds a verified copy of the payload (the staging area)");
  CHECK(memcmp(flash, pay, pl) == 0, "flash [0, N) equals the payload");
  u32 end = (pl + SECTOR - 1) & ~(SECTOR - 1); int pad_ok = 1; for (u32 i = pl; i < end; i++) if (flash[i] != 0xFF) pad_ok = 0;
  CHECK(pad_ok, "tail of the last sector is padded with 0xFF");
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
  setup(slot, sl, 1); memset(flash + cfg_addr, 0xFF, SECTOR);
  CHECK(stub_run(&OPS, buf_a, buf_b) == STUB_ERR_CONFIG, "result is ERR_CONFIG");
  free(slot); free(pay);
}


static void scenario_cfg7000(const char *dir, int cur) {
  u32 sl, pl; u8 *slot = load(dir, "slot_even.bin", &sl), *pay = load(dir, "payload_even.bin", &pl);
  printf("[boot config at 0x7000] landed in slot %d\n", cur);
  cfg_addr = CFG_ADDR_B; setup(slot, sl, cur);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  cfg_addr = CFG_ADDR_A;
  CHECK(r == STUB_INSTALLED, "result is INSTALLED");
  CHECK(memcmp(flash, pay, pl) == 0, "flash [0, N) equals the payload (the config sector at 0x7000 is overwritten too)");
  free(slot); free(pay);
}

/* ---- restore path: no rboot config, eboot loaded us from flash 0x1000, segmented payload ---- */
static void setup_restore(const u8 *img, u32 len) {
  memset(flash, 0xFF, sizeof flash);
  memset(flash, 0xAB, SECTOR);                     /* "eboot" in sector 0 */
  memcpy(flash, img, 1);                           /* image byte 0 is 0xE9 */
  memcpy(flash + 0x1000, img + 0x1000, len - 0x1000); /* stub, blob, payload as eboot copied them */
  memset(flash + 0xBB000, 0x5A, 0x40000);          /* old filesystem area, to be replaced */
  erases = writes = 0;
}

static int in_seg(const u8 *pay, u32 a) {
  const u32 *t = (const u32 *)pay;
  for (u32 i = 0; i < t[0]; i++) if (a >= t[2 + 2 * i] && a < t[2 + 2 * i] + t[3 + 2 * i]) return 1;
  return 0;
}

static void scenario_restore(const char *dir) {
  u32 il, pl; u8 *img = load(dir, "restore_image.bin", &il), *pay = load(dir, "restore_payload.bin", &pl);
  printf("[restore] segmented payload, standalone, staged at 0x100000\n");
  setup_restore(img, il);
  static u8 snap[FLASH_BYTES]; memcpy(snap, flash, sizeof flash);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == STUB_INSTALLED, "result is INSTALLED");
  const u32 *t = (const u32 *)pay; int segs_ok = 1;
  for (u32 i = 0, off = 0; i < t[0]; i++) {
    u32 d = t[2 + 2 * i], n = t[3 + 2 * i];
    if (memcmp(flash + d, pay + SECTOR + off, n) != 0) segs_ok = 0;
    off += n;
  }
  CHECK(segs_ok, "every segment landed at its flash address");
  CHECK(memcmp(flash + 0x100000, pay, pl) == 0, "a verified copy of the payload sits in the staging area");
  int gaps_ok = 1;
  for (u32 a = 0; a < 0x200000; a++) {
    if (in_seg(pay, a) || (a >= 0x100000 && a < 0x100000 + pl)) continue;
    if (flash[a] != snap[a]) { gaps_ok = 0; break; }
  }
  CHECK(gaps_ok, "flash outside the segments and the staging area is unchanged");
  free(img); free(pay);
}

static void scenario_restore_fail(const char *dir, const char *name, stub_result want, const char *what) {
  char f[64]; snprintf(f, sizeof f, "%s_image.bin", name);
  u32 il; u8 *img = load(dir, f, &il);
  printf("[%s] %s\n", name, what);
  setup_restore(img, il);
  static u8 snap[FLASH_BYTES]; memcpy(snap, flash, sizeof flash);
  stub_result r = stub_run(&OPS, buf_a, buf_b);
  CHECK(r == want, stub_result_name(want));
  CHECK(memcmp(snap, flash, sizeof flash) == 0 && erases == 0 && writes == 0, "nothing was erased or written");
  free(img);
}

int main(int argc, char **argv) {
  if (argc < 2) { fprintf(stderr, "usage: %s <fixture dir> [-v]\n", argv[0]); return 2; }
  verbose = argc > 2;
  scenario_install(argv[1], "install even", "slot_even.bin", "payload_even.bin");
  scenario_install(argv[1], "install odd size", "slot_odd.bin", "payload_odd.bin");
  scenario_stage(argv[1], "stage even", "slot_even.bin", "payload_even.bin");
  scenario_stage(argv[1], "stage odd size", "slot_odd.bin", "payload_odd.bin");
  scenario_tamper(argv[1]);
  scenario_dry(argv[1], 1);
  scenario_dry(argv[1], 0);
  scenario_bad_config(argv[1]);
  scenario_cfg7000(argv[1], 1);
  scenario_cfg7000(argv[1], 0);
  scenario_restore(argv[1]);
  scenario_restore_fail(argv[1], "restore_dry", STUB_DRY_RUN, "dry run");
  scenario_restore_fail(argv[1], "restore_badstage", STUB_ERR_LAYOUT, "staging area overlaps a destination");
  scenario_restore_fail(argv[1], "restore_nostage", STUB_ERR_LAYOUT, "staging needed but no address given");
  scenario_restore_fail(argv[1], "restore_overlap", STUB_ERR_PAYLOAD, "overlapping segments");
  scenario_restore_fail(argv[1], "restore_noboot", STUB_ERR_PAYLOAD, "no bootloader image at flash 0");
  printf("\n%s (%d failure%s)\n", failures ? "FAILED" : "ALL PASSED", failures, failures == 1 ? "" : "s");
  return failures ? 1 : 0;
}
