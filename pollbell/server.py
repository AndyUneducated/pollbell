"""Local web page. Binds to 127.0.0.1 only and refuses requests from other web pages."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .monitor import WEB

MAX_BODY = 4096
FILES = {"/": ("index.html", "text/html"), "/i18n.json": ("i18n.json", "application/json")}


class Handler(BaseHTTPRequestHandler):
    server_version = "pollbell"
    timeout = 10  # a stalled client cannot hold a thread forever

    def reply(self, body, ctype="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        # Host check blocks DNS rebinding; Origin check blocks other sites' pages.
        port = self.server.server_address[1]
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}
                and (origin is None or origin in origins))

    def do_GET(self):
        if not self.allowed():
            return self.reply(b"{}", code=403)
        if self.server.monitor is None:  # still starting
            return self.reply(b"{}", code=503)
        if self.path in FILES:
            name, ctype = FILES[self.path]
            return self.reply((WEB / name).read_bytes(), ctype)
        if self.path == "/api/state":
            return self.reply(json.dumps(self.server.monitor.state()).encode())
        self.reply(b"{}", code=404)

    def do_POST(self):
        # A custom header cannot be sent cross-site without a CORS preflight, which we never allow.
        if not self.allowed() or self.headers.get("X-Pollbell") != "1":
            return self.reply(b"{}", code=403)
        monitor = self.server.monitor
        if monitor is None:
            return self.reply(b"{}", code=503)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, OSError):
            return self.reply(b"{}", code=400)
        if self.path == "/api/check":
            monitor.wake.set()
        elif self.path == "/api/stop":
            monitor.alarm.stop()
        elif self.path == "/api/test-alarm":
            monitor.test_alarm()
        elif self.path == "/api/test-notify":
            monitor.test_notify()
        elif self.path == "/api/notify":
            if not (isinstance(data.get("id"), str) and isinstance(data.get("on"), bool)
                    and monitor.set_notify(data["id"], data["on"])):
                return self.reply(b"{}", code=400)
        else:
            return self.reply(b"{}", code=404)
        self.reply(json.dumps(monitor.state()).encode())

    def log_message(self, *args):
        pass


def make_server(port, monitor=None):
    """Bind first (so a busy port fails before anything else starts); attach the monitor later."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.monitor = monitor
    return server
