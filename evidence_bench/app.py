"""Small loopback-only browser application. No document store or remote endpoints."""

from __future__ import annotations

import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from .files import parse_json_strict
from .workspace import Problem, Workspace

_LIMIT = 1024 * 1024
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
_FILES = {
    "/": ("app.html", "text/html"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Evidence"
    sys_version = ""
    timeout = 15

    def log_message(self, *args):
        # Even rejected URLs and request lines may contain private information.
        pass

    def _reply(self, code, body=b"", mime="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", _POLICY)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, code, value):
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._reply(code, raw, "application/json")

    def _local(self):
        return self.headers.get_all("Host") == [self.server.host]

    def do_GET(self):
        if not self._local():
            return self._reply(403)
        if self.path == "/favicon.ico":
            return self._reply(204)
        if self.path not in _FILES:
            return self._reply(404)
        name, mime = _FILES[self.path]
        source = files("evidence_bench").joinpath(name).read_text(encoding="utf-8")
        if name == "app.html":
            source = source.replace("@@SESSION@@", self.server.token).replace(
                "@@LANG@@", self.server.lang
            )
        self._reply(200, source.encode("utf-8"), mime)

    def do_POST(self):
        if (
            not self._local()
            or self.headers.get_all("Origin") != [self.server.url]
            or self.headers.get_all("X-Evidence-Session") != [self.server.token]
            or self.headers.get_content_type() != "application/json"
            or "Transfer-Encoding" in self.headers
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self._reply(403)
        action = self.server.routes.get(self.path)
        if action is None:
            return self._reply(404)
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= _LIMIT:
                return self._json(413, {"error": "too_large"})
            data = parse_json_strict(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, OSError):
            return self._json(400, {"error": "input"})
        try:
            result = action(data)
        except Problem as exc:
            return self._json(409 if str(exc) == "busy" else 400, {"error": str(exc)})
        except Exception:
            return self._json(500, {"error": "internal"})
        self._json(200, result)


class AppServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, workspace, port=0, lang="en"):
        if not 0 <= port <= 65535 or lang not in ("en", "ru"):
            raise ValueError("Invalid app port or language")
        # HTTPServer may call server_close() itself when the requested port is in use.
        self.workspace = workspace
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.host
        self.lang = lang
        self.token = secrets.token_urlsafe(32)
        self.routes = {
            "/api/info": workspace.info,
            "/api/models": workspace.models,
            "/api/start": workspace.start,
            "/api/status": workspace.status,
            "/api/stop": workspace.stop,
            "/api/report": workspace.download,
            "/api/extract": workspace.document,
        }

    def handle_error(self, request, client_address):
        # Browser disconnections must not turn into request or document logs.
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)):
            print("Local request failed.", file=sys.stderr)

    def server_close(self):
        super().server_close()
        self.workspace.close()


def serve(args):
    workspace = Workspace(
        args.dataset,
        args.ollama_port,
        document_model=args.model,
        document_version=args.prompt_version,
        document_max_tokens=args.max_tokens,
        document_no_thinking=args.no_thinking,
    )
    with AppServer(workspace, args.port, args.lang) as server:
        print(f"Evidence LLM Bench · {server.url}/", flush=True)
        print("Ctrl+C · Stop the local app", flush=True)
        try:
            if not args.no_open:
                webbrowser.open(server.url + "/")
            server.serve_forever()
        except KeyboardInterrupt:
            workspace.cancel.set()
    return 0
