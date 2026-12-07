#!/usr/bin/env python3
"""Put an older stock firmware on the rehearsal board the way a user would: through the stock
updater of the current firmware. Keeps the Wi-Fi settings, and the old firmware's own filesystem.
Starts from golden (rig_restore.sh). Usage: downgrade.py path/to/old-version.zip
"""
import http.server, json, os, subprocess, sys, threading, time, urllib.request, zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHELLY, HOST, PORT = os.environ.get("SHELLY_IP", "192.168.0.76"), os.environ.get("HOST_IP", "192.168.0.50"), 8098
path = sys.argv[1]
z = zipfile.ZipFile(path)
want = json.loads(z.read(next(n for n in z.namelist() if n.endswith("manifest.json"))))["build_id"]
subprocess.run([f"{HERE}/scripts/rig_restore.sh"], capture_output=True, check=True)
# The official packages all say version "1.0", which the updater treats as "already installed":
# repack with another version string, nothing else changed.
import io
mf = next(n for n in z.namelist() if n.endswith("manifest.json"))
man = json.loads(z.read(mf)); man["version"] = "1.0.99"
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as o:
    prefix = mf[: -len("manifest.json")]
    o.writestr(zipfile.ZipInfo(f"{man['name']}-1.0.99/manifest.json", (2026, 12, 7, 0, 0, 0)), json.dumps(man, indent=2))
    for n in z.namelist():
        if n != mf and not n.endswith("/"):
            o.writestr(zipfile.ZipInfo(f"{man['name']}-1.0.99/" + n[len(prefix):], (2026, 12, 7, 0, 0, 0)), z.read(n))
blob = buf.getvalue()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", str(len(blob))); self.end_headers()
        try: self.wfile.write(blob)
        except Exception: pass
    log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer((HOST, PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
urllib.request.urlopen(f"http://{SHELLY}/ota?url=http://{HOST}:{PORT}/old.zip", timeout=8).read()
for i in range(60):
    time.sleep(3)
    try:
        fw = json.load(urllib.request.urlopen(f"http://{SHELLY}/shelly", timeout=2))["fw"]
        if fw == want: print(f"now running {fw}"); srv.shutdown(); sys.exit(0)
    except Exception: pass
print(f"did not reach {want}"); srv.shutdown(); sys.exit(1)
