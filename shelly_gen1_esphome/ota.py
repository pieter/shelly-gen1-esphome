"""Talk to a Shelly Gen1: identify it, serve it a package, trigger its stock updater, watch the result.

What the stock updater needs from the server (measured, see DESIGN.md): plain HTTP, a Content-Length (no
chunked encoding), and it accepts a plain 200 even though it sends `Range: bytes=0-`.
"""
import base64
import http.server
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API_PORT = 6053   # ESPHome's native API: answers once ESPHome is running and on the network

# Outcomes of flash()
CONVERTED, LEFT_NETWORK, NOT_FETCHED, STILL_STOCK = "converted", "left-network", "not-fetched", "still-stock"


class ShellyError(Exception):
    pass


def split_target(target: str) -> tuple[str, int]:
    """'192.168.0.95' or 'host:8080' -> (host, port)."""
    host, sep, port = target.rpartition(":")
    return (host, int(port)) if sep and port.isdigit() else (target, 80)


def _get(target: str, path: str, auth: str | None = None, timeout: float = 5):
    host, port = split_target(target)
    req = urllib.request.Request(f"http://{host}:{port}{path}")
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    return urllib.request.urlopen(req, timeout=timeout)


def device_info(target: str, auth: str | None = None) -> dict:
    """GET /shelly: {type: 'SHSW-25', mac, fw, auth, ...}."""
    try:
        with _get(target, "/shelly", auth) as r:
            info = json.load(r)
    except (OSError, ValueError) as e:
        raise ShellyError(f"{target}: no Shelly answered on /shelly ({e})") from e
    if "type" not in info:
        raise ShellyError(f"{target}: /shelly has no 'type' field; this is not a Shelly Gen1 on stock firmware")
    return info


def local_address_for(target: str) -> str:
    """This machine's address on the route to the Shelly (no packet is sent)."""
    host, _ = split_target(target)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((host, 80))
        return s.getsockname()[0]


def tcp_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


class PackageServer:
    """Serves one file, /<name>, over HTTP/1.0 and counts what was delivered."""

    def __init__(self, name: str, data: bytes, bind: str = "", port: int = 0):
        self.name, self.data = name, data
        self.requested = 0
        self.complete = False
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer._serve(self, True)

            def do_HEAD(self):
                outer._serve(self, False)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer((bind, port), Handler)
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def _serve(self, h, body: bool) -> None:
        if h.path.split("?")[0] != "/" + self.name:
            h.send_error(404)
            return
        self.requested += 1
        h.send_response(200)
        h.send_header("Content-Type", "application/zip")
        h.send_header("Content-Length", str(len(self.data)))
        h.end_headers()
        if body:
            try:
                h.wfile.write(self.data)
                h.wfile.flush()
                self.complete = True
            except OSError:
                pass

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def trigger(target: str, url: str, auth: str | None = None) -> str:
    """Tell the stock updater to fetch url. Returns the Shelly's answer."""
    try:
        with _get(target, "/ota?url=" + urllib.parse.quote(url, safe=":/"), auth, timeout=10) as r:
            return r.read().decode(errors="replace")[:200]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise ShellyError("the Shelly asks for a login: pass it with --auth user:password "
                              "(or the SHELLY_AUTH environment variable)") from e
        raise ShellyError(f"the Shelly refused the update request: HTTP {e.code}") from e
    except OSError as e:
        raise ShellyError(f"could not reach the Shelly: {e}") from e


def flash(target: str, name: str, data: bytes, *, host: str | None = None, port: int = 0, auth: str | None = None,
          api_port: int = API_PORT, log=print, start_timeout: float = 30, download_timeout: float = 120,
          settle_timeout: float = 180, stock_grace: float = 90) -> str:
    """Serve data as /<name> and trigger the Shelly's stock updater; returns one of the outcome constants."""
    device, _ = split_target(target)
    host = host or local_address_for(target)
    with PackageServer(name, data, port=port) as srv:
        url = f"http://{host}:{srv.port}/{name}"
        log(f"serving {len(data) // 1024} KB at {url}")
        log(f"telling the Shelly to update from it: {trigger(target, url, auth)}")
        t0 = time.time()
        while not srv.complete:
            waited = time.time() - t0
            if not srv.requested and waited > start_timeout:
                log(f"the Shelly did not fetch the package in {start_timeout:.0f} s. Can it reach {host}:{srv.port}? "
                    "(firewall, another network, a container without host networking: try --host/--port)")
                return NOT_FETCHED
            if waited > download_timeout:
                log("the download did not finish")
                return NOT_FETCHED
            time.sleep(0.25)
        log("the Shelly downloaded the package; it now installs it and restarts")
        t1 = time.time()
        while time.time() - t1 < settle_timeout:
            if tcp_open(device, api_port):
                log(f"ESPHome is up at {device}:{api_port}")
                return CONVERTED
            try:
                device_info(target, auth)
                if time.time() - t1 > stock_grace:
                    log(f"the Shelly still answers as stock firmware {stock_grace:.0f} s after the download: "
                        "it did not install the package")
                    return STILL_STOCK
            except ShellyError:
                pass   # offline: restarting
            time.sleep(2)
        log(f"the Shelly left the network but ESPHome did not answer on {device}:{api_port} within "
            f"{settle_timeout:.0f} s")
        return LEFT_NETWORK
