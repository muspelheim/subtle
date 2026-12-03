"""The UI's local server: static files, an event stream, and a JSON API.

Bound to 127.0.0.1 only. Every API call and the event stream need the
per-launch token, and the Host/Origin must be this server's own, so a web page
open elsewhere can neither read transcripts nor start a recording.
"""

from __future__ import annotations

import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .controller import UnknownAction

WEB = Path(__file__).resolve().parent / "web"
# Not mimetypes: on Windows it reads the registry, where .js is often text/plain,
# and with nosniff WebView2 then refuses to run app.js.
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}


class Server:
    def __init__(self, controller, port: int = 0):
        self.controller = controller
        self.token = secrets.token_urlsafe(24)
        self.clients: set[queue.Queue] = set()
        self.lock = threading.Lock()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.origins = {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}
        self.url = f"http://127.0.0.1:{self.port}/?t={self.token}"
        controller.listeners.append(self.broadcast)

    def start(self) -> None:
        threading.Thread(target=self.httpd.serve_forever, name="http", daemon=True).start()

    def stop(self) -> None:
        self.httpd.shutdown()

    def broadcast(self, event: dict) -> None:
        with self.lock:
            for client in self.clients:
                client.put(event)


def _handler(server: Server):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console quiet
            pass

        def _host_ok(self) -> bool:
            return f"http://{self.headers.get('Host', '')}" in server.origins

        def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            if not self._host_ok():
                return self._send(403, b'{"error":"host"}')
            if url.path == "/events":
                if parse_qs(url.query).get("t", [""])[0] != server.token:
                    return self._send(403, b'{"error":"token"}')
                return self._events()
            name = "index.html" if url.path == "/" else url.path.lstrip("/")
            file = (WEB / name).resolve()
            if WEB not in file.parents or not file.is_file():
                return self._send(404, b'{"error":"not found"}')
            self._send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

        def do_POST(self):
            url = urlparse(self.path)
            if (not self._host_ok() or self.headers.get("Origin") not in server.origins
                    or self.headers.get("X-Subtle-Token") != server.token):
                return self._send(403, b'{"error":"forbidden"}')
            if not url.path.startswith("/api/"):
                return self._send(404, b'{"error":"not found"}')
            try:
                length = int(self.headers.get("Content-Length") or 0)
                args = json.loads(self.rfile.read(length) or b"{}")
                result = server.controller.call(url.path[5:], args)
                self._send(200, json.dumps({"ok": result}, ensure_ascii=False).encode())
            except UnknownAction as e:
                self._send(404, json.dumps({"error": f"no such action {e}"}).encode())
            except Exception as e:
                self._send(200, json.dumps({"error": str(e)}, ensure_ascii=False).encode())

        def _events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            client: queue.Queue = queue.Queue()
            with server.lock:
                server.clients.add(client)
            try:
                while True:
                    try:
                        event = client.get(timeout=15)
                        data = f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    except queue.Empty:
                        data = ": keep-alive\n\n"
                    self.wfile.write(data.encode())
                    self.wfile.flush()
            except OSError:  # the page went away
                pass
            finally:
                with server.lock:
                    server.clients.discard(client)

    return Handler
