import base64
import copy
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
from evidence_bench.core import load_dataset
from evidence_bench.review import reconcile
from evidence_bench.review_form import review_form

DRAFT = Path(__file__).resolve().parents[1] / "examples/industrial.draft.json"


class ReviewFormTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.json"
        self.source.write_bytes(DRAFT.read_bytes())
        self.cases, self.digest = load_dataset(self.source, allow_drafts=True)
        self.rows = []
        # Mechanical fixture exercising the wire format, never a human review.
        for i, case in enumerate(self.cases, 1):
            gold = case["gold"]
            self.rows.append(
                {
                    "number": i,
                    "status": "present" if gold["found"] else "absent",
                    "value": gold["value"] or "",
                    "evidence": [
                        {"document_id": q["document_id"], "paragraph": q["paragraph"]}
                        for q in gold["quotes"]
                    ],
                    "note": "",
                }
            )
        self.data = {
            "version": 1,
            "dataset_sha256": self.digest,
            "complete": True,
            "responses": self.rows,
        }

    def invoke(self, *args, status=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            result = main(["validate", "--allow-drafts", "--dataset", str(self.source), *args])
        self.assertEqual(result, status)
        return json.loads(out.getvalue()) if result == 0 else None

    def test_blind_form_and_immutable_inputs(self):
        form = self.root / "new" / "form.html"
        result = self.invoke("--review-form", str(form), "--html-lang", "ru")
        self.assertFalse(result["ready_to_run"])
        html = form.read_text()
        self.assertIn('lang="ru"', html)
        self.assertIn("Независимая проверка", html)
        self.assertIn("Independent document review", review_form(self.cases, self.digest))
        alternate = copy.deepcopy(self.cases)
        for case in alternate:
            self.assertNotIn(case["id"], html)
            case.update(approved=True, id="private", gold=None, notes="private")
            for doc in case["documents"]:
                doc["annotation"] = "private"
        self.assertEqual(html, review_form(alternate, self.digest, "ru"))
        self.invoke("--review-form", str(self.source), status=2)
        form.write_text("keep my work")
        self.invoke("--review-form", str(form), status=2)
        self.assertEqual(form.read_text(), "keep my work")
        self.assertEqual(self.source.read_bytes(), DRAFT.read_bytes())

    def test_source_markup_is_inert_and_script_is_static(self):
        markup = "</script><b>Text & tags</b><script>"
        case = copy.deepcopy(self.cases[0])
        case["instruction"] = markup
        case["documents"][0]["paragraphs"][0] = markup
        html = review_form([case], self.digest)
        self.assertNotIn(markup, html)
        (payload,) = re.findall(
            '<script type="application/json" id="tasks">(.*?)</script>', html, re.S
        )
        data = json.loads(payload)
        self.assertEqual(data["digest"], self.digest)
        self.assertEqual(data["cases"][0]["instruction"], markup)
        self.assertEqual(data["cases"][0]["documents"][0]["paragraphs"][0], markup)
        (script,) = re.findall("<script>(.*?)</script>", html, re.S)
        self.assertIn("<script>" + script + "</script>", review_form(self.cases, self.digest, "ru"))
        sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + sha + "'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("innerHTML", script)

    @patch("evidence_bench.cli.call_model")
    def test_completed_review_is_not_approval(self, call):
        path = self.root / "responses.json"
        path.write_text(json.dumps(self.data))
        result = self.invoke("--review-answers", str(path))
        self.assertFalse(result["ready_to_run"])
        self.assertEqual(result["pending_review"], len(self.cases))
        review = result["review"]
        self.assertEqual(review["requires_discussion"], 0)
        self.assertEqual(review["discussion"], [])
        self.assertEqual(
            review["response_file_sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
        )
        self.assertEqual(self.source.read_bytes(), DRAFT.read_bytes())
        call.assert_not_called()

    def test_flags_issues_without_republishing_review_text(self):
        self.rows[0]["value"] = "private value"
        self.rows[1]["evidence"].append({"document_id": "spec", "paragraph": 0})
        self.rows[2].update(
            status="present",
            value="private value",
            evidence=[{"document_id": "spec", "paragraph": 0}],
        )
        self.rows[3].update(status="unclear", value="", evidence=[], note="private notes")
        self.rows[4]["note"] = "private comments"
        self.rows[7]["evidence"].pop()
        report = reconcile(self.cases, self.digest, json.dumps(self.data).encode())
        self.assertEqual(report["requires_discussion"], 6)
        self.assertEqual([x["number"] for x in report["discussion"]], [1, 2, 3, 4, 5, 8])
        self.assertEqual(
            set(report["reason_counts"]),
            {
                "value_differs",
                "extra_paragraph",
                "presence_differs",
                "reviewer_requests_changes",
                "reviewer_comment",
                "missing_paragraph",
            },
        )
        self.assertNotIn("private", json.dumps(report))

    def test_drafts_malformed_rows_and_stale_reviews_fail(self):
        path = self.root / "responses.json"
        for change in (
            lambda d: d.update(version=True),
            lambda d: d.update(complete=False),
            lambda d: d.update(dataset_sha256="wrong"),
            lambda d: d["responses"].pop(),
            lambda d: d["responses"].reverse(),
            lambda d: d["responses"][0].update(number=True),
            lambda d: d["responses"][0].update(evidence=[]),
            lambda d: d["responses"][0].update(value="  "),
            lambda d: d["responses"][0].update(status="absent"),
            lambda d: d["responses"][2].update(status="unclear"),
            lambda d: d["responses"][0]["evidence"][0].update(paragraph=True),
            lambda d: d["responses"][0]["evidence"][0].update(document_id="missing"),
            lambda d: d["responses"][0]["evidence"][0].update(paragraph=-1),
            lambda d: d["responses"][0]["evidence"][0].update(paragraph=100),
            lambda d: d["responses"][0]["evidence"].extend(d["responses"][0]["evidence"]),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                data = copy.deepcopy(self.data)
                change(data)
                path.write_text(json.dumps(data))
                self.invoke("--review-answers", str(path), status=2)
        path.write_text(json.dumps(self.data))
        self.source.write_bytes(self.source.read_bytes() + b"\n")
        self.invoke("--review-answers", str(path), status=2)
