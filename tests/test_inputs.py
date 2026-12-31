import io
import json
import os
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from evidence_bench.cli import check_endpoint, main
from evidence_bench.core import load_dataset
from evidence_bench.files import atomic_write, check_output, parse_json_strict, prepare_outputs

DATA = Path(__file__).resolve().parents[1] / "examples/synthetic.json"


class FileTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source.json"
        self.src.write_bytes(DATA.read_bytes())

    def test_strict_json(self):
        for text in ['{"a":1,"a":2}', "NaN", "Infinity", "-1e500", '"\\ud800"', "[" * 2000]:
            with self.subTest(text=text[:16]), self.assertRaises(ValueError):
                parse_json_strict(text)
        self.assertEqual(parse_json_strict('"\\ud83d\\udc0d"'), "🐍")

    def test_dataset_duplicate_keys_and_invalid_version(self):
        for replace in (
            '"schema_version": 1, "schema_version": 1',
            '"schema_version": true',
            '"schema_version": 1.0',
        ):
            self.src.write_text(DATA.read_text().replace('"schema_version": 1', replace))
            with self.assertRaises(ValueError):
                load_dataset(self.src)

    def test_input_cannot_be_its_own_output(self):
        link = self.root / "link"
        link.symlink_to(self.src)
        second = self.root / "hardlink"
        os.link(self.src, second)
        for out in (link, second, self.src, self.root):
            with self.assertRaises(ValueError):
                check_output(out, [self.src])
        self.assertEqual(self.src.read_bytes(), DATA.read_bytes())

    def test_new_output_aliases_follow_the_destination_filesystem(self):
        for left, right in (("summary", "SUMMARY"), ("résultats", "re\u0301sultats")):
            with self.subTest(left=left):
                # Detect volume semantics independently. Both names below
                # the new subdirectory are absent when preflight runs.
                (self.root / left).touch()
                aliases = (self.root / right).exists()
                folder = self.root / ("new-" + left)
                paths = [folder / left, folder / right]
                if aliases:
                    with self.assertRaisesRegex(ValueError, "distinct"):
                        prepare_outputs(paths, [self.src])
                    self.assertFalse(folder.exists())
                else:
                    prepare_outputs(paths, [self.src])
                    self.assertEqual(list(folder.iterdir()), [])
                self.assertFalse(any(path.exists() for path in paths))

    @patch("evidence_bench.cli.call_model")
    def test_file_directory_conflicts_fail_before_inference(self, call):
        parent = self.root / "new"
        child = parent / "nested" / "report"
        for left, right in ((parent, child), (child, parent), (parent, parent)):
            with self.subTest(left=left, right=right), redirect_stderr(io.StringIO()):
                self.assertEqual(
                    main(
                        [
                            "run",
                            "--model",
                            "m",
                            "--dataset",
                            str(self.src),
                            "--output",
                            str(left),
                            "--html",
                            str(right),
                        ]
                    ),
                    2,
                )
                self.assertEqual(set(self.root.iterdir()), {self.src})
        call.assert_not_called()

    def test_output_under_symlinked_directory_is_checked_together(self):
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            prepare_outputs([link / "future" / "name", self.root / "future"], [self.src])
        self.assertFalse((link / "future").exists())

    def test_valid_sibling_reports_share_a_new_directory(self):
        reports = self.root / "new" / "reports"
        json_file, html_file = reports / "test.json", reports / "test.html"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(
                    [
                        "score",
                        "--dataset",
                        str(self.src),
                        "--predictions",
                        str(DATA.with_name("scripted_predictions.jsonl")),
                        "--output",
                        str(json_file),
                        "--html",
                        str(html_file),
                    ]
                ),
                0,
            )
        self.assertEqual(json.loads(json_file.read_text())["summary"][0]["n"], 12)
        self.assertIn("<!doctype html>", html_file.read_text())
        self.assertEqual(set(reports.iterdir()), {json_file, html_file})

    def test_atomic_write(self):
        out = self.root / "output.json"
        atomic_write(out, "original")
        with (
            patch("evidence_bench.files.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            atomic_write(out, "replacement")
        self.assertEqual(out.read_text(), "original")
        self.assertEqual(set(self.root.iterdir()), {out, self.src})
        if os.name == "posix":
            self.assertEqual(out.stat().st_mode & 0o077, 0)

    def test_prediction_with_missing_answer_is_not_explicit_null(self):
        predictions = self.root / "input.jsonl"
        example = DATA.with_name("scripted_predictions.jsonl")
        rows = [json.loads(line) for line in example.read_text().splitlines()]
        del rows[0]["answer"]
        predictions.write_text("\n".join(map(json.dumps, rows)))
        out = self.root / "out.json"
        args = [
            "score",
            "--dataset",
            str(DATA),
            "--predictions",
            str(predictions),
            "--output",
            str(out),
        ]
        self.assertEqual(main(args), 2)
        self.assertFalse(out.exists())
        rows[0]["answer"] = None
        predictions.write_text("\n".join(map(json.dumps, rows)))
        self.assertEqual(main(args), 0)
        self.assertEqual(json.loads(out.read_text())["summary"][0]["errors"], 2)


class TransportOptionsTests(TestCase):
    def test_invalid_urls(self):
        for base in (
            "http://@localhost",
            "http://localhost:90000",
            "http://localhost:0",
            "http://localhost/?",
            "http://localhost/a b",
            "http://localhost/#",
            "http://localhost:bad",
            "http://localhost/\nabc",
        ):
            with self.subTest(base=base), self.assertRaises(ValueError):
                check_endpoint(base, True)

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "LOCAL_KEY": "test-local"})
    @patch("evidence_bench.cli.call_model", return_value=(None, "http_403", 1, None, None))
    def test_credentials_are_scoped(self, call):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output.json"
            args = [
                "run",
                "--model",
                "m",
                "--repeats",
                "1",
                "--dataset",
                str(DATA),
                "--output",
                str(out),
            ]
            for extra, expected in (
                ([], None),
                (["--api-key-env", "LOCAL_KEY"], "test-local"),
                (["--base-url", "https://example.invalid", "--allow-remote"], "test-key"),
            ):
                call.reset_mock()
                self.assertEqual(main(args + extra), 0)
                self.assertEqual(call.call_count, 12)
                self.assertTrue(all(c.args[-1] == expected for c in call.call_args_list))
                self.assertNotIn("test-key", out.read_text())
                self.assertNotIn("test-local", out.read_text())

    @patch("evidence_bench.cli.call_model")
    def test_timeout_and_model_preflight(self, call):
        with tempfile.TemporaryDirectory() as tmp:
            for timeout, model in (("nan", "m"), ("inf", "m"), ("0", "m"), ("1", "  ")):
                self.assertEqual(
                    main(
                        [
                            "run",
                            "--model",
                            model,
                            "--dataset",
                            str(DATA),
                            "--timeout",
                            timeout,
                            "--output",
                            str(Path(tmp) / "out"),
                        ]
                    ),
                    2,
                )
        call.assert_not_called()
