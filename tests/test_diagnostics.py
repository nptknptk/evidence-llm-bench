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
        self.assertEqual(s["error_breakdown"], {"length": 1, "invalid": 1, "request": 0})

    def test_all_request_latency_keeps_failures_and_error_groups_do_not_overlap(self):
        case = self.cases[0]
        rows = [
            make_row(case, "a", 0, None, 100, "http_400"),
            make_row(case, "a", 1, None, 200, "connection_or_timeout"),
            make_row(case, "a", 2, None, 300, "invalid_response", None, "length"),
            make_row(case, "a", 3, None, 400, "invalid_response"),
            make_row(case, "a", 4, self.present, 500),
        ]
        summary = summarize(rows)[0]
        self.assertEqual(summary["error_breakdown"], {"length": 1, "invalid": 1, "request": 2})
        self.assertEqual(sum(summary["error_breakdown"].values()), summary["errors"])
        self.assertEqual(summary["p50_ms_parsed"], 500)
        self.assertEqual(summary["p50_ms_all"], 300)


class AlignmentTests(TestCase):
    def setUp(self):
        self.case = load_dataset(DATA)[0][0]
        self.answer = copy.deepcopy(self.case["gold"])

    def test_existing_unrelated_quote_and_duplicate(self):
        repeated = copy.deepcopy(self.answer["quotes"][0])
        repeated["text"] += "  "
        self.answer["quotes"].extend(
            [repeated, {"document_id": "notice", "paragraph": 0, "text": "registration window"}]
        )
        row = make_row(self.case, "m", 0, self.answer)
        self.assertEqual(row["decision"], "correct")
        self.assertEqual((row["quote_valid"], row["quote_total"]), (3, 3))
        self.assertEqual((row["quote_supporting"], row["quote_unique"]), (1, 2))
        summary = summarize([row])[0]
        self.assertEqual(summary["quote_validity"], 1)
        self.assertEqual(summary["evidence_recall"], 1)
        self.assertEqual(summary["evidence_precision"], 0.5)

    def test_one_quote_can_cover_two_spans(self):
        g = self.case["gold"]["quotes"][0]
        self.case["gold"]["quotes"] = [{**g, "text": part} for part in ("closes", "16:30")]
        row = make_row(self.case, "m", 0, self.answer)
        self.assertEqual(row["evidence_covered"], 2)
        self.assertEqual(row["quote_supporting"], 1)
        self.assertEqual(summarize([row])[0]["evidence_precision"], 1)

    def test_short_claim_missing_label_and_no_quotes(self):
        self.answer["quotes"][0]["text"] = "16:30"
        row = make_row(self.case, "m", 0, self.answer)
        self.assertEqual(row["quote_valid"], 1)
        self.assertEqual(summarize([row])[0]["evidence_precision"], 0)
        missing = make_row(self.case, "m", 1, None)
        self.assertIsNone(summarize([missing])[0]["evidence_precision"])
