"""Loopback application tests using only synthetic inputs and a scripted local server."""

import http.client
import json
import threading
from pathlib import Path

from evidence_bench.app import AppServer
from evidence_bench.core import load_dataset
from evidence_bench.workspace import Workspace
from tests.ollama_stub import OllamaTestCase

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class AppTests(OllamaTestCase):
    def setUp(self):
        super().setUp()
        self.workspace = Workspace(ollama_port=self.server.server_port)
        self.app = AppServer(self.workspace, lang="ru")
        self.addCleanup(self.app.server_close)
        thread = threading.Thread(target=self.app.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.app.shutdown)
        self.headers = {
            "Content-Type": "application/json",
            "Origin": self.app.url,
            "X-Evidence-Session": self.app.token,
        }
        self.request = {
            "model": self.inventory[0],
            "version": "2",
            "texts": ["First line\n\nTotal: 640"],
            "field": "Total",
            "instruction": "Digits only",
        }
        self.plan = {"models": self.inventory.copy(), "version": "2", "repeats": 1}

    def send(self, path, body=None, headers=None, status=200):
        c = http.client.HTTPConnection(self.app.host, timeout=5)
        try:
            c.request("GET" if body is None else "POST", path, body=body, headers=headers or {})
            response = c.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, raw[:200])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIsNone(response.headers["Access-Control-Allow-Origin"])
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
            return raw
        finally:
            c.close()

    def post(self, action, data=None, status=200):
        return json.loads(self.send("/api/" + action, json.dumps(data or {}), self.headers, status))

    def finished(self):
        self.workspace.worker.join(5)
        self.assertFalse(self.workspace.worker.is_alive())
        return self.post("status")

    def test_same_origin_and_session_required_even_for_loopback(self):
        self.assertEqual(self.app.server_address[0], "127.0.0.1")
        raw = self.send("/").decode()
        self.assertIn('<html lang="ru"', raw)
        self.assertIn(self.app.token, raw)
        self.assertNotIn("@@", raw)
        self.assertIn(b"initialize()", self.send("/app.js"))
        self.assertIn(b".sheet", self.send("/app.css"))
        self.send("/", headers={"Host": "example.invalid"}, status=403)
        self.send("/api/status", status=404)
        self.send("/../pyproject.toml", status=404)
        self.send("/?document=private", status=404)
        for key in self.headers:
            headers = dict(self.headers)
            del headers[key]
            self.send("/api/extract", b"{}", headers, status=403)
        for key, value in [
            ("Host", "example.invalid"),
            ("Origin", "null"),
            ("Origin", "http://127.0.0.1:99"),
            ("Content-Type", "text/plain"),
            ("X-Evidence-Session", "old"),
        ]:
            self.send("/api/start", b"{}", {**self.headers, key: value}, status=403)
        self.send("/api/start", b'{"a":1,"a":2}', self.headers, status=400)
        self.send("/api/unknown", b"{}", self.headers, status=404)
        self.send("/api/extract", b"{}", {**self.headers, "Content-Length": "1048577"}, status=413)
        self.assertFalse(self.calls)

    def test_occupied_web_port_reports_the_original_bind_error(self):
        with self.assertRaises(OSError):
            AppServer(Workspace(), self.app.server_port)
        self.assertEqual(self.post("status")["phase"], "idle")
        self.assertFalse(self.calls)

    def test_packaged_dataset_and_filtered_inventory(self):
        info = self.post("info")
        cases, digest = load_dataset(EXAMPLES / "synthetic.json")
        self.assertEqual(info["dataset_sha256"], digest)
        self.assertEqual(info["cases"], len(cases))
        self.assertTrue(info["bundled"])
        self.assertNotIn("gold", info)
        self.inventory.extend(
            [
                {"name": "remote", "remote_model": "cloud", "digest": "xyz"},
                {"name": "cloud:1b-cloud", "digest": "xyz"},
                {"name": "unknown"},
                {"name": "vectors", "digest": "xyz", "capabilities": ["embedding"]},
            ]
        )
        result = self.post("models")
        self.assertEqual([m["name"] for m in result["models"]], ["scripted-a", "scripted-b"])
        self.assertEqual(result["excluded"], 4)
        self.assertFalse(any(body for _, body in self.calls))
        with self.assertRaisesRegex(ValueError, "approved"):
            Workspace(EXAMPLES / "industrial.draft.json", self.server.server_port)

    def test_document_defaults_never_trigger_inference_or_change_comparison_settings(self):
        chosen = Workspace(
            ollama_port=self.server.server_port,
            document_model="scripted-b",
            document_version="2",
            document_no_thinking=True,
            document_max_tokens=3000,
        )
        self.assertEqual(
            chosen.info({})["document_defaults"],
            {"model": "scripted-b", "version": "2", "no_thinking": True, "max_tokens": 3000},
        )
        self.assertEqual(chosen.status({}), {"phase": "idle", "results": []})
        self.assertFalse(self.calls)
        with self.assertRaisesRegex(ValueError, "model"):
            Workspace(document_model=" ")
        with self.assertRaisesRegex(ValueError, "positive"):
            Workspace(document_max_tokens=0)

    def test_limit_is_recorded_and_sent_for_every_model_and_extraction(self):
        self.post("start", dict(self.plan, max_tokens=3000))
        state = self.finished()
        self.assertEqual(state["max_tokens"], 3000)
        self.assertEqual([x["max_tokens"] for x in state["results"]], [3000, 3000])
        self.assertIn("Output limit 3000", self.post("report")["html"])
        result = self.post("extract", dict(self.request, max_tokens=1234))
        self.assertEqual(result["max_tokens"], 1234)
        caps = [body["max_tokens"] for path, body in self.calls if path == "/v1/chat/completions"]
        self.assertEqual(caps, [3000] * 24 + [1234])

    def test_invalid_token_limits_fail_before_contacting_ollama(self):
        for value in (None, False, True, 0, -4, 1.5, "2048"):
            self.post("start", dict(self.plan, max_tokens=value), 400)
            self.post("extract", dict(self.request, max_tokens=value), 400)
        self.assertFalse(self.calls)

    def test_only_chat_capable_models_can_receive_text(self):
        self.inventory[0]["capabilities"] = ["embedding"]
        self.inventory[1]["capabilities"] = ["completion", "tools"]
        self.assertEqual([m["name"] for m in self.post("models")["models"]], ["scripted-b"])
        self.post("extract", self.request, 400)
        self.post("start", self.plan, 400)
        self.assertFalse(any(body for _, body in self.calls))

    def test_choose_measured_model_then_extract_with_no_gold(self):
        self.post("start", self.plan)
        state = self.finished()
        self.assertEqual(state["phase"], "complete")
        self.assertEqual(state["done"], 24)
        self.assertEqual(state["results"][0]["passed"], self.post("info")["absent"])
        self.assertEqual(state["results"][0]["absent_attempts"], self.post("info")["absent"])
        self.assertEqual([s["name"] for s in state["results"]], ["scripted-a", "scripted-b"])
        report = self.post("report", {"lang": "ru"})["html"]
        self.assertIn("Результаты извлечения", report)
        self.assertNotIn("127.0.0.1", report)
        self.assertNotIn(self.app.token, report)
        self.assertFalse(self.active)
        self.reply = lambda data: {
            "found": True,
            "value": "640",
            "quotes": [{"document_id": "doc1", "paragraph": 1, "text": "Total: 640"}],
        }
        selected = state["results"][1]
        answer = self.post(
            "extract", {**self.request, "model": selected, "version": selected["version"]}
        )
        self.assertEqual(answer["status"], "cited")
        self.assertEqual(answer["model"], selected["name"])
        self.assertEqual(answer["quotes"][0]["line"], 3)
        self.assertFalse(self.active)
        self.assertEqual(state, self.post("status"))
        self.assertEqual(report, self.post("report", {"lang": "ru"})["html"])
        self.assertNotIn("Total: 640", report)
        prompts = [body for path, body in self.calls if path == "/v1/chat/completions"]
        self.assertEqual(len(prompts), 25)
        for body in prompts:
            task = json.loads(body["messages"][1]["content"])
            self.assertEqual(set(task), {"field", "instruction", "documents"})
        self.assertEqual(prompts[-1]["messages"][0], prompts[0]["messages"][0])
        self.assertEqual(prompts[-1]["max_tokens"], prompts[0]["max_tokens"])
        self.assertEqual(prompts[-1]["max_tokens"], 2048)
        self.assertEqual(prompts[-1]["temperature"], 0)

    def test_no_inference_after_model_change_or_with_remote_alias(self):
        self.inventory[0] = dict(self.inventory[0], digest="replaced")
        for model in (self.inventory[0], dict(self.inventory[0], remote_host="remote")):
            self.inventory[0] = model
            self.assertEqual(self.post("extract", self.request, 400), {"error": "changed"})
            self.assertEqual(self.post("start", self.plan, 400), {"error": "changed"})
        self.assertFalse(any(body for _, body in self.calls))

    def test_drift_before_first_document_rejects_all_tasks(self):
        def replace_model():
            self.inventory[0] = dict(self.inventory[0], digest="new")

        self.on_warmup = replace_model
        self.post("start", self.plan)
        self.assertEqual(self.finished()["phase"], "failed")
        self.assertFalse(
            any(path in ("/v1/chat/completions", "/api/generate") for path, _ in self.calls)
        )
        self.post("report", status=400)

    def test_bad_requests_do_not_reach_server(self):
        for changes in (
            {"models": []},
            {"models": [self.inventory[0]] * 2},
            {"repeats": True},
            {"no_thinking": 1},
            {"version": "0"},
            {"repeats": -1},
            {"models": ["unknown"]},
        ):
            self.post("start", dict(self.plan, **changes), 400)
        for changes in (
            {"texts": [""]},
            {"field": " "},
            {"texts": ["A" * 25000]},
            {"retry_citations": "yes"},
            {"no_thinking": "false"},
            {"version": "4", "retry_citations": True},
            {"version": False},
            {"model": {"name": "scripted-a"}},
            {"texts": [{"path": "file"}]},
        ):
            self.post("extract", dict(self.request, **changes), 400)
        self.assertFalse(self.calls)

    def test_cancel_between_requests_keeps_only_complete_models(self):
        arrived, release = threading.Event(), threading.Event()

        def respond(data):
            if data["model"] == "scripted-b":
                arrived.set()
                release.wait(5)
            return {"found": False, "value": None, "quotes": []}

        self.reply = respond
        self.post("start", self.plan)
        try:
            self.assertTrue(arrived.wait(5))
            self.post("start", self.plan, 409)
            self.post("extract", self.request, 409)
            self.assertEqual(self.post("status")["done"], 12)
            self.post("stop")
        finally:
            release.set()
        state = self.finished()
        self.assertEqual(state["phase"], "cancelled")
        self.assertEqual(state["done"], 13)
        self.assertEqual([row["name"] for row in state["results"]], ["scripted-a"])
        self.assertFalse(self.active)
        report = self.post("report")["html"]
        self.assertIn("scripted-a", report)
        self.assertNotIn("scripted-b", report)
        self.post("start", dict(self.plan, models=[self.inventory[1]]))
        self.assertEqual(self.finished()["phase"], "complete")
        self.assertNotIn("scripted-a", self.post("report")["html"])

    def test_thinking_only_revision_stops_before_warmup_or_document_transfer(self):
        model = self.inventory[1]
        self.metadata[model["name"]] = {"thinking": {"values": [True]}}
        for action, request in (
            ("start", self.plan),
            ("extract", dict(self.request, model=model)),
        ):
            error = self.post(action, dict(request, no_thinking=True), 400)
            self.assertEqual(error, {"error": "thinking_required"})
        self.assertFalse(self.active)
        self.assertTrue(
            all(path in {"/api/tags", "/api/ps", "/api/show"} for path, _ in self.calls)
        )
        self.assertNotIn("Total", str(self.calls))
        self.assertEqual(self.post("status")["phase"], "idle")
        self.metadata[model["name"]]["thinking"]["values"].append(False)
        self.post("start", dict(self.plan, no_thinking=True))
        self.assertEqual(self.finished()["phase"], "complete")

    def test_response_errors_and_elapsed_time_survive_an_entirely_invalid_run(self):
        self.reply = lambda data: {"wrong": "private text"}
        self.post("start", dict(self.plan, version="4"))
        results = self.finished()["results"]
        self.assertEqual(len(results), 2)
        for result in results:
            self.assertEqual(result["error_breakdown"], {"length": 0, "invalid": 12, "request": 0})
            self.assertIsNone(result["p50"])
            self.assertGreater(result["p50_all"], 0)
        report = self.post("report", {"lang": "ru"})["html"]
        self.assertIn("p50 всех попыток", report)
        self.assertIn("Неверный формат", report)
        self.assertNotIn("private text", report)

    def test_real_citations_can_still_produce_false_positives(self):
        self.reply = lambda data: {"sources": [1], "value": "3"}
        self.post("start", dict(self.plan, models=self.inventory[:1], version="4", repeats=3))
        score = self.finished()["results"][0]
        self.assertEqual(score["errors"], 0)
        self.assertEqual(score["absent_attempts"], 3 * self.post("info")["absent"])
        self.assertEqual(score["false_positives"], score["absent_attempts"])

    def test_busy_server_cannot_be_taken_over(self):
        self.active = [self.inventory[1]]
        self.assertEqual(self.post("start", self.plan, 400), {"error": "occupied"})
        self.assertEqual(self.post("extract", self.request, 400), {"error": "occupied"})
        self.assertFalse(any(body for _, body in self.calls))
        self.assertEqual(
            self.post("extract", dict(self.request, model=self.active[0]))["status"], "not_found"
        )
        self.assertEqual(self.active, [self.inventory[1]])
        self.assertFalse(any(path in ("/api/chat", "/api/generate") for path, _ in self.calls))
