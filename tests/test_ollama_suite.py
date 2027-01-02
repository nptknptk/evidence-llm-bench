"""Loopback integration tests. No Ollama installation, models or credentials needed."""

import hashlib
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tests.ollama_stub import OllamaTestCase
from tools.ollama_suite import main


class LocalSuiteTests(OllamaTestCase):
    def invoke(self, *args):
        self.output = io.StringIO()
        with (
            patch("tools.ollama_suite.time.sleep"),
            redirect_stderr(io.StringIO()),
            redirect_stdout(self.output),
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

    def test_no_thinking_preflight_rejects_an_incompatible_second_model(self):
        self.metadata["scripted-b"] = {"thinking": {"values": [True]}}
        flags = ["--model", "scripted-b", "--prompt-version", "4", "--no-thinking"]
        self.assertEqual(self.invoke(*flags, "--check"), 2)
        self.assertEqual(self.invoke(*flags), 2)
        self.assertFalse(self.out.exists())
        self.assertFalse(any(path == "/api/chat" for path, _ in self.calls))
        self.metadata["scripted-b"]["thinking"]["values"].append(False)
        self.assertEqual(self.invoke(*flags, "--check"), 0)
        self.assertTrue(json.loads(self.output.getvalue())["no_thinking"])

    def test_explicit_dataset_keeps_its_own_fields_and_hash(self):
        source = self.out.parent / "custom.json"
        case = {
            "id": "test-item",
            "field": "shelf",
            "approved": True,
            "instruction": "Which shelf holds the sample?",
            "documents": [{"id": "tag", "paragraphs": ["A green tag."]}],
            "gold": {"found": False, "value": None, "quotes": []},
        }
        source.write_text(json.dumps({"schema_version": 1, "cases": [case]}))
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(self.invoke("--dataset", str(source), "--check"), 0)
        checked = json.loads(self.output.getvalue())
        self.assertEqual(checked["case_count"], 1)
        self.assertEqual(checked["dataset_sha256"], digest)
        self.assertEqual(checked["prompt_version"], "1")
        self.assertNotIn("A green tag.", self.output.getvalue())
        self.assertNotIn(str(source), self.output.getvalue())
        self.assertFalse(self.out.exists())
        self.assertEqual(self.invoke("--dataset", str(source), "--max-chars", "3000"), 0)
        for name in ("setup-1.json", "run-1.json", "comparison.json"):
            result = json.loads((self.out / name).read_bytes())
            self.assertEqual(result["dataset_sha256"], digest)
            if "config" in result:
                self.assertEqual(result["config"]["max_chars"], 3000)
                self.assertEqual(result["config"]["datetime_fields"], [])
                self.assertEqual(result["config"]["integer_range_fields"], [])
                self.assertEqual([r["case_id"] for r in result["rows"]], ["test-item"])
        requests = [body for path, body in self.calls if path == "/v1/chat/completions"]
        self.assertEqual(len(requests), 1)
        self.assertIn("A green tag.", requests[0]["messages"][-1]["content"])
        self.assertNotIn("approved", str(requests[0]))
        self.assertNotIn("test-item", str(requests[0]))
        setup = json.loads((self.out / "setup-1.json").read_bytes())
        self.assertEqual(result["config"]["prompts_sha256"], setup["prompts_sha256"])
        self.assertEqual(checked["prompts_sha256"], setup["prompts_sha256"])
        self.assertEqual(result["prompt_version"], setup["prompt_version"])

    def test_check_validates_request_size_before_server_access(self):
        source = self.out.parent / "oversized.json"
        data = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/synthetic.json").read_bytes()
        )
        data["cases"][0]["instruction"] = "x" * 24001
        source.write_text(json.dumps(data))
        for extra in ([], ["--check"]):
            self.assertEqual(self.invoke("--dataset", str(source), *extra), 2)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.out.exists())

    def test_dataset_changed_during_warmup_stops_before_document_requests(self):
        source = self.out.parent / "editable.json"
        source.write_bytes(
            (Path(__file__).resolve().parents[1] / "examples/synthetic.json").read_bytes()
        )
        self.on_warmup = lambda: source.write_bytes(source.read_bytes() + b"\n")
        self.assertEqual(self.invoke("--dataset", str(source)), 2)
        self.assertFalse(any(path == "/v1/chat/completions" for path, _ in self.calls))
        self.assertEqual(self.active, [])
        self.assertFalse((self.out / "comparison.json").exists())

    def test_unapproved_data_is_rejected_before_server_access(self):
        source = Path(__file__).resolve().parents[1] / "examples/industrial.draft.json"
        for extra in ([], ["--check"]):
            self.assertEqual(self.invoke("--dataset", str(source), *extra), 2)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.out.exists())

    def test_remote_inventory_entries_rejected_before_warmup(self):
        self.inventory[1]["remote_host"] = "https://example.invalid"
        self.assertEqual(self.invoke("--model", "scripted-b"), 2)
        self.assertFalse(any(body is not None for path, body in self.calls))
        self.assertFalse(self.out.exists())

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
        self.assertEqual(set(result["config"]["datetime_fields"]), {"deadline", "срок подачи"})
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
