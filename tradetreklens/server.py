"""Local dashboard server on 127.0.0.1. Reads files, starts runs in the background; never posts or trades."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from tradetreklens import context, data, memory, research, snapshot

WEB = Path(__file__).resolve().parent / "web"
HOST = "127.0.0.1"
PORT = 8777
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json", ".svg": "image/svg+xml"}


def web_file(url_path: str, web: Path = WEB) -> Path | None:
    rel = unquote(url_path).lstrip("/") or "index.html"
    if rel.startswith("/") or "\\" in rel or ".." in rel.split("/") or "\x00" in rel:
        return None
    root = web.resolve()
    path = (root / rel).resolve()
    if path != root and root not in path.parents:
        return None
    return path if path.is_file() else None


class State:
    def __init__(self, home: Path, provider: str = "auto", live_context: bool = False):
        self.home, self.provider, self.live_context = Path(home), provider, live_context
        self.run: research.Run | None = None
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def status(self) -> dict:
        r = self.run
        base = {"running": False, "stage": "idle", "done": 0, "total": 0, "error": None}
        if r is None:
            return base
        return {**base, **r.status, "board": r.board.snapshot()}

    def start(self, body: dict) -> dict:
        provider = body.get("provider", self.provider)
        workers = body.get("workers", 2)
        limit = body.get("limit")
        if provider not in ("auto", "top", "yahoo", "demo"):
            raise ValueError("provider must be auto, top, yahoo or demo")
        if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 8:
            raise ValueError("workers must be an integer from 1 to 8")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500):
            raise ValueError("limit must be an integer from 1 to 500")
        with self.lock:
            if self.thread and self.thread.is_alive():
                return self.status()
            prov = data.pick(provider, research.paths(self.home)["cache"])
            self.run = research.Run(self.home, prov, workers=workers, limit=limit, context_fn=context.demo if getattr(prov, "name", "") == "demo" and not self.live_context else context.gather)
            self.thread = threading.Thread(target=self._go, daemon=True)
            self.thread.start()
        return self.status()

    def _go(self) -> None:
        try:
            self.run.execute()
        except Exception:  # noqa: BLE001 - kept in run.status for the page
            pass


def make_handler(state: State, web: Path = WEB):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload) -> None:
            self._send(code, json.dumps(payload, ensure_ascii=False).encode(), TYPES[".json"])

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/snapshot":
                snap = snapshot.build(state.home)
                errs = snapshot.validate(snap)
                self._json(500 if errs else 200, {"error": "invalid snapshot", "problems": errs} if errs else snap)
                return
            if u.path == "/api/status":
                self._json(200, state.status())
                return
            if u.path == "/api/memory/search":
                text = (q.get("q") or [""])[0][:200]
                p = research.paths(state.home)["memory_db"]
                if not Path(p).is_file():
                    self._json(200, {"query": text, "hits": []})
                    return
                mem = memory.Memory(p)
                try:
                    self._json(200, {"query": text, "hits": mem.search(text)})
                finally:
                    mem.close()
                return
            if u.path == "/api/survivors.json":
                self._json(200, research.load_json(research.paths(state.home)["survivors"], {"survivors": []}))
                return
            f = web_file(u.path, web)
            if f is None:
                self._json(404, {"error": "not found"})
                return
            self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

        def do_POST(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10_000:
                self._json(413, {"error": "body too large"})
                return
            raw = self.rfile.read(n) if n else b"{}"
            if u.path != "/api/run":
                self._json(404, {"error": "not found"})
                return
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("body must be a JSON object")
                self._json(202, state.start(body))
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})

    return Handler


def serve(home: Path, port: int = PORT, provider: str = "auto", live_context: bool = False) -> None:
    httpd = ThreadingHTTPServer((HOST, port), make_handler(State(home, provider, live_context)))
    print(f"TradeTrekLens http://{HOST}:{port}  (this machine only, paper research)", flush=True)
    httpd.serve_forever()
