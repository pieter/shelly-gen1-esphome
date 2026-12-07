#!/usr/bin/env python3
"""The built page (site/index.html with restore.js inlined), run with node against a stub DOM: the compatibility table,
the IP field, and the drop zone for Shelly's firmware, with the restore image compared against tools/mkrestore.py.

Needs node (skipped without it); NODE_CMD overrides it, as in test_site_restore.py.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shelly_gen1_esphome import TOOLS_DIR  # noqa: F401,E402  (puts tools/ on the path)
import mkrestore  # noqa: E402
from test_cli import FAKE_STUB, fake_firmware, fake_official_zip  # noqa: E402
from test_site_restore import node_available, NODE  # noqa: E402


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@unittest.skipUnless(node_available(), "node is not available")
class SitePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = cls.tmp.name
        with open(os.path.join(ROOT, "bootstrap", "PLACEHOLDER_URL")) as f:
            placeholder = f.read().strip()
        boot = bytearray(fake_firmware(60_000, seed=5))        # an ESPHome ESP8266 firmware.bin: eboot + app
        boot[0x2000:0x2000 + len(placeholder) + 1] = placeholder.encode() + b"\0"
        cls.bootstrap = bytes(boot)
        for name, data in (("stub.bin", FAKE_STUB), ("bootstrap.bin", cls.bootstrap)):
            with open(os.path.join(t, name), "wb") as f:
                f.write(data)
        cls.dist = os.path.join(t, "dist")
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_site.py"), "--stub", os.path.join(t, "stub.bin"),
                        "--bootstrap", os.path.join(t, "bootstrap.bin"), "--repo", "owner/repo", "--domain", "shelly.example",
                        "-o", cls.dist], check=True, capture_output=True)
        cls.zip_path = os.path.join(t, "SHSW-25.zip")
        fake_official_zip(cls.zip_path)
        with open(cls.zip_path, "rb") as f:
            cls.zip_bytes = f.read()
        cls.backup = bytearray(fake_firmware(0x200000, seed=3))
        cls.backup[0x1000] = 0x55                              # a boot config, not an app
        cls.backup = bytes(cls.backup)
        cls.firmware = fake_firmware(120_000, seed=11)         # the user's own ESPHome firmware
        cls.big_firmware = fake_firmware(560_000, seed=12)
        cls.site = {"stub": FAKE_STUB, "eboot": cls.bootstrap[:4096]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, name):
        with open(os.path.join(self.dist, name), "rb") as f:
            return f.read()

    def run_page(self, steps=(), ips=(), tested=()):
        assets = {n: b64(self.read(n)) for n in ("stub.bin", "eboot.bin")}
        spec = {"html": self.read("index.html").decode(), "assets": assets, "ips": list(ips), "testedModels": list(tested),
                "steps": [[{"name": n, "b64": b64(d)} for n, d in step] for step in steps]}
        with open(os.path.join(ROOT, "test", "page_harness.js")) as f:
            program = f.read().replace("/*INPUT*/null", json.dumps(spec))
        r = subprocess.run([*NODE, "-"], input=program.encode(), capture_output=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr.decode()[-2000:])
        out = json.loads(r.stdout.decode().strip().splitlines()[-1])
        self.assertNotIn("error", out, out)
        return out

    def expected(self, segments, eboot):
        # mkrestore wants a whole ESPHome firmware.bin (eboot + app); only its first sector ends up in the image
        return mkrestore.build_image(segments, eboot + b"\xe9", FAKE_STUB)[0]

    def test_site_publishes_the_boot_loader_sector(self):
        self.assertEqual(self.read("eboot.bin"), self.bootstrap[:4096])
        data = json.loads(self.read("packages.json"))
        self.assertEqual(data["eboot_sha256"], hashlib.sha256(self.bootstrap[:4096]).hexdigest())
        self.assertEqual(data["stub_sha256"], hashlib.sha256(FAKE_STUB).hexdigest())

    def test_the_compatibility_table(self):
        r = self.run_page()
        self.assertEqual(len(r["rows"]), 26)
        pills = [row["pill"].split("|")[1] for row in r["rows"]]
        self.assertEqual(pills[:2], ["Real device"] * 2)          # the Shelly 2.5 and the Shelly 1
        self.assertEqual(pills[2:9], ["Bench"] * 7)
        self.assertEqual(pills[9:], ["Assumed"] * 17)
        self.assertTrue(all(row["href"].endswith(".zip") and "/" not in row["href"] for row in r["rows"]))   # relative links

    def test_the_assumed_devices_wait_behind_one_link(self):
        r = self.run_page()
        self.assertEqual([row["hidden"] for row in r["rows"]], [False] * 9 + [True] * 17)   # only the tried ones show
        m = r["more"]
        self.assertEqual(m["label"], "Show 17 more devices (assumed to work)")
        self.assertEqual((m["hidden0"], m["hidden1"], m["hidden2"]), (17, 0, 17))           # shows them, then hides them again
        self.assertEqual((m["label1"], m["label2"]), ("Hide 17 more devices (assumed to work)", m["label"]))
        self.assertEqual(m["colSpan"], 3)
        self.assertEqual(len(r["options"]), 26)                                              # the model pickers still list all 26

    def test_the_model_menu_is_one_plain_alphabetical_list(self):
        r = self.run_page()
        self.assertTrue(r["flatMenu"])                                       # no group headers: "Real device" is not a kind of Shelly
        names = r["options"]
        self.assertEqual(len(names), 26)
        named, unnamed = [n for n in names if not n.startswith("SH")], [n for n in names if n.startswith("SH")]
        self.assertEqual(names, named + unnamed)                             # friendly names first, the bare codes last
        self.assertEqual(named, sorted(named, key=lambda n: [int(t) if t.isdigit() else t.lower() for t in __import__("re").split(r"(\d+)", n)]))
        self.assertIn("Shelly 2.5", names)
        self.assertFalse(any("(" in n or "SHSW" in n for n in names))        # short labels: nothing wraps in a phone's picker
        self.assertFalse(any(w in " ".join(names) for w in ("Real device", "Bench", "Assumed")))
        self.assertEqual(names.index("Shelly 1") < names.index("Shelly 1PM") < names.index("Shelly 2") < names.index("Shelly 2.5"), True)

    def test_picking_a_model_says_at_once_how_well_it_is_tested(self):
        r = self.run_page(tested=["SHSW-25", "SHBDUO-1", "SHSW-21", "SHPLG2-1", ""])
        real, bench, assumed, unnamed, none = r["tested"]
        self.assertEqual((real["pill"], real["text"]), ("pill real|Real device", "Real deviceTested on a real Shelly 2.5."))
        self.assertEqual((bench["pill"], bench["text"]), ("pill bench|Bench", "BenchTested on a test board, not on a real unit yet."))
        self.assertEqual(assumed["pill"].split("|")[1], "Assumed")
        self.assertIn("Not tested yet. It should work, but you would be the first to try it.", assumed["text"])
        self.assertEqual(assumed["link"], "https://github.com/owner/repo/issues/new?template=device-report.yml")   # a way to report back
        self.assertIsNone(real["link"] or bench["link"])                      # only an untried model asks for a report
        self.assertEqual(unnamed["pill"].split("|")[1], "Bench")                # a bench model without a friendly name works too
        self.assertTrue(none["hidden"] and none["text"] == "")                # nothing shown without a model
        self.assertFalse(any(x["hidden"] for x in (real, bench, assumed, unnamed)))

    def test_the_ip_field_takes_commas_and_pasted_urls(self):
        same = "http://192.168.0.95/ota?url=http://shelly.example/SHSW-25.zip"
        r = self.run_page(ips=[("SHSW-25", v) for v in ("192.168.0.95", "192,168,0,95", "192,168,0,95,", "http://192.168.0.95/",
                                                          "192 168 0 95", "192.168.0", "999,1,1,1")] + [("", "10.0.0.1")])
        hrefs = [x["href"] for x in r["ips"]]
        self.assertEqual(hrefs[:5], [same] * 5)
        self.assertEqual(hrefs[5:7], [None, None])
        self.assertIn("Reading that as 192.168.0.95", r["ips"][1]["status"])
        self.assertIn("not an IPv4", r["ips"][5]["status"])
        self.assertEqual(r["ips"][7]["status"], "Choose the model.")
        self.assertEqual(r["zipLink"]["href"], "http://firmware.shelly.cloud/gen1/SHSW-25.zip")

    def test_the_link_to_shellys_own_download_has_its_own_model_picker(self):
        r = self.run_page()
        self.assertEqual(r["zipSelected"], "SHSW-25")                   # follows the model chosen in step 2
        self.assertEqual(r["zipLink2"]["href"], "http://firmware.shelly.cloud/gen1/SHPLG-S.zip")   # and is changeable
        self.assertEqual(r["zipOptions"], r["options"])                 # the same models as step 2
        self.assertEqual(r["zipLinkNone"], 0)                           # no link without a model
        self.assertIn('href="https://api.shelly.cloud/files/firmware"', self.read("index.html").decode())   # Shelly's full list

    def test_dropping_shellys_package_builds_the_restore_image(self):
        r = self.run_page(steps=[[("SHSW-25.zip", self.zip_bytes)]])
        step = r["steps"][0]
        want = self.expected(mkrestore.segments_from_official(self.zip_path), self.site["eboot"])
        self.assertEqual(base64.b64decode(step["image"]), want)
        texts = [o["text"] for o in step["out"]]
        self.assertIn("Shelly 2.5 (SHSW-25)", texts[0])
        self.assertTrue(any("keep it private" in t for t in texts))
        button = next(o for o in step["out"] if o["tag"] == "a")
        self.assertEqual(button["download"], "restore-SHSW-25.bin")

    def test_the_users_firmware_supplies_the_boot_loader_and_the_size_check(self):
        steps = [[("SHSW-25.zip", self.zip_bytes), ("firmware.bin", self.firmware)],
                 [("SHSW-25.zip", self.zip_bytes), ("firmware.bin", self.big_firmware)]]
        r = self.run_page(steps=steps)
        want = self.expected(mkrestore.segments_from_official(self.zip_path), self.firmware[:4096])
        self.assertEqual(base64.b64decode(r["steps"][0]["image"]), want)
        self.assertFalse(any(o["cls"] == "note" for o in r["steps"][0]["out"]))
        self.assertTrue(any(o["cls"] == "note" and "too big" in o["text"] for o in r["steps"][1]["out"]))

    def test_a_backup_comes_back_with_its_wifi_and_a_new_package_starts_over(self):
        steps = [[("backup.bin", self.backup)], [("SHSW-25.zip", self.zip_bytes), ("firmware.bin", self.big_firmware)],
                 [("SHSW-25.zip", self.zip_bytes)]]
        r = self.run_page(steps=steps)
        want = self.expected(mkrestore.segments_from_image(self.backup), self.site["eboot"])
        self.assertEqual(base64.b64decode(r["steps"][0]["image"]), want)
        self.assertEqual(next(o for o in r["steps"][0]["out"] if o["tag"] == "a")["download"], "restore-from-backup.bin")
        self.assertTrue(any("Wi-Fi settings come back" in o["text"] for o in r["steps"][0]["out"]))
        self.assertFalse(any("too big" in o["text"] for o in r["steps"][2]["out"]))    # the big firmware did not linger

    def test_a_lone_firmware_waits_and_unrecognised_files_are_said_so(self):
        r = self.run_page(steps=[[("firmware.bin", self.firmware)], [("notes.txt", b"hello" * 100)]])
        self.assertIn("Now drop Shelly", r["steps"][0]["out"][0]["text"])
        self.assertIsNone(r["steps"][0]["image"])
        self.assertTrue(any("notes.txt is not a Shelly firmware package" in o["text"] for o in r["steps"][1]["out"]))

    def test_a_package_for_another_chip_is_refused_in_plain_words(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("plug/manifest.json", json.dumps({"name": "x", "parts": {"fw": {"src": "a.bin", "addr": 0}}}))
            z.writestr("plug/a.bin", b"x" * 100)
        r = self.run_page(steps=[[("SHPLG-AU1.zip", buf.getvalue())]])
        self.assertIsNone(r["steps"][0]["image"])
        self.assertIn("not an ESP8266 Gen1 package", r["steps"][0]["out"][0]["text"])


if __name__ == "__main__":
    unittest.main()
