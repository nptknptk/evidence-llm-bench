import copy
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


class DiffTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dataset = self.root / "source.json"
        self.a = self.root / "first-private.json"
        self.b = self.root / "second-private.json"
        self.output = self.root / "diff.json"
        self.html = self.root / "diff.html"
        self.cases = json.loads(DATA.read_text())["cases"][:2]
        self.cases[0]["id"] = "<case> & one"
        self.dataset.write_text(json.dumps({"schema_version": 1, "cases": self.cases}))
        self.present, self.absent = (c["gold"] for c in self.cases)
        self.wrong = {**self.present, "value": "PRIVATE-WRONG"}
        self.extra = {
            **self.present,
            "quotes": [
                *self.present["quotes"],
                {"document_id": "notice", "paragraph": 0, "text": "registration window"},
            ],
        }

    def write_run(self, path, version, answers, model="m", times=None):
        if times is None:
            times = range(100, 100 + len(answers))
        replies = [
            (answer, None if answer is not None else "http_503", ms, None, "stop")
            for answer, ms in zip(answers, times, strict=True)
        ]
        args = [
            "run",
            "--dataset",
            self.dataset,
            "--model",
            model,
            "--prompt-version",
            version,
            "--repeats",
            str(len(answers) // 2),
            "--output",
            path,
            "--include-answers",
            "--model-notes",
            "PRIVATE-NOTES",
        ]
        with (
            patch("evidence_bench.cli.call_model", side_effect=replies),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(list(map(str, args))), 0)
        return json.loads(path.read_bytes())

    def invoke(self, *extra):
        args = [
            "diff",
            "--dataset",
            self.dataset,
            "--output",
            self.output,
            "--html",
            self.html,
            "--baseline",
            self.a,
            "--candidate",
            self.b,
            *extra,
        ]
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with (
            patch("evidence_bench.cli.call_model") as call,
            redirect_stderr(self.stderr),
            redirect_stdout(self.stdout),
        ):
            status = main(list(map(str, args)))
        call.assert_not_called()
        return status

    def test_equal_totals_can_hide_a_gain_and_loss_on_one_case(self):
        self.write_run(self.a, "2", [self.wrong, self.absent, self.present, self.absent])
        report = self.write_run(self.b, "3", [self.present, self.absent, self.wrong, self.absent])
        report["rows"].reverse()
        report["summary"] = []  # Only the answers and verified grid are authoritative.
        self.b.write_text(json.dumps(report))
        self.assertEqual(self.invoke(), 0)
        data = json.loads(self.output.read_text())
        self.assertEqual(data["config"]["mode"], "diff")
        self.assertEqual(data["config"]["baseline"]["prompt_version"], "2")
        self.assertEqual(data["config"]["candidate"]["prompt_version"], "3")
        self.assertEqual(data["summary"], json.loads(self.stdout.getvalue()))
        s = data["summary"][0]
        self.assertEqual(s["n"], 4)
        self.assertEqual(s["accuracy_delta"], 0)
        self.assertEqual(
            s["transitions"], {"improved": 1, "regressed": 1, "both_pass": 2, "both_fail": 0}
        )
        self.assertEqual(s["cases_with_improvements"], 1)
        self.assertEqual(s["cases_with_regressions"], 1)
        self.assertEqual(s["cases_with_both"], 1)
        self.assertEqual(s["answer_changes"], {"same": 2, "value": 2})
        self.assertIn('class="all improved regressed value"', self.html.read_text())

    def test_optional_gate_reports_a_regression_even_with_a_net_gain(self):
        self.write_run(self.a, "1", [self.present, self.present, self.wrong, self.present])
        self.write_run(self.b, "3", [self.wrong, self.absent, self.present, self.absent])
        self.assertEqual(self.invoke("--fail-on-regression"), 1)
        self.assertTrue(self.html.is_file())
        s = json.loads(self.output.read_text())["summary"][0]
        self.assertEqual(s["accuracy_delta"], 0.5)
        self.assertEqual(s["transitions"]["regressed"], 1)
        self.write_run(self.b, "3", [self.present, self.absent] * 2)
        self.assertEqual(self.invoke("--fail-on-regression"), 0)

    def test_revision_status_uses_structured_records_without_exporting_notes(self):
        def metadata(name, digest):
            return json.dumps({"model": {"id": name, "digest": digest}, "hardware": "PRIVATE"})

        a = self.write_run(self.a, "1", [self.present, self.absent])
        a["config"]["model_notes"] = metadata("m", "a" * 64)
        self.a.write_text(json.dumps(a))
        b = self.write_run(self.b, "2", [self.present, self.absent])
        for note, expected in (
            (metadata("m", "sha256:" + "a" * 64), True),
            (metadata("m", "b" * 64), False),
            (metadata("other", "a" * 64), None),
            (metadata("m", "invalid digest"), None),
            ("{broken", None),
            ("PRIVATE " + "a" * 64, None),
        ):
            with self.subTest(expected=expected):
                b["config"]["model_notes"] = note
                self.b.write_text(json.dumps(b))
                self.assertEqual(self.invoke(), 0)
                out = self.output.read_text()
                html = self.html.read_text()
                self.assertIs(json.loads(out)["config"]["reported_revision_match"]["m"], expected)
                self.assertNotIn("PRIVATE", out + html)
                self.assertNotIn("a" * 64, out + html)
                self.assertEqual("Different model revisions" in html, expected is False)
                self.assertEqual("Unverified model revisions" in html, expected is None)

    def test_presence_extra_context_and_repeats_are_reported_separately(self):
        self.write_run(self.a, "1", [self.extra, self.present] * 2)
        self.write_run(self.b, "3", [self.present, self.absent] * 2)
        self.assertEqual(self.invoke("--html-lang", "ru"), 0)
        data = json.loads(self.output.read_text())
        s = data["summary"][0]
        self.assertEqual(s["transitions"]["improved"], 2)
        self.assertEqual(s["cases_with_improvements"], 1)
        self.assertEqual(s["baseline"]["false_positives"], 2)
        self.assertEqual(s["answer_changes"], {"quotes": 2, "presence": 2})
        self.assertEqual(s["candidate"]["evidence_precision"], 1)
        self.assertEqual(s["accuracy_delta"], 0.5)
        self.assertEqual(data["rows"][0]["baseline"]["quote_unique"], 2)
        self.assertEqual(data["rows"][0]["baseline"]["quote_supporting"], 1)
        self.assertIn("Сравнение прогонов · v1 → v3", self.html.read_text())
        self.assertIn("Только цитаты", self.html.read_text())

    def test_errors_count_against_accuracy_but_have_no_paired_timing(self):
        malformed = {**self.absent, "quotes": self.present["quotes"]}
        self.write_run(
            self.a, "1", [None, self.absent, self.wrong, self.absent], times=[1, 200, 400, 800]
        )
        self.write_run(
            self.b, "2", [self.present, malformed, self.wrong, self.absent], times=[12, 4, 420, 755]
        )
        self.assertEqual(self.invoke(), 0)
        data = json.loads(self.output.read_text())
        s = data["summary"][0]
        self.assertEqual(s["answer_changes"], {"unavailable": 2, "same": 2})
        self.assertEqual(s["baseline"]["accuracy"], 0.5)
        self.assertEqual(s["candidate"]["errors"], 1)
        self.assertEqual(s["paired_latency_samples"], 2)
        self.assertEqual(s["p50_ms_paired_delta"], -45)
        self.assertEqual(data["rows"][0]["baseline"]["reasons"], ["http_503"])
        self.assertEqual(data["rows"][2]["candidate"]["schema_issue"], "absent_with_quotes")
        self.assertIn("Quotes must be empty when absent", self.html.read_text())

    def test_all_failures_and_undefined_metrics(self):
        for path in (self.a, self.b):
            self.write_run(path, "1", [None, None])
        self.assertEqual(self.invoke(), 0)
        s = json.loads(self.output.read_bytes())["summary"][0]
        self.assertEqual(s["transitions"]["both_fail"], 2)
        self.assertIsNone(s["p50_ms_paired_delta"])
        self.assertIsNone(s["candidate"]["p50_ms_parsed"])
        self.assertIsNone(s["baseline"]["evidence_precision"])
        self.assertEqual(s["baseline"]["evidence_recall"], 0)

    def test_multiple_models_and_legacy_hash_disclosure(self):
        c, d = self.root / "c.json", self.root / "d.json"
        old = self.write_run(self.a, "1", [self.absent, self.absent], "m1")
        del old["config"]["prompts_sha256"]
        self.a.write_text(json.dumps(old))
        self.write_run(self.b, "2", [self.wrong, self.absent], "m2")
        self.write_run(c, "1", [self.present, self.absent], "m2")
        self.write_run(d, "2", [self.present, self.absent], "m1")
        self.assertEqual(self.invoke("--baseline", c, "--candidate", d), 0)
        data = json.loads(self.output.read_bytes())
        self.assertEqual(data["config"]["baseline"]["models_without_prompt_hash"], ["m1"])
        self.assertIn("legacy v1", self.html.read_text())
        a, b = data["summary"]
        self.assertEqual((a["model"], a["accuracy_delta"]), ("m1", 0.5))
        self.assertEqual((b["model"], b["accuracy_delta"]), ("m2", -0.5))
        self.assertEqual(a["baseline"]["missed"], 1)

    def test_only_safe_identifiers_metrics_and_hashes_are_exported(self):
        model = 'm</script><img src=x onerror="bad">'
        self.write_run(self.a, "2", [self.wrong, self.absent], model)
        run = self.write_run(self.b, "3", [self.extra, self.absent], model)
        run["created_utc"] = run["benchmark_version"] = "PRIVATE-HEADER"
        for row in run["rows"]:
            row.update(
                usage={"notes": "PRIVATE-USAGE"},
                finish_reason="PRIVATE-REASON",
                failure_reasons=["PRIVATE-REASONS"],
                started_utc="PRIVATE-TIME",
            )
        self.b.write_text(json.dumps(run))
        self.assertEqual(self.invoke(), 0)
        raw = self.output.read_text()
        html = self.html.read_text()
        self.assertIn("&lt;case&gt; &amp; one", html)
        self.assertNotIn("<img", html)
        self.assertEqual(len(re.findall("<script>", html)), 1)
        self.assertIn("script-src 'sha256-", html)
        self.assertIn("value_and_quotes", raw)
        for key in (
            "PRIVATE-",
            "registration window",
            "Registration closes",
            "2030-",
            "127.0.0.1",
            "first-private.json",
            "second-private.json",
            str(self.root),
            '"answer":',
        ):
            self.assertNotIn(key, raw + html + self.stdout.getvalue() + self.stderr.getvalue())
        self.assertIn("Значение и цитаты", render_html(json.loads(raw), "ru"))

    def test_mismatch_and_invalid_saved_results_fail_closed(self):
        self.write_run(self.a, "2", [self.present, self.absent])
        other = self.write_run(self.b, "3", [self.present, self.absent])
        for change in (
            lambda x: x.update(dataset_sha256="changed"),
            lambda x: x["config"].update(prompts_sha256=None),
            lambda x: x["config"].update(max_tokens=20),
            lambda x: x["config"].update(max_chars=5000),
            lambda x: x["config"].update(timeout_seconds=123),
            lambda x: x["config"].update(temperature=1),
            lambda x: x["config"].update(mode="replay"),
            lambda x: x["rows"].pop(),
            lambda x: x["rows"][0].pop("answer"),
            lambda x: x["rows"][0].update(answer=self.absent),
            lambda x: x["rows"].__setitem__(1, x["rows"][0]),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                data = copy.deepcopy(other)
                change(data)
                self.b.write_text(json.dumps(data))
                self.assertEqual(self.invoke(), 2)
                self.assertFalse(self.output.exists() or self.html.exists())

    def test_each_side_requires_one_grid_and_one_prompt(self):
        self.write_run(self.a, "1", [self.present, self.absent])
        self.write_run(self.b, "2", [self.present, self.absent], "other")
        self.assertEqual(self.invoke(), 2)
        self.assertIn("model IDs", self.stderr.getvalue())
        self.assertEqual(self.invoke("--baseline", self.b), 2)
        self.assertIn("different prompts", self.stderr.getvalue())
        self.assertEqual(self.invoke("--baseline", self.a), 2)
        self.assertIn("multiple reports", self.stderr.getvalue())
        self.write_run(self.b, "2", [self.present, self.absent] * 2)
        self.assertEqual(self.invoke(), 2)
        self.assertIn("identical repeats", self.stderr.getvalue())
        self.assertFalse(self.output.exists() or self.html.exists())

    def test_input_aliases_and_drafts_are_never_overwritten(self):
        self.write_run(self.a, "2", [self.present, self.absent])
        self.write_run(self.b, "3", [self.present, self.absent])
        a, b = self.a.read_bytes(), self.b.read_bytes()
        for option, target in (("--output", self.a), ("--html", self.b), ("--html", self.output)):
            self.assertEqual(self.invoke(option, target), 2)
        self.assertEqual((self.a.read_bytes(), self.b.read_bytes()), (a, b))
        self.assertEqual(self.invoke("--dataset", DATA.with_name("industrial.draft.json")), 2)
        self.assertFalse(self.output.exists() or self.html.exists())
