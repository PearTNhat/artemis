"""Static server for the test pages plus a tiny state store: the pages POST their state (report.js), the
runner reads it with GET /state?page=<file> and clears it with POST /reset. Local only (127.0.0.1)."""
from __future__ import annotations

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STATE: dict[str, dict] = {}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(Path(__file__).parent), **kw)

    def log_message(self, *a):  # quiet: pages post every 0.7 s
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/state":
            page = (parse_qs(u.query).get("page") or [""])[0]
            return self._json(STATE.get(page, {}))
        return super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # never cached: every run starts from the current file
        super().end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        if self.path == "/state":
            try:
                d = json.loads(raw)
                STATE[str(d.get("page"))] = d
            except ValueError:
                return self._json({"ok": False}, 400)
            return self._json({"ok": True})
        if self.path == "/reset":
            STATE.clear()
            return self._json({"ok": True})
        return self._json({"ok": False}, 404)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
