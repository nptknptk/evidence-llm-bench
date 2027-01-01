import copy
import io
import json
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from evidence_bench.cli import call_model, check_endpoint, main, make_row, parse_json_strict
from evidence_bench.core import load_dataset, prompt, score, summarize
from evidence_bench.ollama import LocalServer

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/synthetic.json"


class ScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.digest = load_dataset(DATA)

    def test_gold_passes_all_cases(self):
        for c in self.cases:
            with self.subTest(case=c["id"]):
                self.assertIn(score(c, c["gold"])["decision"], ("correct", "absent"))

    def test_fabricated_quote_fails(self):
        c = self.cases[0]
        a = copy.deepcopy(c["gold"])
        a["quotes"][0]["text"] = "not in the document"
        self.assertEqual(score(c, a)["decision"], "wrong")

    def test_wrong_paragraph_and_bool_index(self):
        c = self.cases[0]
        a = copy.deepcopy(c["gold"])
        for idx in (0, -1, True, 100):
            a["quotes"][0]["paragraph"] = idx
            self.assertNotEqual(score(c, a)["decision"], "correct")

    def test_correct_quote_wrong_value(self):
        c = self.cases[0]
        a = copy.deepcopy(c["gold"])
        a["value"] = "wrong"
        self.assertEqual(score(c, a)["decision"], "wrong")

    def test_partial_evidence(self):
        c = next(c for c in self.cases if c["id"] == "en-two-sources")
        a = copy.deepcopy(c["gold"])
        a["quotes"].pop()
        r = score(c, a)
        self.assertEqual(r["decision"], "wrong")
        self.assertEqual(r["evidence_covered"], 1)

    def test_missing_and_invalid_answers(self):
        c = self.cases[0]
        self.assertEqual(
            score(c, {"found": False, "value": None, "quotes": []})["decision"], "missed"
        )
        self.assertEqual(
            score(c, {"found": "true", "value": "1", "quotes": []})["decision"], "error"
        )

    def test_gold_not_sent(self):
        c = copy.deepcopy(self.cases[0])
        before = prompt(c)
        c["gold"] = {"private": "DO_NOT_SEND_THIS"}
        self.assertEqual(before, prompt(c))
        self.assertNotIn("DO_NOT_SEND_THIS", str(prompt(c)))

    def test_unapproved_rejected(self):
        c = copy.deepcopy(self.cases[0])
        c["approved"] = False
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text(json.dumps({"schema_version": 1, "cases": [c]}))
            with self.assertRaises(ValueError):
                load_dataset(p)

    def test_metrics_keep_errors(self):
        c = self.cases[0]
        rows = [make_row(c, "x", 0, c["gold"], 1), make_row(c, "x", 1, None, 10, "http_500")]
        s = summarize(rows)[0]
        self.assertEqual(s["accuracy"], 0.5)
        self.assertEqual(s["errors"], 1)
        self.assertEqual(s["p95_ms_parsed"], 1)

    def test_remote_requires_opt_in(self):
        with self.assertRaises(ValueError):
            check_endpoint("https://example.invalid/v1", False)
        self.assertEqual(
            check_endpoint("http://127.0.0.1:1234/v1", False),
            "http://127.0.0.1:1234/v1/chat/completions",
        )

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ValueError):
            parse_json_strict('{"a":1,"a":2}')

    def test_offline_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.json"
            rc = main(
                [
                    "score",
                    "--dataset",
                    str(DATA),
                    "--predictions",
                    str(ROOT / "examples/scripted_predictions.jsonl"),
                    "--output",
                    str(out),
                ]
            )
            self.assertEqual(rc, 0)
            s = json.loads(out.read_text())["summary"][0]
            self.assertEqual(s["n"], 12)
            self.assertEqual(s["errors"], 1)
            self.assertEqual(s["accuracy"], 7 / 12)
            self.assertIsNone(s["p50_ms_parsed"])


class TransportTests(unittest.TestCase):
    def test_http_errors_release_response_streams_without_echoing_bodies(self):
        server = LocalServer(11434)
        for code in (302, 500):
            with self.subTest(code=code):
                stream = io.BytesIO(b"private message")
                err = urllib.error.HTTPError(server.url, code, "reason", {}, stream)
                with patch("urllib.request.OpenerDirector.open", side_effect=err):
                    result = call_model(server.url, "small", [], 10, 3, None)
                self.assertEqual(result[1], f"http_{code}")
                self.assertTrue(stream.closed)
                stream = io.BytesIO(b"private message")
                err = urllib.error.HTTPError(server.url, code, "reason", {}, stream)
                with patch.object(server.opener, "open", side_effect=err):
                    with self.assertRaisesRegex(ValueError, f"HTTP {code}") as captured:
                        server.inventory()
                self.assertNotIn("private message", str(captured.exception))
                self.assertTrue(stream.closed)

    def test_local_api_and_errors(self):
        case = load_dataset(DATA)[0][0]
        received = []
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                requests.append(self.path)
                inp = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append(inp)
                if inp["model"] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/other")
                    self.end_headers()
                    return
                if inp["model"] == "error":
                    self.send_response(500)
                    self.end_headers()
                    return
                elif inp["model"] == "bad":
                    response = {
                        "choices": [
                            {"message": {"content": "not JSON"}, "finish_reason": "length"}
                        ],
                        "usage": {"total_tokens": 128},
                    }
                else:
                    response = {
                        "choices": [
                            {
                                "message": {"content": json.dumps(case["gold"])},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"total_tokens": 12},
                    }
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
            try:
                a, error, ms, usage, finish = call_model(url, "ok", prompt(case), 128, 3, None)
            except PermissionError:
                self.skipTest("local network unavailable")
            self.assertIsNone(error)
            self.assertEqual(a, case["gold"])
            self.assertEqual(usage, {"total_tokens": 12})
            self.assertGreaterEqual(ms, 0)
            self.assertEqual(finish, "stop")
            self.assertEqual(received[0]["model"], "ok")
            redirected = call_model(url, "redirect", prompt(case), 128, 3, "mock-key")
            self.assertEqual(redirected[1], "http_302")
            self.assertNotIn("/other", requests)
            self.assertEqual(call_model(url, "error", prompt(case), 128, 3, None)[1], "http_500")
            bad = call_model(url, "bad", prompt(case), 128, 3, None)
            self.assertEqual(bad[1], "invalid_response")
            self.assertEqual(bad[3:], ({"total_tokens": 128}, "length"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
