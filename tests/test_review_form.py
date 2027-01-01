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

    @patch("evidence_bench.cli.call_model")
    def test_followup_retains_only_the_reviewers_undisputed_entries(self, call):
        returned = self.root / "answers.json"
        form = self.root / "again.html"
        self.rows[0]["value"] = "value-under-review"
        self.rows[1]["note"] = "note-under-review"
        self.rows[3]["value"] = "  " + self.rows[3]["value"] + "  "
        self.rows[7]["evidence"].reverse()
        original = json.dumps(self.data).encode()
        returned.write_bytes(original)
        summary = self.invoke(
            "--review-answers", str(returned), "--review-followup", str(form), "--html-lang", "ru"
        )
        self.assertEqual(summary["review"], reconcile(self.cases, self.digest, original))
        self.assertTrue(summary["followup_created"])
        self.assertFalse(summary["ready_to_run"])
        self.assertEqual(returned.read_bytes(), original)
        self.assertEqual(self.source.read_bytes(), DRAFT.read_bytes())
        text = form.read_text()
        self.assertIn("Повторная проверка", text)
        self.assertNotIn("under-review", text)
        self.assertNotIn("value_differs", text)
        (payload,) = re.findall(
            '<script type="application/json" id="tasks">(.*?)</script>', text, re.S
        )
        data = json.loads(payload)
        self.assertEqual(data.pop("retained"), [None, None, *self.rows[2:]])
        self.assertEqual(data.pop("parent_review_sha256"), hashlib.sha256(original).hexdigest())
        (blind,) = re.findall(
            '<script type="application/json" id="tasks">(.*?)</script>',
            review_form(self.cases, self.digest),
            re.S,
        )
        expected = json.loads(blind)
        expected["cases"][2:] = [None] * (len(self.rows) - 2)
        self.assertEqual(data, expected)
        call.assert_not_called()

    def test_practice_is_optional_and_independent_of_review_data(self):
        for language, title in (("ru", "Разминка на минуту"), ("en", "One-minute warm-up")):
            html = review_form(self.cases, self.digest, language)
            self.assertIn(title, html)
            practice = html.split('<details class="practice">')[1].split("</details>")[0]
            self.assertEqual(practice.count('class="practice-item"'), 3)
            self.assertEqual(practice.count('data-correct="1"'), 3)
            self.assertEqual(practice.count('role="status"'), 3)
            self.assertNotIn("<input", practice)
            for case in self.cases:
                self.assertNotIn(case["instruction"], practice)

    def test_followup_checks_previous_bytes_and_all_carried_answers(self):
        parent = self.root / "previous.json"
        path = self.root / "updated.json"
        form = self.root / "further.html"
        previous = copy.deepcopy(self.data)
        for i in (1, 4):
            previous["responses"][i]["note"] = "case needs another look"
        parent.write_text(json.dumps(previous))
        self.data["parent_review_sha256"] = hashlib.sha256(parent.read_bytes()).hexdigest()
        self.rows[4]["note"] = "private follow-up comment"
        path.write_text(json.dumps(self.data))
        args = ("--review-answers", str(path))
        self.assertFalse(self.invoke(*args)["review"]["parent_verified"])
        checked = (*args, "--review-parent", str(parent))
        summary = self.invoke(*checked, "--review-followup", str(form))
        self.assertTrue(summary["review"]["parent_verified"])
        self.assertEqual(summary["review"]["requires_discussion"], 1)
        self.assertFalse(summary["ready_to_run"])
        self.assertNotIn("private follow-up comment", form.read_text())
        (raw,) = re.findall(
            '<script type="application/json" id="tasks">(.*?)</script>', form.read_text(), re.S
        )
        data = json.loads(raw)
        self.assertEqual(
            data["parent_review_sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
        )
        self.assertEqual([i for i, case in enumerate(data["cases"]) if case], [4])
        self.assertEqual(data["retained"][1], self.rows[1])
        self.assertIsNone(data["retained"][4])
        # A change in spacing can pass normalized scoring but still alter an earlier response.
        self.rows[0]["value"] += " "
        path.write_text(json.dumps(self.data))
        self.assertEqual(self.invoke(*args)["review"]["requires_discussion"], 1)
        self.invoke(*checked, status=2)
        self.rows[0]["value"] = self.rows[0]["value"].rstrip()
        path.write_text(json.dumps(self.data))
        parent.write_bytes(parent.read_bytes() + b"\n")
        self.invoke(*checked, status=2)

    def test_parent_check_rejects_missing_link_and_completed_or_invalid_parent(self):
        parent = self.root / "earlier.json"
        path = self.root / "current.json"
        path.write_text(json.dumps(self.data))
        parent.write_bytes(path.read_bytes())
        self.invoke("--review-parent", str(parent), status=2)
        args = ("--review-answers", str(path), "--review-parent", str(parent))
        self.invoke(*args, status=2)
        for earlier in (
            self.data,
            dict(self.data, dataset_sha256="changed"),
            dict(self.data, complete=False),
        ):
            parent.write_text(json.dumps(earlier))
            sha = hashlib.sha256(parent.read_bytes()).hexdigest()
            path.write_text(json.dumps(dict(self.data, parent_review_sha256=sha)))
            self.invoke(*args, status=2)

    def test_invalid_parent_hash_is_rejected_even_without_a_parent_file(self):
        path = self.root / "bad.json"
        for value in (None, 42, False, [], "a" * 63, "Z" * 64, "0" * 64 + "\n"):
            with self.subTest(value=value):
                path.write_text(json.dumps(dict(self.data, parent_review_sha256=value)))
                self.invoke("--review-answers", str(path), status=2)

    def test_clean_review_succeeds_without_producing_a_followup(self):
        path = self.root / "responses.json"
        form = self.root / "again.html"
        path.write_text(json.dumps(self.data))
        result = self.invoke("--review-answers", str(path), "--review-followup", str(form))
        self.assertFalse(result["followup_created"])
        self.assertFalse(result["ready_to_run"])
        self.assertFalse(form.exists())

    def test_followup_requires_a_matching_completed_review(self):
        path = self.root / "responses.json"
        form = self.root / "again.html"
        self.invoke("--review-followup", str(form), status=2)
        for data in (
            dict(self.data, complete=False),
            dict(self.data, dataset_sha256="changed"),
        ):
            path.write_text(json.dumps(data))
            self.invoke("--review-answers", str(path), "--review-followup", str(form), status=2)
            self.assertFalse(form.exists())

    def test_followup_cannot_overwrite_review_dataset_or_an_existing_form(self):
        path = self.root / "responses.json"
        form = self.root / "again.html"
        self.rows[0]["note"] = "needs discussion"
        path.write_text(json.dumps(self.data))
        form.write_text("existing work")
        for target in (path, self.source, form):
            with self.subTest(target=target):
                original = target.read_bytes()
                self.invoke(
                    "--review-answers", str(path), "--review-followup", str(target), status=2
                )
                self.assertEqual(target.read_bytes(), original)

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
