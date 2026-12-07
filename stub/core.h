/*
 * Portable core of the stub: verifies the ESPHome payload that travels inside the
 * slot image, moves itself out of the way if needed, and installs the payload.
 * Flash access is injected, so the same code runs on the board (ROM functions)
 * and in the host tests (a simulated flash).
 *
 * Slot image layout (see tools/mkslot.py):
 *   +0x0000            stub image (plain 0xE9 ESP8266 image)
 *   +BLOB_OFF          "SHFEBLOB", u32 version|flags<<8, u32 payload size, sha256
 *   +BLOB_OFF+48       payload: ESPHome firmware.bin (eboot at +0, app at +0x1000)
 */
#ifndef CORE_H
#define CORE_H

#include "sha256.h"

#define SECTOR 4096u
#define CFG_ADDR 0x1000u     /* rboot config sector */
#define BLOB_OFF 0x4000u
#define BLOB_HDR 48u
#define BLOB_VERSION 1u
#define FLAG_DRY_RUN 1u      /* verify and report, write nothing */
#define MAX_PAYLOAD 0xF8000u /* ESPHome's app region in a 1 MB flash map */
#define MAX_ROMS 4

typedef struct {
  int (*read)(void *ctx, u32 addr, void *dst, u32 len);          /* 0 = ok; dst aligned, len % 4 == 0 */
  int (*erase)(void *ctx, u32 sector);                           /* 0 = ok */
  int (*write)(void *ctx, u32 addr, const void *src, u32 len);   /* 0 = ok; src aligned, len % 4 == 0 */
  void (*log)(void *ctx, const char *msg, u32 a, u32 b);         /* progress marker */
  void *ctx;
} flash_ops;

typedef enum {
  STUB_DRY_RUN = 0,       /* everything verified, nothing written */
  STUB_RELOCATED = 1,     /* moved to the other slot and updated the boot config: reset now */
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
