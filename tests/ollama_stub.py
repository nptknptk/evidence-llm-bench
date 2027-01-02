"""A disposable Ollama API with scripted responses for local integration tests."""

import json
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase


class OllamaTestCase(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "suite"
        self.calls = []
        self.active = []
        self.metadata = {}
        self.on_warmup = None
        self.drift = False
        self.reply = lambda data: {"found": False, "value": None, "quotes": []}
        self.inventory = [
            {"name": name, "digest": "mock-" + name, "details": {"quantization_level": "test"}}
            for name in ("scripted-a", "scripted-b")
        ]
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, obj):
                raw = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                owner.calls.append((self.path, None))
                self.respond(
                    {
                        "/api/tags": {"models": owner.inventory},
                        "/api/version": {"version": "mock"},
                        "/api/ps": {"models": owner.active},
                    }[self.path]
                )

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.calls.append((self.path, data))
                if self.path == "/api/show":
                    self.respond(owner.metadata.get(data["model"], {}))
                elif self.path == "/api/chat":
                    if owner.on_warmup:
                        owner.on_warmup()
                    owner.active = [
                        {**m, "context_length": 4096}
                        for m in owner.inventory
                        if m["name"] == data["model"]
                    ]
                    self.respond({"done": True, "eval_count": 1})
                elif self.path == "/api/generate":
                    owner.active = []
                    self.respond({"done": True})
                elif self.path == "/v1/chat/completions":
                    if owner.drift:
                        owner.active[0]["digest"] = "other"
                    self.respond(
                        {
                            "choices": [
                                {
                                    "message": {"content": json.dumps(owner.reply(data))},
                                    "finish_reason": "stop",
                                }
                            ]
                        }
                    )
                else:
                    self.send_error(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
