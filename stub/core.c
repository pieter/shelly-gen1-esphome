/* Portable core of the stub; see core.h. Freestanding: no libc. */
#include "core.h"

/* rboot_config, from rboot.h (Cesanta fork, no BOOT_CONFIG_CHKSUM). */
struct rboot_config {
  u8 magic, version, mode, current_rom, gpio_rom, count, previous_rom;
  u8 is_first_boot, boot_attempts, fw_updated, padding[2];
  u32 roms[MAX_ROMS];
  u32 roms_sizes[MAX_ROMS];
  u32 fs_addresses[MAX_ROMS];
  u32 fs_sizes[MAX_ROMS];
  u32 user_flags;
};

static const u8 BLOB_MAGIC[8] = {'S', 'H', 'F', 'E', 'B', 'L', 'O', 'B'};

static u32 round_up(u32 x) { return (x + SECTOR - 1) & ~(SECTOR - 1); }

/* SHA-256 of len bytes of flash at addr (addr 4-byte aligned), using buf as scratch. */
static int flash_sha256(const flash_ops *f, u32 addr, u32 len, u8 *buf, u8 out[32]) {
  sha256_ctx c;
  sha256_init(&c);
  while (len > 0) {
    u32 n = len < SECTOR ? len : SECTOR;
    if (f->read(f->ctx, addr, buf, (n + 3) & ~3u)) return -1;
    sha256_update(&c, buf, n);
    addr += n;
    len -= n;
  }
  sha256_final(&c, out);
  return 0;
}

static int same32(const u8 *a, const u8 *b) {
  for (int i = 0; i < 32; i++) {
    if (a[i] != b[i]) return 0;
  }
  return 1;
}

static int write_sector(const flash_ops *f, u32 sector, const u8 *data) {
  return f->erase(f->ctx, sector) || f->write(f->ctx, sector * SECTOR, data, SECTOR);
}

stub_result stub_run(const flash_ops *f, u8 *buf_a, u8 *buf_b) {
  struct rboot_config *cfg = (struct rboot_config *)buf_a; /* buf_a holds the config until relocation is done */

  if (f->read(f->ctx, CFG_ADDR, buf_a, SECTOR)) return STUB_ERR_FLASH;
  if (cfg->magic != 0xE1 || cfg->count < 2 || cfg->count > MAX_ROMS || cfg->current_rom >= cfg->count) {
    f->log(f->ctx, "bad boot config", cfg->magic, cfg->count);
    return STUB_ERR_CONFIG;
  }
  u32 cur = cfg->current_rom;
  u32 base = cfg->roms[cur];
  f->log(f->ctx, "running from slot / flash address", cur, base);

  /* Payload header. */
  u8 expect[32] __attribute__((aligned(4)));
  if (f->read(f->ctx, base + BLOB_OFF, buf_b, 64)) return STUB_ERR_FLASH;
  for (int i = 0; i < 8; i++) {
    if (buf_b[i] != BLOB_MAGIC[i]) {
      f->log(f->ctx, "no payload header in this slot", base + BLOB_OFF, 0);
      return STUB_ERR_BLOB;
    }
  }
  u32 vf = *(u32 *)(buf_b + 8);
  u32 size = *(u32 *)(buf_b + 12);
  u32 flags = vf >> 8;
  for (int i = 0; i < 32; i++) expect[i] = buf_b[16 + i];
  if ((vf & 0xFF) != BLOB_VERSION) {
    f->log(f->ctx, "unsupported payload header version", vf & 0xFF, 0);
    return STUB_ERR_BLOB;
  }
  if (size < 2 * SECTOR || size > MAX_PAYLOAD) {
    f->log(f->ctx, "payload size out of range", size, MAX_PAYLOAD);
    return STUB_ERR_PAYLOAD;
  }
  u32 payload = base + BLOB_OFF + BLOB_HDR;
  f->log(f->ctx, "payload at / bytes", payload, size);

  /* Verify the payload in place, then sanity-check its two image headers. */
  u8 digest[32] __attribute__((aligned(4)));
  if (flash_sha256(f, payload, size, buf_b, digest)) return STUB_ERR_FLASH;
  if (!same32(digest, expect)) {
    f->log(f->ctx, "SHA-256 MISMATCH", *(u32 *)digest, *(u32 *)expect);
    return STUB_ERR_HASH;
  }
  f->log(f->ctx, "payload SHA-256 ok", *(u32 *)digest, 0);
  u32 head0, head1;
  if (f->read(f->ctx, payload, buf_b, 4)) return STUB_ERR_FLASH;
  head0 = buf_b[0];
  if (f->read(f->ctx, payload + SECTOR, buf_b, 4)) return STUB_ERR_FLASH;
  head1 = buf_b[0];
  if (head0 != 0xE9 || head1 != 0xE9) {
    f->log(f->ctx, "payload is not a single-image ESPHome firmware", head0, head1);
    return STUB_ERR_PAYLOAD;
  }

  u32 dest_end = round_up(size); /* the install overwrites flash [0, dest_end) */
  u32 src = payload;             /* where the install reads the image from */

  if (base < dest_end) {
    /*
     * We sit inside the area the install will overwrite (package landed in slot 0).
     * The code is already in RAM, so only the payload matters: stage a copy of it in
     * a slot above the destination and install from there, in this same boot.
     * (An earlier two-boot design, relocating the whole slot image and resetting,
     * needed a second watchdog reset; the watchdog is only armed after a reset
     * the stock firmware caused, so the second boot could hang.)
     */
    int t = -1;
    for (u32 i = 0; i < cfg->count; i++) {
      if (i != cur && cfg->roms[i] >= dest_end && (t < 0 || cfg->roms[i] > cfg->roms[t])) t = (int)i;
    }
    if (t < 0 || (cfg->fs_addresses[t] > cfg->roms[t] && cfg->roms[t] + dest_end > cfg->fs_addresses[t])) {
      f->log(f->ctx, "no room to stage the payload", dest_end, t < 0 ? 0 : cfg->roms[t]);
      return STUB_ERR_LAYOUT;
    }
    u32 stage = cfg->roms[t];
    f->log(f->ctx, "staging the payload in slot / flash address", (u32)t, stage);
    if (flags & FLAG_DRY_RUN) {
      f->log(f->ctx, "dry run: would stage bytes", dest_end, 0);
      return STUB_DRY_RUN;
    }
    for (u32 off = 0; off < size; off += SECTOR) {
      u32 n = size - off < SECTOR ? size - off : SECTOR;
      if (f->read(f->ctx, payload + off, buf_b, (n + 3) & ~3u)) return STUB_ERR_FLASH;
      for (u32 i = n; i < SECTOR; i++) buf_b[i] = 0xFF;
      if (write_sector(f, (stage + off) / SECTOR, buf_b)) return STUB_ERR_FLASH;
    }
    if (flash_sha256(f, stage, size, buf_b, digest)) return STUB_ERR_FLASH;
    if (!same32(digest, expect)) {
      f->log(f->ctx, "staged copy does not verify", *(u32 *)digest, 0);
      return STUB_ERR_READBACK;
    }
    f->log(f->ctx, "staged copy verified", *(u32 *)digest, 0);
    src = stage;
  }

  /* Install: the image now lives above the destination, so it stays intact while we write. */
  f->log(f->ctx, "installing: destination bytes", dest_end, 0);
  if (flags & FLAG_DRY_RUN) {
    f->log(f->ctx, "dry run: would write sectors", dest_end / SECTOR, 0);
    return STUB_DRY_RUN;
  }
  for (u32 off = 2 * SECTOR; off < size; off += SECTOR) {
    u32 n = size - off < SECTOR ? size - off : SECTOR;
    if (f->read(f->ctx, src + off, buf_b, (n + 3) & ~3u)) return STUB_ERR_FLASH;
    for (u32 i = n; i < SECTOR; i++) buf_b[i] = 0xFF;
    if (write_sector(f, off / SECTOR, buf_b)) return STUB_ERR_FLASH;
    if (f->read(f->ctx, off, buf_a, SECTOR)) return STUB_ERR_FLASH; /* buf_a is free now: read back */
    for (u32 i = 0; i < SECTOR; i++) {
      if (buf_a[i] != buf_b[i]) {
        f->log(f->ctx, "read-back mismatch at", off + i, 0);
        return STUB_ERR_READBACK;
      }
    }
  }
  f->log(f->ctx, "body written, now boot config sector and bootloader sector", 0, 0);
  if (f->read(f->ctx, src + SECTOR, buf_b, SECTOR)) return STUB_ERR_FLASH;
  if (write_sector(f, 1, buf_b)) return STUB_ERR_FLASH;
  if (f->read(f->ctx, src, buf_b, SECTOR)) return STUB_ERR_FLASH;
  if (write_sector(f, 0, buf_b)) return STUB_ERR_FLASH;
  f->log(f->ctx, "installed", size, 0);
  return STUB_INSTALLED;
}

const char *stub_result_name(stub_result r) {
  switch (r) {
    case STUB_DRY_RUN: return "dry run done";
    case STUB_INSTALLED: return "installed";
    case STUB_ERR_FLASH: return "ERROR flash access";
    case STUB_ERR_CONFIG: return "ERROR boot config";
    case STUB_ERR_BLOB: return "ERROR payload header";
    case STUB_ERR_PAYLOAD: return "ERROR payload";
    case STUB_ERR_HASH: return "ERROR sha-256";
    case STUB_ERR_LAYOUT: return "ERROR layout";
    case STUB_ERR_READBACK: return "ERROR read-back";
  }
  return "?";
}
