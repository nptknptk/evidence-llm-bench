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


class PreflightTests(unittest.TestCase):
    @patch("evidence_bench.cli.call_model")
    @patch("evidence_bench.budget.load_tokenizer")
    def test_validate_only_and_real_run_share_rendered_messages(self, load, call):
        import io
        import json
        import tempfile
        from contextlib import redirect_stderr, redirect_stdout
        from pathlib import Path

        from evidence_bench.cli import main

        case_file = Path(__file__).resolve().parents[1] / "examples/synthetic.json"
        encode = load.return_value.apply_chat_template
        encode.return_value = [1, 2, 3]
        opts = [
            "--dataset",
            str(case_file),
            "--prompt-version",
            "2",
            "--tokenizer",
            "local",
            "--context-window",
            "5",
            "--max-tokens",
            "2",
        ]
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            out = Path(tmp) / "data.json"
            with redirect_stdout(io.StringIO()) as capture:
                self.assertEqual(main(["validate", *opts]), 0)
            config = json.loads(capture.getvalue())
            self.assertEqual(config["token_budget"]["min_remaining"], 0)
            self.assertEqual(len(config["token_budget"]["prompt_tokens"]), 12)
            call.assert_not_called()
            call.return_value = (None, "invalid_response", 3, None, None)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(
                        ["run", *opts, "--model", "local", "--repeats", "1", "--output", str(out)]
                    ),
                    0,
                )
            run_config = json.loads(out.read_text())["config"]
            self.assertEqual(run_config["prompts_sha256"], config["prompts_sha256"])
            self.assertEqual(run_config["token_budget"], config["token_budget"])
            self.assertEqual(call.call_count, 12)
            self.assertEqual(call.call_args_list[0].args[2], encode.call_args_list[0].args[0])

    def test_trusted_local_directory_and_no_custom_code(self):
        import sys
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock

        from evidence_bench.budget import load_tokenizer

        auto = Mock()
        fake = SimpleNamespace(AutoTokenizer=auto)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"transformers": fake}):
            self.assertIs(load_tokenizer(tmp), auto.from_pretrained.return_value)
            auto.from_pretrained.assert_called_once_with(
                str(Path(tmp).resolve()), local_files_only=True, trust_remote_code=False
            )
            auto.from_pretrained.side_effect = OSError("private input")
            with self.assertRaisesRegex(ValueError, "Cannot load local"):
                load_tokenizer(tmp)
        with self.assertRaisesRegex(ValueError, "local directory"):
            load_tokenizer(tmp)

    @patch("evidence_bench.budget.load_tokenizer")
    def test_invalid_tokenizer_results(self, load):
        args = SimpleNamespace(tokenizer="local", context_window=4096, max_tokens=1024)
        for ids in ([], [True], {}, ["42"]):
            load.return_value.apply_chat_template.return_value = ids
            with self.assertRaises(ValueError):
                check_budget(args, {"a": []})
