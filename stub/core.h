/*
 * Portable core of the stub: verifies the ESPHome payload that travels inside the
 * slot image, stages a copy of it in the other slot if it would be overwritten, and
 * installs it, all in one boot.
 * Flash access is injected, so the same code runs on the board (ROM functions)
 * and in the host tests (a simulated flash).
 *
 * Slot image layout (see tools/mkslot.py):
 *   +0x0000            stub image (plain 0xE9 ESP8266 image)
 *   +BLOB_OFF          "SHFEBLOB", u32 version|flags<<8, u32 payload size, sha256
 *   +BLOB_OFF+48       payload
 *
 * Two kinds of payload:
 *   plain       ESPHome firmware.bin (eboot at +0, app at +0x1000), installed at flash 0.
 *   segmented   (FLAG_SEGMENTED) a table in the first sector, then sector-aligned
 *               segments written to arbitrary flash addresses. Used to restore the
 *               stock firmware with its filesystem.
 *     table: u32 count, u32 stage address, count x {u32 dest, u32 len}
 *
 * Two ways to run:
 *   from a stock slot  rboot's config at 0x1000 says where we are (forward path).
 *   standalone         no rboot config: eboot loaded us from flash 0x1000, the blob
 *                      follows at 0x1000 + BLOB_OFF (restore path from ESPHome).
 */
#ifndef CORE_H
#define CORE_H

#include "sha256.h"

#define SECTOR 4096u
#define CFG_ADDR_A 0x1000u   /* rboot config sector: most models */
#define CFG_ADDR_B 0x7000u   /* ... and Dimmer 2, Plug S, RGBW2, Bulbs, Button and others */
#define BLOB_OFF 0x4000u
#define BLOB_HDR 48u
#define BLOB_VERSION 1u
#define FLAG_DRY_RUN 1u      /* verify and report, write nothing */
#define FLAG_SEGMENTED 2u    /* payload is a segment table plus segments */
#define MAX_PAYLOAD 0x100000u
#define MAX_ROMS 4
#define MAX_SEGS 8
#define STANDALONE_BASE 0x1000u   /* where eboot's app image (us) starts in flash */
#define FLASH_RESERVED 0x1FB000u  /* rf_cal and sys_params sit above this on a 2 MB Gen1 flash */

typedef struct {
  int (*read)(void *ctx, u32 addr, void *dst, u32 len);          /* 0 = ok; dst aligned, len % 4 == 0 */
  int (*erase)(void *ctx, u32 sector);                           /* 0 = ok */
  int (*write)(void *ctx, u32 addr, const void *src, u32 len);   /* 0 = ok; src aligned, len % 4 == 0 */
  void (*log)(void *ctx, const char *msg, u32 a, u32 b);         /* progress marker */
  void *ctx;
} flash_ops;

typedef enum {
  STUB_DRY_RUN = 0,       /* everything verified, nothing written */
  STUB_INSTALLED = 2,     /* payload installed: reset now */
  STUB_ERR_FLASH = 10,
  STUB_ERR_CONFIG,
  STUB_ERR_BLOB,
  STUB_ERR_PAYLOAD,
  STUB_ERR_HASH,
  STUB_ERR_LAYOUT,
  STUB_ERR_READBACK
} stub_result;

/* buf_a and buf_b: SECTOR bytes each, 4-byte aligned. */
stub_result stub_run(const flash_ops *f, u8 *buf_a, u8 *buf_b);
const char *stub_result_name(stub_result r);

#endif
