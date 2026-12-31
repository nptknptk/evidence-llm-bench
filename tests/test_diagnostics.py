import copy
from pathlib import Path
from unittest import TestCase

from evidence_bench.core import load_dataset, schema_issue, score, summarize
from evidence_bench.records import make_row

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


class DiagnosticTests(TestCase):
    def setUp(self):
        self.cases, _ = load_dataset(DATA)
        self.present = self.cases[0]["gold"]
        self.absent = self.cases[1]["gold"]

    def test_schema_errors_keep_decision(self):
        for answer, diagnostic in (
            (None, "answer_shape"),
            ({**self.present, "found": 1}, "found_not_boolean"),
            ({**self.present, "quotes": {}}, "quotes_not_array"),
            ({**self.present, "value": ""}, "missing_value"),
            ({**self.present, "quotes": []}, "missing_quotes"),
            ({**self.present, "quotes": [None]}, "quote_shape"),
            ({**self.absent, "value": "private text"}, "absent_with_value"),
            ({**self.absent, "quotes": self.present["quotes"]}, "absent_with_quotes"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.assertEqual(schema_issue(answer), diagnostic)
                result = score(self.cases[1], answer)
                self.assertEqual(result["error"], "invalid_answer_schema")
                self.assertEqual(result["schema_issue"], diagnostic)
                self.assertNotIn("private text", str(result))

    def test_invalid_extra_quotes_never_pass(self):
        answer = copy.deepcopy(self.present)
        quote = answer["quotes"][0]
        answer["quotes"].extend(
            [
                {**quote, "document_id": "unrelated"},
                {**quote, "paragraph": -1},
                {**quote, "text": "fabricated text"},
            ]
        )
        result = make_row(self.cases[0], "a", 0, answer)
        self.assertEqual(result["quote_valid"], 1)
        self.assertEqual(result["evidence_covered"], 1)
        self.assertEqual(result["decision"], "wrong")
        self.assertEqual(result["quote_issues"][1], {"index": 2, "reason": "invalid_paragraph"})
        self.assertNotIn("fabricated text", str(result))
        self.assertEqual(
            summarize([result])[0]["quote_issue_counts"],
            {"unknown_document": 1, "invalid_paragraph": 1, "text_not_in_paragraph": 1},
        )

    def test_transport_error_is_not_a_schema_failure(self):
        rows = [
            make_row(self.cases[0], "a", 0, None, 50, "invalid_response", None, "length"),
            make_row(self.cases[0], "a", 1, {}),
        ]
        s = summarize(rows)[0]
        self.assertEqual(s["errors"], 2)
        self.assertEqual(s["length_stops"], 1)
        self.assertEqual(s["schema_issue_counts"], {"answer_shape": 1})
