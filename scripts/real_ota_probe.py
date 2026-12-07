#!/usr/bin/env python3
"""Serve one package from this machine to a Shelly's stock updater, trigger it, and report what the
updater asked for and how far it got. Works on any Shelly on the network (read the warning in README before
pointing it at a real unit): a rejected package leaves the unit unchanged, an accepted one converts it.
Usage: real_ota_probe.py <shelly ip> <package.zip> [--seconds 70]
"""
import argparse, http.server, json, threading, time, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("ip"); ap.add_argument("package")
ap.add_argument("--host", default="192.168.0.50"); ap.add_argument("--port", type=int, default=8099)
ap.add_argument("--seconds", type=int, default=70)
a = ap.parse_args()
blob = open(a.package, "rb").read()
events = []
t0 = time.time()
def ev(msg): events.append(f"{time.time() - t0:5.1f}s {msg}")

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ev(f"GET {self.path}  UA={self.headers.get('User-Agent')}  Range={self.headers.get('Range')}  FW-Version={self.headers.get('X-MGOS-FW-Version')}")
        self.send_response(200); self.send_header("Content-Length", str(len(blob))); self.end_headers()
        sent = 0
        try:
            for i in range(0, len(blob), 4096):
                self.wfile.write(blob[i:i + 4096]); sent += min(4096, len(blob) - i)
            ev(f"sent all {len(blob)} bytes")
        except Exception as e:
            ev(f"client closed the connection after {sent} of {len(blob)} bytes ({type(e).__name__})")
    log_message = lambda *x: None

srv = http.server.ThreadingHTTPServer((a.host, a.port), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
def status():
    try: return json.load(urllib.request.urlopen(f"http://{a.ip}/ota", timeout=3))
    except Exception as e: return {"status": f"no answer ({type(e).__name__})"}
before = status(); ev(f"before: status={before.get('status')} running={before.get('old_version')}")
r = urllib.request.urlopen(f"http://{a.ip}/ota?url=http://{a.host}:{a.port}/pkg.zip", timeout=8).read().decode()[:80]
ev(f"trigger answered: {r}")
last = None
while time.time() - t0 < a.seconds:
    s = status(); key = (s.get("status"), s.get("old_version"))
    if key != last: ev(f"status={s.get('status')} running={s.get('old_version')}"); last = key
    time.sleep(2)
srv.shutdown()
print("\n".join(events))
