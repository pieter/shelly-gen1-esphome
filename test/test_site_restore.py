#!/usr/bin/env python3
"""The restore image built in the browser (site/restore.js, run here with node) must equal the one tools/mkrestore.py builds.

Needs node (skipped without it). NODE_CMD overrides the command, e.g. NODE_CMD="docker exec -i zigbee2mqtt node".
The program goes to node on stdin together with its inputs, so the command can run anywhere.
"""
import base64
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shelly_gen1_esphome import TOOLS_DIR  # noqa: F401,E402  (puts tools/ on the path)
import mkrestore  # noqa: E402
from test_cli import FAKE_STUB, fake_firmware, fake_official_zip  # noqa: E402

NODE = shlex.split(os.environ.get("NODE_CMD", "node"))
with open(os.path.join(ROOT, "site", "restore.js")) as f:
    RESTORE_JS = f.read()


def node_available() -> bool:
    try:
        return subprocess.run([*NODE, "--version"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def run_js(body: str):
    """restore.js plus `body`, which ends by returning a JSON-able value from main(R, B), where B decodes base64."""
    program = RESTORE_JS + """
;(async () => {
  const R = module.exports, B = s => new Uint8Array(Buffer.from(s, 'base64'));
  const out = await (async () => { %s })();
  console.log(JSON.stringify(out));
})().catch(e => { console.log(JSON.stringify({error: e.constructor.name + ': ' + e.message})); });
""" % body
    r = subprocess.run([*NODE, "-"], input=program.encode(), capture_output=True, timeout=120)
    if r.returncode:
        raise AssertionError(r.stderr.decode()[-2000:])
    return json.loads(r.stdout.decode().strip().splitlines()[-1])


@unittest.skipUnless(node_available(), "node is not available")
class SiteRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.firmware = fake_firmware(120_000)       # an ESPHome firmware.bin: its first sector is the eboot
        self.stub = FAKE_STUB
        self.zip_path = os.path.join(self.tmp.name, "official.zip")
        fake_official_zip(self.zip_path)

    def js_image(self, kind: str, data: bytes, eboot: bytes | None = None) -> bytes:
        eboot = self.firmware[:4096] if eboot is None else eboot
        r = run_js(f"""
          const input = B('{b64(data)}');
          const seg = '{kind}' === 'package' ? await R.segmentsFromOfficial(input) : R.segmentsFromImage(input);
          const image = R.buildImage(seg.segments, B('{b64(eboot)}'), B('{b64(self.stub)}'));
          return {{image: Buffer.from(image).toString('base64'), app: seg.app, build: seg.build, kind: R.classify(input)}};
        """)
        self.assertNotIn("error", r, r)
        self.last = r
        return base64.b64decode(r["image"])

    def test_sha256_matches_hashlib_across_the_padding_boundaries(self):
        lengths = [0, 1, 3, 55, 56, 57, 63, 64, 65, 119, 120, 128, 1000, 4096, 100_000, 1_000_003]
        r = run_js(f"""
          const out = [];
          for (const n of {json.dumps(lengths)}) {{
            const d = new Uint8Array(n); for (let i = 0; i < n; i++) d[i] = (i * 131 + 7) & 255;
            out.push(R.hex(R.sha256(d)));
          }}
          return out;
        """)
        want = [hashlib.sha256(bytes((i * 131 + 7) & 255 for i in range(n))).hexdigest() for n in lengths]
        self.assertEqual(r, want)

    def test_official_package_gives_the_same_image_as_mkrestore(self):
        want, _ = mkrestore.build_image(mkrestore.segments_from_official(self.zip_path), self.firmware, self.stub)
        with open(self.zip_path, "rb") as f:
            got = self.js_image("package", f.read())
        self.assertEqual(got, want)
        self.assertEqual(self.last["app"], "switch25")
        self.assertEqual(self.last["kind"], "package")

    def test_a_compressed_zip_is_unpacked(self):
        deflated = os.path.join(self.tmp.name, "deflated.zip")
        with zipfile.ZipFile(self.zip_path) as src, zipfile.ZipFile(deflated, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                dst.writestr(info.filename, src.read(info))
        self.assertLess(os.path.getsize(deflated), os.path.getsize(self.zip_path))
        want, _ = mkrestore.build_image(mkrestore.segments_from_official(self.zip_path), self.firmware, self.stub)
        with open(deflated, "rb") as f:
            self.assertEqual(self.js_image("package", f.read()), want)

    def test_a_backup_of_the_unit_gives_the_same_image_as_mkrestore(self):
        backup = bytearray(fake_firmware(0x200000, seed=3))
        backup[0x1000] = 0x55        # a boot config, not an ESPHome app: this is a backup, not a firmware
        want, _ = mkrestore.build_image(mkrestore.segments_from_image(bytes(backup)), self.firmware, self.stub)
        self.assertEqual(self.js_image("backup", bytes(backup)), want)
        self.assertEqual(self.last["kind"], "backup")

    def test_the_eboot_comes_from_the_firmware_given(self):
        other = fake_firmware(120_000, seed=9)
        with open(self.zip_path, "rb") as f:
            got = self.js_image("package", f.read(), eboot=other[:4096])
        self.assertEqual(got[:4096], other[:4096])

    def test_dropped_files_are_told_apart(self):
        with open(self.zip_path, "rb") as f:
            zip_bytes = f.read()
        r = run_js(f"""
          const backup = new Uint8Array(0x200000); backup[0] = 0xE9;
          const fw = B('{b64(self.firmware)}');
          return [R.classify(B('{b64(zip_bytes)}')), R.classify(backup), R.classify(fw), R.classify(new Uint8Array(100)),
                  R.classify(new TextEncoder().encode('hello'))];
        """)
        self.assertEqual(r, ["package", "backup", "firmware", "unknown", "unknown"])

    def test_refusals(self):
        odd = os.path.join(self.tmp.name, "odd.zip")
        fake_official_zip(odd, fw_addr=0x100000)
        with open(odd, "rb") as f:
            odd_b64 = b64(f.read())
        r = run_js(f"""
          const tryIt = async f => {{ try {{ await f(); return 'no error'; }} catch (e) {{ return e.constructor.name + ': ' + e.message; }} }};
          return [
            await tryIt(() => R.segmentsFromOfficial(B('{odd_b64}'))),
            await tryIt(() => R.segmentsFromOfficial(new TextEncoder().encode('not a zip at all, just text, long enough to search'))),
            await tryIt(() => R.segmentsFromImage(new Uint8Array(1000))),
            await tryIt(() => R.buildImage([[0, new Uint8Array(4096)]], new Uint8Array(4096), B('{b64(self.stub)}'))),
          ];
        """)
        self.assertIn("not the standard one", r[0])
        self.assertIn("RestoreError", r[0])
        self.assertIn("not a zip", r[1])
        self.assertIn("full flash image", r[2])
        self.assertIn("eboot", r[3])


if __name__ == "__main__":
    unittest.main()
