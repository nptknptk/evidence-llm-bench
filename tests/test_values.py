from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import main, make_row
from evidence_bench.core import load_dataset, prompt, score, summarize
from evidence_bench.values import datetime_fields, same_timestamp

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


class TimestampTests(TestCase):
    def test_equivalent_zero_second(self):
        for suffix in ("", "Z", "-03:30", "+02:00"):
            minute = "2024-02-29T17:34"
            self.assertTrue(same_timestamp(minute + suffix, minute + ":00" + suffix))
            self.assertTrue(same_timestamp(minute + ":00" + suffix, minute + suffix))

    def test_preserve_calendar_and_offset(self):
        expected = "2030-02-14T16:30:00+02:00"
        for value in (
            "2030-02-14T16:30",
            "2030-02-14T16:30Z",
            "2030-02-14T14:30+00:00",
            "2030-02-14T16:30-02:00",
            "2030-02-14T16:31+02:00",
            "2030-02-14T16:30:01+02:00",
            "2030-02-15T16:30+02:00",
            "2030-02-14 16:30+02:00",
            "2030-02-14T16:30:00.000+02:00",
            "2030-02-14T16:30+0200",
        ):
            with self.subTest(value=value):
                self.assertFalse(same_timestamp(expected, value))

    def test_midnight_does_not_change_calendar_date(self):
        self.assertFalse(same_timestamp("2030-01-01T24:00", "2030-01-02T00:00:00"))
        self.assertTrue(same_timestamp("2030-01-02T00:00", "2030-01-02T00:00:00"))

    def test_malformed_timestamps_never_equivalent(self):
        for value in (
            "2030-02-29T12:00",
            "2030-01-01T24:00",
            "2030-01-01T12:61",
            "2030-01-01T12:00+00:60",
            "2030-01-01T12:00-24:00",
            "x",
            "",
        ):
            with self.subTest(value=value):
                self.assertFalse(same_timestamp(value, value))


class RepresentationTests(TestCase):
    def setUp(self):
        self.cases, _ = load_dataset(DATA)
        self.case = self.cases[0]
        self.fields = datetime_fields(self.cases, ["deadline", "срок подачи"])
        self.answer = deepcopy(self.case["gold"])
        self.answer["value"] = "2030-02-14T16:30+02:00"

    def test_opt_in_only_and_unchanged_prompt(self):
        before = prompt(self.case)
        for enabled in (set(), {"срок подачи"}, self.fields):
            result = score(self.case, self.answer, datetime_fields=enabled)
            self.assertEqual(result["decision"], "wrong")
            self.assertFalse(result["value_correct"])
            self.assertEqual(
                result["equivalent_decision"], "correct" if "deadline" in enabled else "wrong"
            )
        self.assertEqual(prompt(self.case), before)

    def test_format_does_not_rescue_invalid_quote(self):
        self.answer["quotes"][0]["text"] = "invented"
        row = make_row(self.case, "m", 0, self.answer, fields=self.fields)
        self.assertEqual(row["value_match"], "equivalent")
        self.assertEqual(row["equivalent_decision"], "wrong")
        self.assertEqual(
            row["failure_reasons"], ["datetime_format", "invalid_quote", "incomplete_evidence"]
        )
        self.assertEqual(summarize([row])[0]["format_only"], 0)

    def test_mixed_denominator_and_reasons(self):
        absent = self.cases[1]
        rows = [
            make_row(c, "m", i, answer, fields=self.fields)
            for i, (c, answer) in enumerate(
                (
                    (self.case, self.answer),
                    (self.case, self.case["gold"]),
                    (absent, absent["gold"]),
                    (self.case, absent["gold"]),
                    (absent, self.answer),
                    (self.case, None),
                )
            )
        ]
        summary = summarize(rows)[0]
        self.assertEqual(summary["accuracy"], 2 / 6)
        self.assertEqual(summary["equivalent_accuracy"], 3 / 6)
        self.assertEqual(summary["format_only"], 1)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["failure_counts"]["false_positive"], 1)
        self.assertEqual(summary["failure_counts"]["missed"], 1)

    @patch("evidence_bench.cli.call_model")
    def test_bad_field_stops_preflight(self, call):
        for field in ("unknown", "warranty"):
            rc = main(
                [
                    "run",
                    "--dataset",
                    str(DATA),
                    "--output",
                    "unused.json",
                    "--model",
                    "m",
                    "--datetime-field",
                    field,
                ]
            )
            self.assertEqual(rc, 2)
        call.assert_not_called()
