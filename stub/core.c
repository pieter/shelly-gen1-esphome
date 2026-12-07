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

/* A boot config that makes sense: right magic and sane slot addresses. */
static int cfg_valid(const struct rboot_config *c) {
  if (c->magic != 0xE1 || c->count < 2 || c->count > MAX_ROMS || c->current_rom >= c->count) return 0;
  for (u32 i = 0; i < c->count; i++) {
    if (c->roms[i] % SECTOR || c->roms[i] < 2 * SECTOR || c->roms[i] >= 0x400000u) return 0;
  }
  return 1;
}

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

/* One piece of the payload and where it goes. dlen <= len: the rest of the last sector is 0xFF. */
typedef struct {
  u32 dest, len, dlen, off; /* off: where its data starts, relative to the payload data area */
} seg_t;

typedef struct {
  seg_t s[MAX_SEGS];
  u32 n;
  u32 data_off; /* the data area starts this far into the payload */
  u32 stage;    /* explicit staging address (segmented payloads), 0 = none */
} plan_t;

/* Work out what to write from the (already verified) payload. 0 = ok, else a stub_result error. */
static int make_plan(const flash_ops *f, u32 payload, u32 size, u32 flags, plan_t *p, u8 *buf) {
  p->stage = 0;
  if (!(flags & FLAG_SEGMENTED)) {
    p->n = 1;
    p->data_off = 0;
    p->s[0].dest = 0;
    p->s[0].len = round_up(size);
    p->s[0].dlen = size;
    p->s[0].off = 0;
    return 0;
  }
  if (size % SECTOR) return STUB_ERR_PAYLOAD;
  if (f->read(f->ctx, payload, buf, SECTOR)) return STUB_ERR_FLASH;
  const u32 *t = (const u32 *)buf;
  u32 n = t[0], off = 0;
  p->stage = t[1];
  if (n == 0 || n > MAX_SEGS) return STUB_ERR_PAYLOAD;
  for (u32 i = 0; i < n; i++) {
    u32 dest = t[2 + 2 * i], len = t[3 + 2 * i];
    if (len == 0 || (dest | len) % SECTOR || dest >= FLASH_RESERVED || len > FLASH_RESERVED - dest) return STUB_ERR_PAYLOAD;
    p->s[i].dest = dest;
    p->s[i].len = len;
    p->s[i].dlen = len;
    p->s[i].off = off;
    off += len;
    for (u32 j = 0; j < i; j++) {
      if (dest < p->s[j].dest + p->s[j].len && p->s[j].dest < dest + len) return STUB_ERR_PAYLOAD; /* overlap */
    }
  }
  if (SECTOR + off != size) return STUB_ERR_PAYLOAD;
  p->n = n;
  p->data_off = SECTOR;
  return 0;
}

/*
 * Fill buf with the destination sector at flash address addr, taking its data from the
 * payload copy whose data area starts at data_src. 1 = a segment covers it, 0 = nothing
 * to write there, -1 = flash error.
 */
static int load_sector(const flash_ops *f, const plan_t *p, u32 data_src, u32 addr, u8 *buf) {
  for (u32 i = 0; i < p->n; i++) {
    const seg_t *s = &p->s[i];
    if (addr < s->dest || addr >= s->dest + s->len) continue;
    u32 rel = addr - s->dest;
    u32 n = s->dlen - rel < SECTOR ? s->dlen - rel : SECTOR;
    if (f->read(f->ctx, data_src + s->off + rel, buf, (n + 3) & ~3u)) return -1;
    for (u32 k = n; k < SECTOR; k++) buf[k] = 0xFF;
    return 1;
  }
  return 0;
}

/* Erase, write and read back one sector; buf_b holds the data, buf_a is scratch. */
static stub_result put_sector(const flash_ops *f, u32 sector, const u8 *data, u8 *scratch) {
  if (write_sector(f, sector, data)) return STUB_ERR_FLASH;
  if (f->read(f->ctx, sector * SECTOR, scratch, SECTOR)) return STUB_ERR_FLASH;
  for (u32 i = 0; i < SECTOR; i++) {
    if (scratch[i] != data[i]) {
      f->log(f->ctx, "read-back mismatch at", sector * SECTOR + i, 0);
      return STUB_ERR_READBACK;
    }
  }
  return STUB_INSTALLED;
}

stub_result stub_run(const flash_ops *f, u8 *buf_a, u8 *buf_b) {
  struct rboot_config *cfg = (struct rboot_config *)buf_a; /* buf_a holds the config until the install starts */

  /* The boot config is at 0x1000 on most models and at 0x7000 on the others: take the one that is valid. */
  static const u32 cfg_addrs[2] = {CFG_ADDR_A, CFG_ADDR_B};
  int standalone = 1;
  for (int i = 0; i < 2 && standalone; i++) {
    if (f->read(f->ctx, cfg_addrs[i], buf_a, SECTOR)) return STUB_ERR_FLASH;
    if (cfg_valid(cfg)) {
      standalone = 0;
      f->log(f->ctx, "boot config found at", cfg_addrs[i], 0);
    }
  }
  u32 cur = 0, base;
  if (standalone) {
    /* No rboot config: eboot loaded us from flash 0x1000 (restore path), or the config is broken. */
    base = STANDALONE_BASE;
    f->log(f->ctx, "no rboot config, standalone from flash address", base, 0);
  } else {
    cur = cfg->current_rom;
    base = cfg->roms[cur];
    f->log(f->ctx, "running from slot / flash address", cur, base);
  }

  /* Payload header. */
  u8 expect[32] __attribute__((aligned(4)));
  if (f->read(f->ctx, base + BLOB_OFF, buf_b, 64)) return STUB_ERR_FLASH;
  for (int i = 0; i < 8; i++) {
    if (buf_b[i] != BLOB_MAGIC[i]) {
      if (standalone) {
        f->log(f->ctx, "bad boot config", cfg->magic, cfg->count);
        return STUB_ERR_CONFIG;
      }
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

  /* Verify the payload in place. */
  u8 digest[32] __attribute__((aligned(4)));
  if (flash_sha256(f, payload, size, buf_b, digest)) return STUB_ERR_FLASH;
  if (!same32(digest, expect)) {
    f->log(f->ctx, "SHA-256 MISMATCH", *(u32 *)digest, *(u32 *)expect);
    return STUB_ERR_HASH;
  }
  f->log(f->ctx, "payload SHA-256 ok", *(u32 *)digest, 0);

  /* What goes where, and a sanity check that it is a bootloader plus an app. */
  plan_t plan;
  int pr = make_plan(f, payload, size, flags, &plan, buf_b);
  if (pr) {
    f->log(f->ctx, "bad segment table", (u32)pr, 0);
    return (stub_result)pr;
  }
  u32 data_src = payload + plan.data_off; /* where the install reads the data from */
  u32 dest_max = 0;
  for (u32 i = 0; i < plan.n; i++) {
    if (plan.s[i].dest + plan.s[i].len > dest_max) dest_max = plan.s[i].dest + plan.s[i].len;
  }
  if (!(flags & FLAG_SEGMENTED)) {
    u32 head0, head1;
    if (f->read(f->ctx, payload, buf_b, 4)) return STUB_ERR_FLASH;
    head0 = buf_b[0];
    if (f->read(f->ctx, payload + SECTOR, buf_b, 4)) return STUB_ERR_FLASH;
    head1 = buf_b[0];
    if (head0 != 0xE9 || head1 != 0xE9) {
      f->log(f->ctx, "payload is not a single-image ESPHome firmware", head0, head1);
      return STUB_ERR_PAYLOAD;
    }
  } else {
    int r = load_sector(f, &plan, data_src, 0, buf_b);
    if (r < 0) return STUB_ERR_FLASH;
    if (r == 0 || buf_b[0] != 0xE9) {
      f->log(f->ctx, "segments do not start with a bootloader image at flash 0", r, buf_b[0]);
      return STUB_ERR_PAYLOAD;
    }
  }

  /* Does installing overwrite the payload before it has been read? */
  int overlap = 0;
  for (u32 i = 0; i < plan.n; i++) {
    if (payload < plan.s[i].dest + plan.s[i].len && payload + size > plan.s[i].dest) overlap = 1;
  }
  if (overlap) {
    /*
     * The code is already in RAM, so only the payload matters: stage a copy of it
     * outside the destination and install from there, in this same boot.
     * (An earlier two-boot design, relocating the whole slot image and resetting,
     * needed a second watchdog reset; the watchdog is only armed after a reset
     * the stock firmware caused, so the second boot could hang.)
     */
    u32 stage = 0;
    int ok = 0;
    if (standalone) {
      stage = plan.stage;
      ok = stage != 0 && stage % SECTOR == 0 && stage < FLASH_RESERVED && size <= FLASH_RESERVED - stage &&
           (stage >= payload + size || stage + size <= payload);
      for (u32 i = 0; ok && i < plan.n; i++) {
        if (stage < plan.s[i].dest + plan.s[i].len && plan.s[i].dest < stage + size) ok = 0;
      }
    } else {
      int t = -1;
      for (u32 i = 0; i < cfg->count; i++) {
        if (i != cur && cfg->roms[i] >= dest_max && (t < 0 || cfg->roms[i] > cfg->roms[t])) t = (int)i;
      }
      if (t >= 0) {
        stage = cfg->roms[t];
        ok = !(cfg->fs_addresses[t] > stage && stage + dest_max > cfg->fs_addresses[t]);
      }
    }
    if (!ok) {
      f->log(f->ctx, "no room to stage the payload", size, stage);
      return STUB_ERR_LAYOUT;
    }
    f->log(f->ctx, "staging the payload at flash address", stage, size);
    if (flags & FLAG_DRY_RUN) {
      f->log(f->ctx, "dry run: would stage bytes", size, 0);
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
    data_src = stage + plan.data_off;
  }

  /* Install: the data now lives outside the destination, so it stays intact while we write. */
  f->log(f->ctx, "installing: segments / highest flash address", plan.n, dest_max);
  if (flags & FLAG_DRY_RUN) {
    f->log(f->ctx, "dry run: would write up to sector", dest_max / SECTOR, 0);
    return STUB_DRY_RUN;
  }
  for (u32 s = 2; s < dest_max / SECTOR; s++) {
    int r = load_sector(f, &plan, data_src, s * SECTOR, buf_b);
    if (r < 0) return STUB_ERR_FLASH;
    if (r == 0) continue;
    stub_result w = put_sector(f, s, buf_b, buf_a); /* buf_a is free now */
    if (w != STUB_INSTALLED) return w;
  }
  /* The boot config sector second to last, the bootloader sector last. */
  f->log(f->ctx, "body written, now boot config sector and bootloader sector", 0, 0);
  for (int s = 1; s >= 0; s--) {
    int r = load_sector(f, &plan, data_src, (u32)s * SECTOR, buf_b);
    if (r < 0) return STUB_ERR_FLASH;
    if (r == 0) continue;
    stub_result w = put_sector(f, (u32)s, buf_b, buf_a);
    if (w != STUB_INSTALLED) return w;
  }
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
