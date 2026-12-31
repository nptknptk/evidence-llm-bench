"""Loopback integration tests. No Ollama installation, models or credentials needed."""

import io
import json
import tempfile
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tools.ollama_suite import main


class LocalSuiteTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "suite"
        self.calls = []
        self.active = []
        self.drift = False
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
                if self.path == "/api/chat":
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
                                    "message": {
                                        "content": json.dumps(
                                            {"found": False, "value": None, "quotes": []}
                                        )
                                    },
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

    def invoke(self, *args):
        with (
            patch("tools.ollama_suite.time.sleep"),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            return main(
                [
                    "--port",
                    str(self.server.server_port),
                    "--model",
                    "scripted-a",
                    "--hardware",
                    "mock",
                    "--repeats",
                    "1",
                    "--output-dir",
                    str(self.out),
                    *args,
                ]
            )

    def test_check_does_not_run_or_write(self):
        self.assertEqual(self.invoke("--check"), 0)
        self.assertFalse(self.out.exists())
        self.assertFalse(any(body is not None for path, body in self.calls))

    def test_busy_or_unavailable_server(self):
        self.active = [self.inventory[1]]
        self.assertEqual(self.invoke(), 2)
        self.active = []
        self.assertEqual(self.invoke("--model", "not-installed"), 2)
        self.assertEqual(self.invoke("--model", "scripted-a"), 2)
        self.assertFalse(any(body is not None for path, body in self.calls))
        self.assertFalse(self.out.exists())

    def test_two_runs_join_with_preserved_settings(self):
        self.assertEqual(self.invoke("--model", "scripted-b", "--prompt-version", "2"), 0)
        result = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(result["config"]["models"], ["scripted-a", "scripted-b"])
        self.assertEqual(result["prompt_version"], "2")
        self.assertEqual(len(result["rows"]), 24)
        self.assertTrue(all("answer" not in r for r in result["rows"]))
        self.assertIn("scripted-b", (self.out / "comparison.html").read_text())
        self.assertEqual(
            json.loads((self.out / "setup-1.json").read_text())["model"]["context_window"], 4096
        )
        requests = [body for path, body in self.calls if path == "/v1/chat/completions"]
        self.assertEqual(len(requests), 24)
        self.assertEqual(
            [body["model"] for body in requests], ["scripted-a"] * 12 + ["scripted-b"] * 12
        )
        released = [
            body["model"]
            for path, body in self.calls
            if path == "/api/generate" and body["keep_alive"] == 0
        ]
        self.assertEqual(released, ["scripted-a", "scripted-b"])
        self.assertEqual(self.invoke(), 2)

    def test_changed_revision_blocks_unload_and_comparison(self):
        self.drift = True
        self.assertEqual(self.invoke(), 2)
        self.assertFalse(any(path == "/api/generate" for path, _ in self.calls))
        self.assertFalse((self.out / "comparison.json").exists())
