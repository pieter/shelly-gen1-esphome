/* Minimal SHA-256 (FIPS 180-4), freestanding: no libc, no malloc. */
#ifndef SHA256_H
#define SHA256_H

typedef unsigned char u8;
typedef unsigned int u32;

typedef struct {
  u32 h[8];
  u8 block[64];
  u32 fill;       /* bytes currently in block */
  u32 len_lo;     /* total length in bytes, low and high word */
  u32 len_hi;
} sha256_ctx;

void sha256_init(sha256_ctx *c);
void sha256_update(sha256_ctx *c, const u8 *data, u32 len);
void sha256_final(sha256_ctx *c, u8 out[32]);

#endif
