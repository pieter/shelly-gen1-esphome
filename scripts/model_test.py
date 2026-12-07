#!/usr/bin/env python3
"""Forward-path test for one Shelly model (or old firmware version) on the rehearsal board.

Flashes the board like a factory-fresh unit of that model (rig_flash_model.py), builds the
minimal package for it (no Shelly files), serves it, triggers the stock updater, records
the request headers the updater sends, and checks that the stub ran and ESPHome came up.
Usage: model_test.py MODEL [--zip old-version.zip] [--label text] [--no-flash]
Appends a line to logs/compat.tsv.
"""
import argparse, http.server, json, os, socket, subprocess, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TTY = __import__("subprocess").run([__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "rig_port.sh")], capture_output=True, text=True).stdout.strip() or __import__("sys").exit("no bench serial port (see rig_port.sh)")
SHELLY = os.environ.get("SHELLY_IP", "192.168.0.76")
HOST = os.environ.get("HOST_IP", "192.168.0.50")
PORT = int(os.environ.get("PORT", "8099"))

ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--zip")
ap.add_argument("--label", default="")
ap.add_argument("--no-flash", action="store_true")
ap.add_argument("--range206", action="store_true", help="answer the Shelly's Range request with 206 Partial Content + Content-Range, as nginx, S3, GCS, GitHub Pages and Surge do")
ap.add_argument("--official-manifest", action="store_true", help="use the official package's manifest (only fw replaced) instead of the minimal one")
a = ap.parse_args()
name = f"{a.model}{'-' + a.label if a.label else ''}".replace("/", "_")

def get_json(path, timeout=3):
    return json.load(urllib.request.urlopen(f"http://{SHELLY}{path}", timeout=timeout))

if not a.no_flash:
    cmd = [sys.executable, f"{HERE}/scripts/rig_flash_model.py", a.model] + (["--zip", a.zip] if a.zip else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(f"{name}: FLASH/BOOT FAILED: {(r.stdout + r.stderr).strip()[-200:]}")
        open(f"{HERE}/logs/compat.tsv", "a").write(f"{name}\tflash-or-boot-failed\n")
        sys.exit(1)
time.sleep(3)
dev = get_json("/shelly")
try:
    settings = get_json("/settings")
    fw = settings.get("fw", "?")
except Exception:
    fw = dev.get("fw", "?")

models = json.load(open(f"{HERE}/tools/models.json"))
app = models[a.model]["app"]
pkg = f"{HERE}/build/model-{name}.zip"
who = ["--official", a.zip or os.path.expanduser(f"~/rehearsal/official/{a.model}.zip")] if a.official_manifest else ["--model", a.model]
subprocess.check_call([sys.executable, f"{HERE}/tools/mkpackage.py", *who, "--slot-image", f"{HERE}/build/slot-bootstrap.bin",
                       "--version", "2.0.0", "-o", pkg], stdout=subprocess.DEVNULL)
blob = open(pkg, "rb").read()
seen = {}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        seen.update(dict(self.headers.items()), path=self.path)
        if a.range206 and self.headers.get("Range"):
            self.send_response(206); self.send_header("Content-Range", f"bytes 0-{len(blob) - 1}/{len(blob)}"); self.send_header("Accept-Ranges", "bytes")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(blob))); self.end_headers()
        try: self.wfile.write(blob)
        except Exception: pass
    log_message = lambda *x: None
srv = http.server.ThreadingHTTPServer((HOST, PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

image = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
log = f"{HERE}/logs/{name}.log"
subprocess.check_call(["docker", "run", "-d", "--rm", "--name", "stub-capture", "--user", "1000:1000", "--group-add", gid, "--device", TTY,
                       "-v", f"{HERE}:/work", "--entrypoint", "python3", image, "/work/tools/serial_capture.py", TTY, "75", f"/work/logs/{name}.log"],
                      stdout=subprocess.DEVNULL)
time.sleep(2)
try:
    trig = urllib.request.urlopen(f"http://{SHELLY}/ota?url=http://{HOST}:{PORT}/pkg.zip", timeout=8).read().decode()[:40]
except Exception as e:
    trig = f"trigger failed: {e}"
    subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
    srv.shutdown()
    row = [name, dev.get("type", "?"), fw, "-", "-", "-", trig, "-"]
    print("\t".join(row)); open(f"{HERE}/logs/compat.tsv", "a").write("\t".join(row) + "\n")
    sys.exit(1)
subprocess.run(["docker", "wait", "stub-capture"], capture_output=True)
srv.shutdown()

text = open(log, errors="replace").read()
stub = "installed" if "[stub] result: installed" in text else ("stub error: " + next((l.split("result:")[1].strip() for l in text.splitlines() if "[stub] result:" in l), "?")) if "[stub]" in text else "stub did not run"
esphome = "no"
for i in range(20):
    try:
        socket.create_connection((SHELLY, 6053), timeout=2).close(); esphome = "yes"; break
    except Exception:
        time.sleep(2)
ua = seen.get("User-Agent", "-")
row = [name, dev.get("type", "?"), fw, ua, "yes" if ua.split("/")[0] == app else "NO", "yes" if "Range" in seen else "no", stub, esphome]
print("\t".join(row))
open(f"{HERE}/logs/compat.tsv", "a").write("\t".join(row) + "\n")
sys.exit(0 if stub == "installed" and esphome == "yes" else 1)
