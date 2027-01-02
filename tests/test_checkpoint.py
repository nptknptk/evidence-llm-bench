import io
import json
import sqlite3
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import main
from evidence_bench.core import load_dataset

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


class CheckpointTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "progress.sqlite"
        self.out = self.root / "result.json"
        self.dataset = self.root / "dataset.json"
        self.dataset.write_bytes(DATA.read_bytes())
        self.base = [
            "run",
            "--model",
            "a",
            "--model",
            "b",
            "--repeats",
            "2",
            "--dataset",
            str(self.dataset),
            "--output",
            str(self.out),
            "--model-notes",
            "private-setup",
            "--checkpoint",
            str(self.db),
        ]
        self.cases = load_dataset(self.dataset)[0]
        self.reply = (self.cases[0]["gold"], None, 123, {"total_tokens": 40}, "stop")
        self.failure = (None, "http_503", 110, None, None)

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([*self.base, *args])

    def interrupt(self, *args):
        with patch(
            "evidence_bench.cli.call_model",
            side_effect=[self.reply, self.failure, KeyboardInterrupt],
        ):
            self.assertEqual(self.invoke(*args), 130)
        self.assertFalse(self.out.exists())

    def test_resume_and_preserve_failed_attempts_and_order(self):
        self.interrupt()
        self.assertNotIn(b"Registration closes", self.db.read_bytes())
        self.assertNotIn(b"private-setup", self.db.read_bytes())
        with patch("evidence_bench.cli.call_model", return_value=self.reply) as call:
            self.assertEqual(self.invoke("--resume"), 0)
            self.assertEqual(call.call_count, 46)
        result = json.loads(self.out.read_text())
        self.assertEqual(result["config"]["restored_attempts"], 2)
        self.assertEqual(len(result["rows"]), 48)
        self.assertEqual(result["rows"][1]["error"], "http_503")
        self.assertTrue(all("answer" not in row for row in result["rows"]))
        self.assertEqual(result["rows"][2]["case_id"], self.cases[1]["id"])
        self.assertEqual(result["rows"][24]["model"], "b")
        with patch("evidence_bench.cli.call_model") as call:
            self.assertEqual(self.invoke("--resume", "--html", str(self.root / "result.html")), 0)
            call.assert_not_called()
        self.assertEqual(json.loads(self.out.read_text())["summary"], result["summary"])

    def test_incompatible_resume_never_queries_model(self):
        self.interrupt()
        with patch("evidence_bench.cli.call_model") as call:
            self.assertEqual(self.invoke(), 2)
            for args in (
                ["--include-answers"],
                ["--repeats", "1"],
                ["--datetime-field", "deadline"],
                ["--model-notes", "changed"],
                ["--max-tokens", "16"],
            ):
                with self.subTest(args=args):
                    self.assertEqual(self.invoke("--resume", *args), 2)
            self.dataset.write_bytes(DATA.read_bytes() + b"\n")
            self.assertEqual(self.invoke("--resume"), 2)
            call.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_explicit_timeout_matches_an_implicit_checkpoint(self):
        self.interrupt()
        with patch("evidence_bench.cli.call_model", return_value=self.reply) as call:
            self.assertEqual(self.invoke("--resume", "--timeout", "180.0"), 0)
            self.assertEqual(call.call_count, 46)
        self.assertEqual(json.loads(self.out.read_text())["config"]["restored_attempts"], 2)

    def test_implicit_timeout_matches_an_explicit_checkpoint(self):
        self.interrupt("--timeout", "180")
        with patch("evidence_bench.cli.call_model", return_value=self.reply) as call:
            self.assertEqual(self.invoke("--resume"), 0)
            self.assertEqual(call.call_count, 46)

    def test_resuming_never_rounds_a_fractional_timeout(self):
        self.interrupt("--timeout", "180.125")
        with patch("evidence_bench.cli.call_model", return_value=self.reply) as call:
            for args in ([], ["--timeout", "180.12"], ["--timeout", "180.13"]):
                with self.subTest(args=args):
                    self.assertEqual(self.invoke("--resume", *args), 2)
            call.assert_not_called()
            self.assertEqual(self.invoke("--resume", "--timeout", "180.125"), 0)
            self.assertEqual(call.call_count, 46)

    def test_missing_corrupt_or_concurrent_checkpoint(self):
        with patch("evidence_bench.cli.call_model") as call:
            self.assertEqual(self.invoke("--resume"), 2)
            self.assertFalse(self.db.exists())
            call.assert_not_called()
        self.interrupt("--include-answers")
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.execute("BEGIN IMMEDIATE")
        with patch("evidence_bench.cli.call_model") as call:
            self.assertEqual(self.invoke("--resume", "--include-answers"), 2)
            db.execute("DELETE FROM attempts WHERE ordinal=0")
            db.commit()
            self.assertEqual(self.invoke("--resume", "--include-answers"), 2)
            call.assert_not_called()

    @patch("evidence_bench.cli.call_model")
    def test_database_and_sqlite_sidecars_are_reserved(self, call):
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = self.db.with_name(self.db.name + suffix)
            for flag in ("--output", "--html"):
                with self.subTest(path=path, flag=flag):
                    self.assertEqual(self.invoke(flag, str(path)), 2)
                    self.assertFalse(path.exists())
                    self.assertFalse(self.db.exists())
            if suffix:
                path.write_bytes(b"existing data")
                self.assertEqual(self.invoke(), 2)
                self.assertEqual(path.read_bytes(), b"existing data")
                path.unlink()
        call.assert_not_called()
        self.assertEqual(set(self.root.iterdir()), {self.dataset})

    def test_saved_answers_are_replayable(self):
        self.interrupt("--include-answers")
        with patch("evidence_bench.cli.call_model", return_value=self.reply):
            self.assertEqual(self.invoke("--resume", "--include-answers"), 0)
        data = json.loads(self.out.read_text())
        self.assertEqual(data["rows"][0]["answer"], self.cases[0]["gold"])
        self.assertIsNone(data["rows"][1]["answer"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(
                    [
                        "compare",
                        "--dataset",
                        str(self.dataset),
                        "--report",
                        str(self.out),
                        "--output",
                        str(self.root / "replayed.json"),
                    ]
                ),
                0,
            )
