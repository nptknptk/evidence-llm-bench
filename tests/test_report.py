import base64
import hashlib
import io
import json
import re
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import main
from evidence_bench.report import render_html

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


class ReportTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "report.json"
        self.html = self.root / "report.html"
        self.args = [
            "score",
            "--dataset",
            str(DATA),
            "--predictions",
            str(DATA.with_name("scripted_predictions.jsonl")),
            "--output",
            str(self.output),
            "--include-answers",
        ]

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([*self.args, *args])

    def test_self_contained_report(self):
        self.assertEqual(self.invoke("--html", str(self.html), "--html-lang", "ru"), 0)
        html = self.html.read_text()
        self.assertIn('lang="ru"', html)
        self.assertIn("7/12", html)
        self.assertIn("Без запуска моделей", html)
        self.assertNotIn("С поправкой на формат", html)
        self.assertEqual(html.count("<details "), 12)
        self.assertNotIn("Registration closes", html)
        self.assertNotIn("https://", html)
        (script,) = re.findall("<script>(.*?)</script>", html, re.S)
        sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + sha + "'", html)

    def test_escape_identifiers_and_never_embed_documents(self):
        self.assertEqual(self.invoke(), 0)
        data = json.loads(self.output.read_text())
        bad = '</script><img src=x onerror="alert(1)">'
        data["summary"][0]["model"] = bad
        for row in data["rows"]:
            row["model"] = bad
        data["rows"][0]["case_id"] = bad
        data["config"]["datetime_fields"] = [bad]
        data["config"]["model_notes"] = "PRIVATE-NOTES"
        data["config"]["endpoint"] = "PRIVATE-ENDPOINT"
        data["rows"][0]["answer"] = "PRIVATE-VALUE"
        html = render_html(data)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;img", html)
        self.assertNotIn("PRIVATE-", html)
        self.assertIn("With format rules", html)

    @patch("evidence_bench.cli.call_model")
    def test_distinct_outputs_required_before_inference(self, call):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(
                    [
                        "run",
                        "--model",
                        "m",
                        "--dataset",
                        str(DATA),
                        "--output",
                        str(self.output),
                        "--html",
                        str(self.output),
                    ]
                ),
                2,
            )
        call.assert_not_called()
        self.assertFalse(self.output.exists())
