#!/usr/bin/env python3
"""Tests for the shelly-esphome command: packaging, input checks, and the over-the-air flow against a fake Shelly.

Run: python3 -m unittest discover -s test -p 'test_*.py'   (standard library only; no device, no network)
"""
import contextlib
import functools
import io
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from shelly_gen1_esphome import cli, ota, stubbuild  # noqa: E402
import verify_package  # noqa: E402  (tools/, put on the path by the package)


def fake_firmware(size=100_000, seed=1) -> bytes:
    """Looks like ESPHome's ESP8266 firmware.bin: eboot at 0, the app at 0x1000."""
    body = bytearray((seed * 7 + i * 31) & 0xFF for i in range(size))
    body[0] = 0xE9
    body[0x1000] = 0xE9
    return bytes(body)


FAKE_STUB = bytes([0xE9, 2, 0, 0]) + b"\0" * 1000


class FakeShelly:
    """Answers /shelly and /ota?url= like the stock firmware: the updater downloads the url (with a Range
    header, like the real one) and then restarts, i.e. stops answering and opens ESPHome's API port."""

    def __init__(self, model="SHSW-25", download=True, restart=True, api=True, login=False):
        self.model, self.download, self.restart, self.login = model, download, restart, login
        self.offline = False
        self.downloaded = None
        self.api = socket.socket()
        self.api.bind(("127.0.0.1", 0))
        self.api_port = self.api.getsockname()[1]
        self.has_api = api
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body=b"{}"):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/shelly" and not outer.offline:
                    self.reply(200, json.dumps({"type": outer.model, "fw": "20230913-112234/v1.14.0"}).encode())
                elif self.path.startswith("/ota?url=") and not outer.offline:
                    if outer.login and not self.headers.get("Authorization"):
                        self.reply(401)
                        return
                    self.reply(200, b'{"status":"updating"}')
                    if outer.download:
                        url = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)["url"][0]
                        threading.Thread(target=outer._download, args=(url,), daemon=True).start()
                else:
                    self.reply(503)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.target = f"127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def _download(self, url):
        req = urllib.request.Request(url, headers={"Range": "bytes=0-"})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read()
            assert int(r.headers["Content-Length"]) == len(body)   # the stock updater needs a Content-Length
        self.downloaded = body
        if self.restart:
            self.offline = True
            if self.has_api:
                self.api.listen(1)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.api.close()


def run_cli(args, stdin_tty=False):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
            mock.patch("sys.stdin.isatty", return_value=stdin_tty):
        try:
            rc = cli.main(args)
        except SystemExit as e:   # argparse errors
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fw = self.path("firmware.bin", fake_firmware())
        self.stub = self.path("stub.bin", FAKE_STUB)

    def path(self, name, data):
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_zip_from_bin_passes_the_package_check(self):
        out = os.path.join(self.tmp.name, "pkg.zip")
        rc, stdout, _ = run_cli(["--bin", self.fw, "--stub", self.stub, "--model", "SHSW-25", "--zip", out])
        self.assertEqual(rc, 0, stdout)
        self.assertEqual(verify_package.verify(out, "switch25"), [])
        z = zipfile.ZipFile(out)
        slot = z.read("switch25-2.0.0/switch25.bin")
        self.assertIn(fake_firmware(), slot)   # our firmware, byte for byte, inside the slot image

    def test_zip_to_a_directory_is_named_after_the_model(self):
        rc, _, _ = run_cli(["--bin", self.fw, "--stub", self.stub, "--model", "SHPLG-S", "--zip", self.tmp.name])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "SHPLG-S.zip")))

    def test_the_model_decides_the_layout(self):
        a, b = (os.path.join(self.tmp.name, n) for n in ("a.zip", "b.zip"))
        run_cli(["--bin", self.fw, "--stub", self.stub, "--model", "SHSW-25", "--zip", a])
        run_cli(["--bin", self.fw, "--stub", self.stub, "--model", "SHPLG2-1", "--zip", b])
        ma = json.loads(zipfile.ZipFile(a).read("switch25-2.0.0/manifest.json"))
        mb_name = next(n for n in zipfile.ZipFile(b).namelist() if n.endswith("manifest.json"))
        mb = json.loads(zipfile.ZipFile(b).read(mb_name))
        self.assertNotEqual(ma["parts"]["fw"]["addr"], mb["parts"]["fw"]["addr"])   # the 4 MB layout differs

    def test_rejects_a_file_that_is_not_an_esp8266_firmware(self):
        for name, data in (("elf.bin", b"\x7fELF" + b"\0" * 20000), ("app_only.bin", b"\xe9" + b"\0" * 20000)):
            rc, _, err = run_cli(["--bin", self.path(name, data), "--stub", self.stub, "--model", "SHSW-25", "--zip", "x.zip"])
            self.assertEqual(rc, 1)
            self.assertIn("not an ESPHome firmware.bin", err)

    def test_rejects_a_firmware_too_big_for_the_slot(self):
        rc, _, err = run_cli(["--bin", self.path("big.bin", fake_firmware(cli.MAX_PAYLOAD + 1)), "--stub", self.stub,
                              "--model", "SHSW-25", "--zip", "x.zip"])
        self.assertEqual(rc, 1)
        self.assertIn("at most", err)

    def test_refuses_unknown_and_unsupported_models(self):
        for model, text in (("NOPE-1", "unknown model"), ("SHBTN-1", "battery"), ("SHPLG-1", "not supported")):
            rc, _, err = run_cli(["--bin", self.fw, "--stub", self.stub, "--model", model, "--zip", "x.zip"])
            self.assertEqual(rc, 1, model)
            self.assertIn(text, err)

    def test_usage_errors(self):
        for args in ([], ["--bin", self.fw, "--yaml", "a.yaml", "--model", "SHSW-25", "--zip", "x"],
                     ["--bin", self.fw, "--zip", "x"], ["--bin", self.fw, "--model", "SHSW-25"],
                     ["--bin", self.fw, "--model", "SHSW-25", "--zip", "x", "--stub", "s", "--build-stub"]):
            rc, _, _ = run_cli(args)
            self.assertEqual(rc, 2, args)

    def test_yaml_is_compiled_with_the_esphome_command(self):
        # A stand-in for `esphome`: `config` prints the device name, `compile` writes firmware.bin where ESPHome does.
        fake = self.path("fake_esphome.py", f"""\
import os, sys
cmd, yaml = sys.argv[1], sys.argv[2]
if cmd == "config":
    print("esphome:\\n  name: kitchen-shelly\\n  friendly_name: Kitchen")
elif cmd == "compile":
    d = os.path.join(os.path.dirname(os.path.abspath(yaml)), ".esphome", "build", "kitchen-shelly", ".pioenvs", "kitchen-shelly")
    os.makedirs(d)
    open(os.path.join(d, "firmware.bin"), "wb").write(open({self.fw!r}, "rb").read())
""".encode())
        yaml = self.path("kitchen.yaml", b"esphome:\n  name: kitchen-shelly\n")
        out = os.path.join(self.tmp.name, "k.zip")
        rc, stdout, err = run_cli(["--yaml", yaml, "--esphome", f"{sys.executable} {fake}", "--stub", self.stub,
                                   "--model", "SHSW-25", "--zip", out])
        self.assertEqual(rc, 0, stdout + err)
        self.assertEqual(verify_package.verify(out, "switch25"), [])


class StubDownloadTests(unittest.TestCase):
    def serve_site(self, stub, published_sha):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = stub if self.path == "/stub.bin" else json.dumps({"stub_sha256": published_sha}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    def test_download_is_checked_against_the_published_hash(self):
        import hashlib
        good = self.serve_site(FAKE_STUB, hashlib.sha256(FAKE_STUB).hexdigest())
        bad = self.serve_site(FAKE_STUB, "0" * 64)
        a = cli.parser().parse_args(["--bin", "x", "--model", "SHSW-25", "--zip", "x", "--site", good])
        data, how = cli.get_stub(a, print)
        self.assertEqual(data, FAKE_STUB)
        a.site = bad
        with self.assertRaises(cli.CliError):
            cli.get_stub(a, print)
        a.site, a.stub_sha256 = bad, hashlib.sha256(FAKE_STUB).hexdigest()   # an explicit pin wins
        self.assertEqual(cli.get_stub(a, print)[0], FAKE_STUB)


class FlashTests(unittest.TestCase):
    FAST = dict(start_timeout=1.5, download_timeout=10, settle_timeout=6, stock_grace=2)

    def device(self, **kw):
        d = FakeShelly(**kw)
        self.addCleanup(d.close)
        return d

    def flash(self, d, **kw):
        return ota.flash(d.target, "SHSW-25.zip", b"zipdata" * 1000, host="127.0.0.1", api_port=d.api_port,
                         log=lambda m: None, **{**self.FAST, **kw})

    def test_converted(self):
        d = self.device()
        self.assertEqual(self.flash(d), ota.CONVERTED)
        self.assertEqual(d.downloaded, b"zipdata" * 1000)

    def test_never_fetched(self):
        self.assertEqual(self.flash(self.device(download=False)), ota.NOT_FETCHED)

    def test_still_stock(self):
        self.assertEqual(self.flash(self.device(restart=False)), ota.STILL_STOCK)

    def test_left_the_network_without_esphome(self):
        self.assertEqual(self.flash(self.device(api=False), settle_timeout=3), ota.LEFT_NETWORK)

    def test_login_is_reported(self):
        with self.assertRaises(ota.ShellyError) as cm:
            self.flash(self.device(login=True))
        self.assertIn("--auth", str(cm.exception))

    def test_cli_reads_the_model_from_the_device_and_needs_yes(self):
        d = self.device()
        tmp = tempfile.mkdtemp()
        fw = os.path.join(tmp, "fw.bin")
        stub = os.path.join(tmp, "stub.bin")
        for path, data in ((fw, fake_firmware()), (stub, FAKE_STUB)):
            with open(path, "wb") as f:
                f.write(data)
        base = ["--bin", fw, "--stub", stub, "--flash", d.target]
        rc, _, err = run_cli(base)   # no terminal, no --yes
        self.assertEqual(rc, 1)
        self.assertIn("--yes", err)
        self.assertIsNone(d.downloaded)
        rc, _, err = run_cli(base + ["--model", "SHSW-1", "-y"])   # wrong model for this device
        self.assertEqual(rc, 1)
        self.assertIn("SHSW-25", err)
        fast = functools.partial(ota.flash, api_port=d.api_port, host="127.0.0.1", **self.FAST)
        with mock.patch.object(cli.ota, "flash", fast):
            rc, stdout, err = run_cli(base + ["-y"])
        self.assertEqual(rc, 0, stdout + err)
        self.assertIn("device:   SHSW-25", stdout)
        names = zipfile.ZipFile(io.BytesIO(d.downloaded)).namelist()
        self.assertEqual(names[0], "switch25-2.0.0/manifest.json")


class StubBuildTests(unittest.TestCase):
    def test_builds_a_valid_stub_when_the_compiler_is_here(self):
        try:
            stubbuild.find_compiler()
        except stubbuild.BuildError:
            self.skipTest("no xtensa-lx106-elf-gcc here (it lives in the ESPHome container)")
        data, cc = stubbuild.build()
        self.assertEqual(data[0], 0xE9)
        self.assertLessEqual(len(data), 0x4000)
        self.assertEqual(stubbuild.build()[0], data)   # same sources, same bytes


if __name__ == "__main__":
    unittest.main()
