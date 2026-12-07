// Builds the image that takes a Shelly Gen1 from ESPHome back to its stock firmware, in the browser.
// A port of tools/mkrestore.py and tools/mkslot.py (the tests build the same image with both and compare the bytes).
// Plain script, no dependencies: build_site.py inlines it into index.html; node can require() it for the tests.
// Nothing here talks to a server. Plain-HTTP pages have no crypto.subtle, so SHA-256 is implemented below.
(function (root) {
  'use strict';
  const SECTOR = 4096, BLOB_OFFSET = 0x4000, BLOB_VERSION = 1, FLAG_SEGMENTED = 2;
  const STAGE = 0x100000, UPLOAD_LIMIT = 0xFB000, FS_ADDR = 0xBB000, FW_ADDR = 0x8000;

  class RestoreError extends Error {}
  const fail = msg => { throw new RestoreError(msg); };

  // ---- SHA-256 -----------------------------------------------------------------------------------------------------
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);

  function sha256(data) {
    const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const n = data.length, padded = new Uint8Array(((n + 9 + 63) >> 6) << 6);
    padded.set(data); padded[n] = 0x80;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 8, Math.floor(n / 0x20000000));   // bit length, high word
    view.setUint32(padded.length - 4, (n * 8) % 4294967296);
    const w = new Uint32Array(64);
    for (let off = 0; off < padded.length; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + 4 * i);
      for (let i = 16; i < 64; i++) {
        const a = w[i - 15], b = w[i - 2];
        const s0 = ((a >>> 7) | (a << 25)) ^ ((a >>> 18) | (a << 14)) ^ (a >>> 3);
        const s1 = ((b >>> 17) | (b << 15)) ^ ((b >>> 19) | (b << 13)) ^ (b >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        const ch = (e & f) ^ (~e & g);
        const t1 = (hh + S1 + ch + K[i] + w[i]) >>> 0;
        const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        const t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    const out = new Uint8Array(32), ov = new DataView(out.buffer);
    for (let i = 0; i < 8; i++) ov.setUint32(4 * i, h[i]);
    return out;
  }
  const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');

  // ---- zip (stored or deflated entries; no zip64) ------------------------------------------------------------------
  async function inflateRaw(data) {
    if (typeof DecompressionStream === 'undefined') fail('This browser cannot unpack a compressed zip. Use a current Chrome, Firefox or Safari.');
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  function zipEntries(zip) {
    const v = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
    let eocd = -1;
    for (let i = zip.length - 22; i >= Math.max(0, zip.length - 22 - 65535); i--) {
      if (v.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) fail('That is not a zip file.');
    const count = v.getUint16(eocd + 10, true);
    let p = v.getUint32(eocd + 16, true);
    const entries = {};
    for (let k = 0; k < count; k++) {
      if (v.getUint32(p, true) !== 0x02014b50) fail('The zip is damaged (central directory).');
      const method = v.getUint16(p + 10, true), csize = v.getUint32(p + 20, true), usize = v.getUint32(p + 24, true);
      const nlen = v.getUint16(p + 28, true), elen = v.getUint16(p + 30, true), clen = v.getUint16(p + 32, true);
      const local = v.getUint32(p + 42, true);
      const name = new TextDecoder().decode(zip.subarray(p + 46, p + 46 + nlen));
      if (v.getUint32(local, true) !== 0x04034b50) fail('The zip is damaged (local header).');
      const start = local + 30 + v.getUint16(local + 26, true) + v.getUint16(local + 28, true);
      entries[name] = { method, usize, data: zip.subarray(start, start + csize) };
      p += 46 + nlen + elen + clen;
    }
    return entries;
  }

  async function entryBytes(entry) {
    let out;
    if (entry.method === 0) out = entry.data;
    else if (entry.method === 8) out = await inflateRaw(entry.data);
    else fail('The zip uses a compression method this page does not know.');
    if (out.length !== entry.usize) fail('The zip is damaged (a file has the wrong size).');
    return out;
  }

  // ---- the image ---------------------------------------------------------------------------------------------------
  const concat = parts => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0;
    for (const p of parts) { out.set(p, o); o += p.length; }
    return out;
  };
  const padTo = (data, size, fill = 0xFF) => {
    const out = new Uint8Array(size).fill(fill);
    out.set(data);
    return out;
  };
  const roundUp = (n, to) => Math.ceil(n / to) * to;

  // tools/mkrestore.py: segments_from_official (flash parameters dio, 2 MB, 40 MHz are patched into rboot's header)
  async function segmentsFromOfficial(zip) {
    const entries = zipEntries(zip);
    const mfName = Object.keys(entries).find(n => n.endsWith('manifest.json'));
    if (!mfName) fail('That zip has no manifest.json: it is not one of Shelly\'s firmware packages.');
    const prefix = mfName.slice(0, -'manifest.json'.length);
    const manifest = JSON.parse(new TextDecoder().decode(await entryBytes(entries[mfName])));
    const parts = manifest.parts || {};
    for (const key of ['boot', 'boot_cfg', 'fw', 'fs']) if (!parts[key]) fail(`The manifest has no "${key}" part: this is not an ESP8266 Gen1 package, which this page cannot restore.`);
    const file = async part => {
      const e = entries[prefix + parts[part].src];
      if (!e) fail(`The zip lacks ${parts[part].src}.`);
      return entryBytes(e);
    };
    const [boot, fw, fs] = [await file('boot'), await file('fw'), await file('fs')];
    const cfgAddr = parts.boot_cfg.addr, cfgFill = parts.boot_cfg.fill === undefined ? 0xFF : parts.boot_cfg.fill;
    if (parts.boot.addr !== 0 || boot.length > SECTOR || cfgAddr % SECTOR || parts.fw.addr !== FW_ADDR ||
        parts.fs.addr !== FS_ADDR || parts.fw.addr + fw.length > FS_ADDR) {
      fail('This model\'s flash layout is not the standard one (slot 0 at 0x8000, filesystem at 0xBB000); not supported.');
    }
    if (fs.length !== parts.fs.fs_size) fail('The zip\'s filesystem has an unexpected size.');
    const bootPatched = Uint8Array.from(boot);
    bootPatched[2] = 2; bootPatched[3] = 0x30 | 0x0;   // dio, 2MB, 40m
    const segments = [
      [0, padTo(bootPatched, SECTOR)],                                      // bootloader
      [cfgAddr, new Uint8Array(parts.boot_cfg.size).fill(cfgFill)],         // blank boot config
      [parts.fw.addr, fw],                                                  // stock firmware, slot 0
      [parts.fs.addr, fs],                                                  // factory filesystem
    ].sort((a, b) => a[0] - b[0]);
    return { segments, app: manifest.name, build: manifest.build_id };
  }

  // tools/mkrestore.py: segments_from_image (a full flash backup of the unit itself)
  function segmentsFromImage(img) {
    if (img.length < UPLOAD_LIMIT) fail('A backup has to be a full flash image (at least 1 MB).');
    return { segments: [[0, img.subarray(0, 2 * SECTOR)], [FW_ADDR, img.subarray(FW_ADDR, UPLOAD_LIMIT)]], app: null, build: null };
  }

  // tools/mkslot.py: segmented_payload
  function segmentedPayload(stage, segments) {
    if (segments.length > 8) fail('At most 8 segments.');
    const table = new Uint8Array(SECTOR).fill(0xFF), tv = new DataView(table.buffer);
    tv.setUint32(0, segments.length, true); tv.setUint32(4, stage, true);
    const blobs = [];
    segments.forEach(([dest, blob], i) => {
      if (dest % SECTOR) fail(`Segment address ${dest} is not sector aligned.`);
      const padded = padTo(blob, roundUp(blob.length, SECTOR));
      tv.setUint32(8 + 8 * i, dest, true); tv.setUint32(12 + 8 * i, padded.length, true);
      blobs.push(padded);
    });
    return concat([table, ...blobs]);
  }

  // tools/mkslot.py: build (stub, pad to 0x4000, "SHFEBLOB" header with the payload's SHA-256, payload)
  function slotImage(stub, payload, flags) {
    if (stub[0] !== 0xE9) fail('The stub is not a plain ESP8266 image.');
    if (stub.length > BLOB_OFFSET) fail('The stub is larger than its reserve.');
    const header = new Uint8Array(48), hv = new DataView(header.buffer);
    header.set(new TextEncoder().encode('SHFEBLOB'));
    hv.setUint32(8, (BLOB_VERSION | (flags << 8)) >>> 0, true); hv.setUint32(12, payload.length, true);
    header.set(sha256(payload), 16);
    const image = concat([padTo(stub, BLOB_OFFSET), header, payload]);
    return padTo(image, (image.length + 3) & ~3);
  }

  // tools/mkrestore.py: build_image. eboot is the first sector of an ESPHome ESP8266 firmware.bin.
  function buildImage(segments, eboot, stub) {
    if (eboot.length < SECTOR || eboot[0] !== 0xE9) fail('The boot loader sector does not look like ESPHome\'s (eboot).');
    const payload = segmentedPayload(STAGE, segments);
    const lo = STAGE, hi = STAGE + payload.length;
    for (const [dest, blob] of segments) {
      if (lo < dest + roundUp(blob.length, SECTOR) && dest < hi) fail('Internal error: the staging area overlaps a segment.');
    }
    if (hi > 0x1FB000) fail('Internal error: the staging area reaches the rf_cal / sys_params sectors.');
    return concat([eboot.subarray(0, SECTOR), slotImage(stub, payload, FLAG_SEGMENTED)]);
  }

  // tools/mkrestore.py: upload_room. ESPHome's updater stages the gzipped upload below 0xFB000, beside the running app.
  const freeBesideApp = appSize => UPLOAD_LIMIT - roundUp(appSize, SECTOR);

  // What a dropped file is: Shelly's package (zip), a full backup (>= 1 MB, not a zip), or an ESPHome ESP8266 firmware.bin.
  function classify(bytes) {
    if (bytes.length > 4 && bytes[0] === 0x50 && bytes[1] === 0x4B && bytes[2] === 3 && bytes[3] === 4) return 'package';
    if (bytes.length >= UPLOAD_LIMIT && bytes[0] === 0xE9) return 'backup';
    if (bytes.length > 2 * SECTOR && bytes[0] === 0xE9 && bytes[SECTOR] === 0xE9) return 'firmware';
    return 'unknown';
  }

  const api = { sha256, hex, classify, segmentsFromOfficial, segmentsFromImage, buildImage, freeBesideApp, RestoreError, SECTOR };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.ShellyRestore = api;
})(typeof self !== 'undefined' ? self : this);
