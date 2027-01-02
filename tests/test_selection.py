"""Source selection is a separate protocol, with the original strict scorer."""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase

from evidence_bench import selection
from evidence_bench.cli import main
from evidence_bench.core import load_dataset, prompt, score
from evidence_bench.extract import check_extraction, prepare_extraction
from evidence_bench.records import replay_reports
from tests.ollama_stub import OllamaTestCase

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


def request():
    return prepare_extraction(
        ["\ufeffTitle\n\nOld rate 20%", "  \r\n New rate 15%.\r\n"],
        "rate",
        "Current percentage only",
        version="4",
    )


class SelectionTests(TestCase):
    def test_expansion_preserves_source_order_text_and_original_line_numbers(self):
        case, line_map, _, _ = request()
        reply = {"value": "15%", "sources": [3, 1]}
        answer = selection.expand_selection(case, reply, "stop")
        result = check_extraction(
            answer, {d["id"]: d["paragraphs"] for d in case["documents"]}, line_map
        )
        self.assertEqual(result["status"], "cited")
        self.assertEqual([q["text"] for q in result["quotes"]], [" New rate 15%.", "Title"])
        self.assertEqual([q["line"] for q in result["quotes"]], [2, 1])
        self.assertEqual([q["document_id"] for q in result["quotes"]], ["doc2", "doc1"])
        self.assertTrue(all(q["match"] == "exact" for q in result["quotes"]))

    def test_selection_does_not_establish_relevance(self):
        case = request()[0]
        case["gold"] = selection.expand_selection(case, {"sources": [3], "value": "15%"}, "stop")
        unrelated = selection.expand_selection(case, {"sources": [2], "value": "15%"}, "stop")
        row = score(case, unrelated)
        self.assertEqual(row["decision"], "wrong")
        self.assertEqual(row["quote_valid"], 1)
        self.assertEqual(row["quote_supporting"], 0)
        self.assertEqual(row["failure_reasons"], ["incomplete_evidence"])

    def test_reject_partial_out_of_range_ambiguous_or_malformed_selections(self):
        case = request()[0]
        good = {"sources": [3], "value": "15%"}
        for sources in (
            [],
            1,
            None,
            [True],
            [False],
            ["1"],
            [1.0],
            [1, 0],
            [1, 4],
            [-1],
            [1, 1],
            [[]],
        ):
            with self.subTest(sources=sources):
                self.assertIsNone(
                    selection.expand_selection(case, dict(good, sources=sources), "stop")
                )
        for value in (None, "\0", "", "  ", 22, False, [], {}):
            self.assertIsNone(selection.expand_selection(case, dict(good, value=value), "stop"))
        for bad in (None, [], {}, {"value": ""}, dict(good, text="made up")):
            self.assertIsNone(selection.expand_selection(case, bad, "stop"))
        for finish in ("length", "content_filter", "tool_calls"):
            self.assertIsNone(selection.expand_selection(case, good, finish))
        self.assertEqual(
            selection.expand_selection(case, {"sources": [], "value": ""}, "stop"),
            {"found": False, "quotes": [], "value": None},
        )

    def test_prompt_omits_labels_ids_metadata_and_untrusted_controls(self):
        case, _, prompts, _ = request()
        case.update(id="secret", approved=True, gold={"value": "secret"})
        case["documents"][1]["extra"] = "secret"
        self.assertEqual(prompt(case, "4"), prompts["request"])
        self.assertNotIn("secret", json.dumps(prompts))
        public = json.loads(prompts["request"][1]["content"])
        self.assertEqual([line["source"] for line in public["lines"]], [1, 2, 3])
        self.assertEqual(public["lines"][-1]["text"], " New rate 15%.")
        self.assertNotIn("15%", prompts["request"][0]["content"])


class SelectionIntegrationTests(OllamaTestCase):
    def invoke(self, *args):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return main(list(map(str, args)))

    def test_extract_and_guard(self):
        source = self.out.parent / "test.md"
        source.write_text("Old\n\nFinal cost 15 EUR\n", encoding="utf-8")
        args = (
            "extract",
            "--file",
            source,
            "--field",
            "cost",
            "--model",
            "scripted-a",
            "--ollama-port",
            self.server.server_port,
            "--prompt-version",
            "4",
        )
        self.assertEqual(self.invoke(*args, "--retry-citations"), 2)
        self.assertFalse(self.calls)
        self.reply = lambda data: {"value": "15 EUR", "sources": [2]}
        self.assertEqual(self.invoke(*args), 0)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["quotes"][0]["line"], 3)
        self.assertEqual(result["attempts"][0]["variant"], "source_lines")
        asked = [payload for route, payload in self.calls if route == "/v1/chat/completions"]
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0]["response_format"], selection.FORMAT)
        self.reply = lambda data: {"value": "secret-stuff", "sources": [2, 3]}
        self.assertEqual(self.invoke(*args), 1)
        self.assertNotIn("secret-stuff", self.stdout.getvalue())
        self.assertEqual(json.loads(self.stdout.getvalue())["reason"], "invalid_selection")
        self.assertEqual(self.active, [])

    def test_saved_selection_checked_again_on_replay_and_omitted_by_default(self):
        cases, digest = load_dataset(DATA)
        report = self.out.parent / "run.json"
        args = (
            "run",
            "--base-url",
            f"http://127.0.0.1:{self.server.server_port}/v1",
            "--dataset",
            DATA,
            "--model",
            "scripted-b",
            "--prompt-version",
            "4",
            "--repeats",
            "1",
            "--output",
            report,
        )
        self.reply = lambda data: {"sources": [1], "value": "private-proposal"}
        self.assertEqual(self.invoke(*args), 0)
        self.assertNotIn("private-proposal", report.read_text())
        self.assertEqual(self.invoke(*args, "--include-answers"), 0)
        rows, _, _ = replay_reports([report], cases, digest)
        self.assertEqual(len(rows), len(cases))
        self.assertNotIn("private-proposal", json.dumps(rows))
        saved = report.read_bytes()
        for change in ("value", "sources", "missing", "format"):
            data = json.loads(saved)
            row = data["rows"][0]
            if change == "missing":
                del row["selection"]
            elif change == "format":
                del data["config"]["response_format"]
            else:
                row["selection"][change] = "altered"
            report.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "selection"):
                replay_reports([report], cases, digest)

    def test_explicit_thinking_control_is_recorded_replayed_and_visible_in_diff(self):
        cases, digest = load_dataset(DATA)
        first = self.out.parent / "first.json"
        second = self.out.parent / "second.json"
        change = self.out.parent / "diff.json"
        view = self.out.parent / "diff.html"
        args = (
            "run",
            "--base-url",
            f"http://127.0.0.1:{self.server.server_port}/v1",
            "--dataset",
            DATA,
            "--model",
            "scripted-a",
            "--prompt-version",
            "4",
            "--repeats",
            "1",
            "--include-answers",
        )
        self.reply = lambda data: {"sources": [], "value": ""}
        self.assertEqual(self.invoke(*args, "--output", first), 0)
        regular = self.out.parent / "run.html"
        self.assertEqual(
            self.invoke(*args, "--output", second, "--no-thinking", "--html", regular), 0
        )
        self.assertIn("Requested reasoning effort · none", regular.read_text())
        self.assertIn("Strict pass", regular.read_text())
        calls = [body for route, body in self.calls if route == "/v1/chat/completions"]
        self.assertTrue(all("reasoning_effort" not in p for p in calls[: len(cases)]))
        self.assertTrue(all(p["reasoning_effort"] == "none" for p in calls[len(cases) :]))
        self.assertEqual(len(calls), 2 * len(cases))
        with self.assertRaisesRegex(ValueError, "reasoning"):
            replay_reports([first, second], cases, digest)
        self.assertEqual(
            self.invoke(
                "diff",
                "--baseline",
                first,
                "--candidate",
                second,
                "--dataset",
                DATA,
                "--output",
                change,
                "--html",
                view,
            ),
            0,
        )
        self.assertIn("default → none", view.read_text())
        self.assertIn("copies whole lines", view.read_text())
        self.assertEqual(
            json.loads(change.read_text())["config"]["candidate"]["reasoning_effort"], "none"
        )
        bad = json.loads(second.read_text())
        bad["config"]["reasoning_effort"] = "unknown"
        second.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "reasoning"):
            replay_reports([second], cases, digest)
