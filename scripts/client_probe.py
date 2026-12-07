#!/usr/bin/env python3
"""What can the stock updater's HTTP client cope with? (Matters for hosting the package.)

Serves a harmless package (corrupted payload: the stub rejects it, nothing is installed) in one
of several ways and reports what the Shelly asked for and whether it downloaded everything.
Modes: plain | redirect | chunked | http10 | https
Usage: client_probe.py MODE   (rehearsal board must be running stock)
"""
import http.server, json, os, shutil, socketserver, ssl, subprocess, sys, tempfile, threading, time, urllib.request, zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHELLY, HOST = os.environ.get("SHELLY_IP", "192.168.0.76"), os.environ.get("HOST_IP", "192.168.0.50")
mode = sys.argv[1]
for _ in range(60):                      # the previous probe leaves the board rebooting for a while
    try:
        urllib.request.urlopen(f"http://{os.environ.get('SHELLY_IP', '192.168.0.76')}/shelly", timeout=2); break
    except Exception: time.sleep(3)
time.sleep(3)
PORT = 9443 if mode == "https" else 8099

slot = bytearray(open(f"{HERE}/build/slot-bootstrap.bin", "rb").read()); slot[0x4030 + 100000] ^= 1     # corrupt: stub rejects
open(f"{HERE}/build/probe-slot.bin", "wb").write(slot)
subprocess.check_call([sys.executable, f"{HERE}/tools/mkpackage.py", "--model", "SHSW-25", "--slot-image", f"{HERE}/build/probe-slot.bin",
                       "--version", "2.0.0", "-o", f"{HERE}/build/probe-pkg.zip"], stdout=subprocess.DEVNULL)
blob = open(f"{HERE}/build/probe-pkg.zip", "rb").read()
events = []

class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0" if mode == "http10" else "HTTP/1.1"
    def do_GET(self):
        events.append(f"{self.command} {self.path} (UA {self.headers.get('User-Agent')}, Range {self.headers.get('Range')})")
        if mode == "redirect" and self.path == "/start":
            self.send_response(302); self.send_header("Location", f"http://{HOST}:{PORT}/real.zip"); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(200)
        if mode == "chunked":
            self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
            try:
                for i in range(0, len(blob), 4096):
                    c = blob[i:i + 4096]; self.wfile.write(b"%x\r\n" % len(c) + c + b"\r\n")
                self.wfile.write(b"0\r\n\r\n"); events.append("sent all (chunked)")
            except Exception as e: events.append(f"write failed: {e}")
            return
        self.send_header("Content-Length", str(len(blob))); self.send_header("Connection", "close"); self.end_headers()
        try: self.wfile.write(blob); events.append(f"sent all {len(blob)} bytes")
        except Exception as e: events.append(f"write failed: {e}")
    log_message = lambda *a: None
    def handle_one_request(self):
        try: super().handle_one_request()
        except ssl.SSLError as e: events.append(f"TLS error: {e}")

class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address): events.append("connection error: " + str(sys.exc_info()[1]))
    def get_request(self):
        sock, addr = super().get_request()
        events.append(f"TCP connection from {addr[0]}")
        return sock, addr

srv = S((HOST, PORT), H)
tmp = None
if mode == "https":
    tmp = tempfile.mkdtemp()
    subprocess.check_call(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{tmp}/k.pem", "-out", f"{tmp}/c.pem", "-days", "1",
                           "-subj", "/CN=shelly-probe"], stderr=subprocess.DEVNULL)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(f"{tmp}/c.pem", f"{tmp}/k.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
scheme = "https" if mode == "https" else "http"
path = "start" if mode == "redirect" else "pkg.zip"
r = urllib.request.urlopen(f"http://{SHELLY}/ota?url={scheme}://{HOST}:{PORT}/{path}", timeout=8).read().decode()[:60]
print("trigger:", r)
time.sleep(25)
print(f"--- mode {mode}: what the server saw")
for e in events: print("  ", e)
if not events: print("   (nothing: the Shelly never connected)")
srv.shutdown()
if tmp: shutil.rmtree(tmp)
