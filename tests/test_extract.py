"""Document checks do not require a benchmark, gold, API keys, or network access."""

import io
import json
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import main
from evidence_bench.extract import check_extraction, prepare_extraction
from evidence_bench.ollama import LocalServer


class ExtractionTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "private.txt"
        self.file.write_bytes(b"\xef\xbb\xbfOffer\r\n\r\nFinal price: 250 USD\r\n")
        self.output = self.root / "answer.json"
        self.quote = {"document_id": "doc1", "paragraph": 1, "text": "Final price: 250 USD"}
        self.present = {"found": True, "value": "250 USD", "quotes": [self.quote]}
        self.absent = {"found": False, "value": None, "quotes": []}
        self.model = {"name": "small:1b", "digest": "rev-a", "details": {}}
        self.active = []
        self.inventory = [self.model]
        self.posts = []

        def api(route, data=None):
            if data is not None:
                self.posts.append(route)
            if route == "tags":
                return {"models": self.inventory}
            if route == "ps":
                return {"models": self.active}
            if route == "chat":
                self.active = [self.model]
                return {"done": True}
            self.assertEqual(route, "generate")
            self.assertEqual(data["keep_alive"], 0)
            self.active = []
            return {"done": True}

        for name, mock in [
            ("api", patch.object(LocalServer, "api", side_effect=api)),
            (
                "call",
                patch(
                    "evidence_bench.extract.call_model",
                    return_value=(self.present, None, 45, None, "stop"),
                ),
            ),
        ]:
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)

    def invoke(self, *args):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return main(
                [
                    "extract",
                    "--model",
                    "small:1b",
                    "--file",
                    str(self.file),
                    "--field",
                    "price",
                    *map(str, args),
                ]
            )

    def test_cli_valid_quotes_and_source_lines(self):
        self.assertEqual(
            self.invoke("--instruction", "Final price only", "--prompt-version", "2"), 0
        )
        data = json.loads(self.stdout.getvalue())
        self.assertEqual(data["status"], "cited")
        self.assertEqual(data["model_digest"], "rev-a")
        self.assertEqual(data["value"], "250 USD")
        self.assertEqual(data["quotes"], [{**self.quote, "line": 3, "match": "exact"}])
        self.assertNotIn("accuracy", data)
        self.assertNotIn("Offer", self.stdout.getvalue())
        self.assertEqual(self.posts, ["chat", "generate"])
        self.assertFalse(self.active)
        endpoint, model, msgs, tokens, timeout, key = self.call.call_args.args
        self.assertEqual(endpoint, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertEqual((model, tokens, timeout, key), ("small:1b", 2048, 180, None))
        self.assertEqual(
            json.loads(msgs[1]["content"]),
            {
                "field": "price",
                "instruction": "Final price only",
                "documents": [{"id": "doc1", "paragraphs": ["Offer", self.quote["text"]]}],
            },
        )
        self.assertNotIn(str(self.file), str(msgs))

    def test_reuse_selected_model_and_save_only_on_request(self):
        self.active = [self.model]
        other = self.root / "other.md"
        other.write_text("   \n\nСтоимость  17 ₽\n", encoding="utf-8")
        quote = {"document_id": "doc2", "paragraph": 0, "text": "Стоимость 17 ₽"}
        self.call.return_value = (
            dict(self.present, value="17 ₽", quotes=[quote]),
            None,
            2,
            {},
            "stop",
        )
        self.assertEqual(self.invoke("--file", other, "--output", self.output), 0)
        self.assertFalse(self.stdout.getvalue())
        data = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(data["quotes"], [{**quote, "line": 3, "match": "normalized"}])
        self.assertEqual(self.active, [self.model])
        self.assertEqual(self.posts, [])

    def test_no_result_differs_from_failure(self):
        for answer, error, finish, reason in [
            (self.absent, None, "stop", None),
            (self.present, None, "length", "length"),
            (self.absent, None, "filter", "incomplete_response"),
            ({**self.absent, "quotes": [self.quote]}, None, "stop", "absent_with_quotes"),
            (None, "invalid_response", None, "invalid_response"),
            (None, "connection_or_timeout", None, "connection_or_timeout"),
        ]:
            with self.subTest(reason=reason):
                self.call.return_value = (answer, error, 0, None, finish)
                self.assertEqual(self.invoke(), int(reason is not None))
                data = json.loads(self.stdout.getvalue())
                self.assertEqual(data["status"], "invalid" if reason else "not_found")
                self.assertEqual(data["reason"], reason)
                self.assertIsNone(data["value"])
                self.assertEqual(data["quotes"], [])
                self.assertFalse(self.active)

    def test_any_unverified_quote_withholds_the_value(self):
        for edits, issue in [
            ({"text": "made up"}, "text_not_in_paragraph"),
            ({"paragraph": -1}, "invalid_paragraph"),
            ({"paragraph": True}, "quote_shape"),
            ({"document_id": "outside"}, "unknown_document"),
        ]:
            with self.subTest(issue=issue):
                result = check_extraction(
                    dict(self.present, quotes=[self.quote, dict(self.quote, **edits)]),
                    {"doc1": ["Offer", self.quote["text"]]},
                    {"doc1": [1, 3]},
                )
                self.assertEqual(
                    result, {"status": "invalid", "value": None, "quotes": [], "reason": issue}
                )

    def test_explicit_citation_retry_has_no_prior_answer_and_reports_both_attempts(self):
        wrong = dict(self.present, quotes=[dict(self.quote, paragraph=0, text="INVENTED WORDS")])
        self.call.side_effect = [
            (wrong, None, 7, None, "stop"),
            (self.present, None, 5, None, "stop"),
        ]
        self.assertEqual(self.invoke("--retry-citations"), 0)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["value"], "250 USD")
        self.assertEqual(result["quotes"][0]["line"], 3)
        self.assertEqual(result["elapsed_ms"], 12)
        first, retry = result["attempts"]
        self.assertEqual(first["reason"], "text_not_in_paragraph")
        self.assertEqual(retry["variant"], "numbered_v1")
        self.assertNotEqual(first["prompts_sha256"], retry["prompts_sha256"])
        self.assertNotIn("INVENTED WORDS", self.stdout.getvalue())
        messages = self.call.call_args_list[-1].args[2]
        self.assertNotIn("INVENTED WORDS", str(messages))
        self.assertEqual(
            json.loads(messages[1]["content"])["documents"][0]["paragraphs"],
            [{"number": 0, "text": "Offer"}, {"number": 1, "text": self.quote["text"]}],
        )
        self.assertEqual(self.posts, ["chat", "generate"])

    def test_retry_cannot_override_a_conflict_or_use_unchecked_text(self):
        wrong = dict(self.present, quotes=[dict(self.quote, paragraph=9)])
        for final, reason in [
            (self.absent, "inconsistent_retry"),
            (dict(self.present, value="different value"), "inconsistent_retry"),
            (wrong, "invalid_paragraph"),
            (None, "answer_shape"),
        ]:
            with self.subTest(reason=reason):
                self.call.reset_mock()
                self.call.side_effect = [
                    (wrong, None, 1, None, "stop"),
                    (final, None, 2, None, "stop"),
                ]
                self.assertEqual(self.invoke("--retry-citations"), 1)
                result = json.loads(self.stdout.getvalue())
                self.assertEqual(self.call.call_count, 2)
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["status"], "invalid")
                self.assertIsNone(result["value"])
                self.assertEqual(result["quotes"], [])
                self.assertNotIn("different value", self.stdout.getvalue())

    def test_retry_respects_budget_and_is_not_used_for_other_errors(self):
        wrong = dict(self.present, quotes=[dict(self.quote, document_id="other")])
        messages = prepare_extraction(["Offer\n\nFinal price: 250 USD"], "price")[2]["request"]
        limit = sum(len(m["content"]) for m in messages)
        for flags, reply, status in [
            ([], wrong, 1),
            (["--retry-citations", "--max-chars", limit], wrong, 1),
            (["--retry-citations"], self.present, 0),
            (["--retry-citations"], self.absent, 0),
            (["--retry-citations"], None, 1),
        ]:
            with self.subTest(flags=flags, reply=reply):
                self.call.reset_mock()
                self.call.return_value = (reply, None, 3, None, "stop")
                self.assertEqual(self.invoke(*flags), status)
                result = json.loads(self.stdout.getvalue())
                self.assertEqual(len(result["attempts"]), 1)
                self.assertEqual(self.call.call_count, 1)
                self.assertEqual(
                    result.get("retry_skipped"), "prompt_budget" if "--max-chars" in flags else None
                )

    def test_unsafe_or_unavailable_model_never_receives_text(self):
        for name, changes in [
            ("small:1b", {"remote_host": "https://example.invalid"}),
            ("small:1b", {"capabilities": ["embedding"]}),
            ("small:1b", {"remote_model": "cloud"}),
            ("x:cloud", {}),
            ("x:large-cloud", {}),
            ("small:1b", {"digest": ""}),
            ("other", {}),
        ]:
            with self.subTest(name=name, changes=changes):
                self.inventory = [dict(self.model, name=name, **changes)]
                self.assertEqual(self.invoke("--model", name if name != "other" else "small:1b"), 2)
        self.inventory = [self.model, self.model]
        self.assertEqual(self.invoke(), 2)
        self.inventory = [self.model]
        self.active = [dict(self.model, digest="rev-b")]
        self.assertEqual(self.invoke(), 2)
        self.assertEqual(self.posts, [])
        self.call.assert_not_called()

    def test_invalid_input_rejected_before_inventory_or_output(self):
        raw = self.file.read_bytes()
        for options in [
            ("--max-chars", "32"),
            ("--max-chars", "-1"),
            ("--max-tokens", "0"),
            ("--output", self.file),
            ("--field", "   "),
            ("--ollama-port", "70000"),
            ("--context-window", "1024"),
        ]:
            with self.subTest(args=options):
                self.assertEqual(self.invoke(*options), 2)
        self.assertEqual(raw, self.file.read_bytes())
        for data in (b"", b"\r\n \t", b"X\x00Y", b"\xff"):
            self.file.write_bytes(data)
            self.assertEqual(self.invoke(), 2)
        self.api.assert_not_called()
        self.call.assert_not_called()

    def test_validation_of_text_inputs(self):
        for bad in (None, [], "doc", [None], ["", "not empty"], ["ok", "  "]):
            with self.assertRaises(ValueError):
                prepare_extraction(bad, "field")
