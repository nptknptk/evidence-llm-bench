import unittest
from types import SimpleNamespace
from unittest.mock import patch

from evidence_bench.budget import check_budget
from evidence_bench.cli import run


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(
            model=["local"],
            tokenizer="local",
            context_window=5,
            max_tokens=2,
            repeats=1,
            timeout=1,
            max_chars=5000,
            allow_remote=False,
            base_url="http://localhost/v1",
        )

    @patch("evidence_bench.budget.load_tokenizer")
    def test_exact_fit(self, load):
        encode = load.return_value.apply_chat_template
        encode.return_value = [1, 2, 3]
        messages = [{"role": "user", "content": "Привет"}]
        result = check_budget(self.args, {"a": messages})
        self.assertEqual(result["prompt_tokens"], {"a": 3})
        encode.assert_called_once_with(
            messages, tokenize=True, add_generation_prompt=True, return_dict=False
        )

    @patch("evidence_bench.cli.call_model")
    @patch("evidence_bench.budget.load_tokenizer")
    def test_last_case_overflow_prevents_all_requests(self, load, call):
        load.return_value.apply_chat_template.side_effect = [[1], [1, 2, 3, 4]]
        cases = [dict(id=i, field="x", instruction="extract", documents=[]) for i in "ab"]
        with self.assertRaisesRegex(ValueError, "b: 4 prompt"):
            run(self.args, cases)
        call.assert_not_called()

    def test_invalid_options(self):
        for directory, limit, models in [
            (None, 5, ["x"]),
            ("dir", None, ["x"]),
            ("dir", 0, ["x"]),
            ("dir", 5, ["x", "y"]),
        ]:
            with self.subTest(limit=limit, models=models):
                args = SimpleNamespace(tokenizer=directory, context_window=limit, model=models)
                with self.assertRaises(ValueError):
                    check_budget(args, {})

    @patch("evidence_bench.budget.load_tokenizer")
    def test_missing_template(self, load):
        load.return_value.apply_chat_template.side_effect = ValueError()
        with self.assertRaisesRegex(ValueError, "chat template"):
            check_budget(self.args, {"a": []})


class UsageTests(unittest.TestCase):
    def test_partial_usage(self):
        from evidence_bench.core import token_usage

        usage = token_usage(
            [
                {"usage": {"prompt_tokens": 0, "total_tokens": 3}},
                {"usage": {"prompt_tokens": True, "completion_tokens": -1, "total_tokens": 5}},
                {"usage": None},
                {},
            ]
        )
        self.assertEqual(usage["total_tokens"], {"sum": 8, "samples": 2})
        self.assertEqual(usage["prompt_tokens"], {"sum": 0, "samples": 1})
        self.assertEqual(usage["completion_tokens"], {"sum": None, "samples": 0})
