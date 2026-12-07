#!/usr/bin/env python3
"""Log the request the Shelly's updater makes (headers, in particular User-Agent), then answer 404.
Usage: header_probe.py <bind ip> <port> <seconds>   (trigger /ota?url=http://<ip>:<port>/x.zip meanwhile)"""
import http.server, sys, threading
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        print(f"{self.command} {self.path} {self.request_version}")
        for k, v in self.headers.items(): print(f"  {k}: {v}")
        sys.stdout.flush()
        self.send_response(404); self.end_headers()
    log_message = lambda *a: None
srv = http.server.HTTPServer((sys.argv[1], int(sys.argv[2])), H)
threading.Timer(float(sys.argv[3]), srv.shutdown).start()
srv.serve_forever()
