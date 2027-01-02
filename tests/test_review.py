import copy
import io
import json
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import main
from evidence_bench.core import load_dataset, score
from evidence_bench.review import worksheet

DRAFT = Path(__file__).resolve().parents[1] / "examples/industrial.draft.json"


class ReviewTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "draft.json"
        self.source.write_bytes(DRAFT.read_bytes())
        self.sheet = self.root / "review.md"

    def test_blind_sheet_and_no_implicit_approval(self):
        before = self.source.read_bytes()
        args = [
            "validate",
            "--dataset",
            str(self.source),
            "--allow-drafts",
            "--review-sheet",
            str(self.sheet),
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(args), 0)
        data = json.loads(output.getvalue())
        self.assertEqual(data["case_count"], 12)
        self.assertEqual(data["pending_review"], 12)
        self.assertEqual(data["document_count"], 18)
        self.assertIs(data["ready_to_run"], False)
        text = self.sheet.read_text()
        self.assertEqual(text.count("## Case "), 12)
        cases, digest = load_dataset(self.source, allow_drafts=True)
        self.assertIn(digest, text)
        for case in cases:
            self.assertNotIn(case["id"], text)
            self.assertIn(case["instruction"], text)
            for doc in case["documents"]:
                for paragraph in doc["paragraphs"]:
                    self.assertIn(paragraph, text)
            self.assertIn(score(case, case["gold"])["decision"], ("correct", "absent"))
        alternate = copy.deepcopy(cases)
        for case in alternate:
            case["gold"] = {"private": "do not reveal"}
            case["approved"] = True
        self.assertEqual(worksheet(alternate, digest), text)
        self.assertEqual(self.source.read_bytes(), before)
        self.sheet.write_text("review in progress")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(args), 2)
        self.assertEqual(self.sheet.read_text(), "review in progress")

    @patch("evidence_bench.cli.call_model")
    def test_drafts_do_not_run(self, call):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["validate", "--dataset", str(self.source)]), 2)
            self.assertEqual(
                main(
                    [
                        "run",
                        "--model",
                        "m",
                        "--dataset",
                        str(self.source),
                        "--output",
                        str(self.sheet),
                    ]
                ),
                2,
            )
        call.assert_not_called()
        self.assertFalse(self.sheet.exists())

    def test_draft_validation_still_checks_every_annotation(self):
        cases = json.loads(self.source.read_bytes())["cases"]
        for mutate in (
            lambda c: c.update(approved=0),
            lambda c: c.pop("approved"),
            lambda c: c.update(field=" "),
            lambda c: c.update(instruction=None),
            lambda c: c.update(documents=[]),
            lambda c: c["documents"].append(None),
            lambda c: c["documents"].append(c["documents"][0]),
            lambda c: c["documents"][0].update(paragraphs=[""]),
            lambda c: c.update(gold={}),
            lambda c: c["gold"].update(found=True, value=None),
            lambda c: c["gold"]["quotes"][0].update(text="fabricated"),
            lambda c: c["gold"]["quotes"].append(c["gold"]["quotes"][0]),
            lambda c: c["gold"]["quotes"][0].update(paragraph=True),
            lambda c: c.update(id=cases[1]["id"]),
        ):
            with self.subTest(line=mutate.__code__.co_firstlineno):
                altered = copy.deepcopy(cases)
                mutate(altered[0])
                self.source.write_text(json.dumps({"schema_version": 1, "cases": altered}))
                with self.assertRaises(ValueError):
                    load_dataset(self.source, allow_drafts=True)
