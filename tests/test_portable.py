import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from zipfile import ZipFile

from tools.build_app import ROOT, build


class PortableTests(TestCase):
    def test_skill_wraps_the_same_application_and_only_the_public_guide(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            app, skill = folder / "base.pyz", folder / "skill.zip"
            build(app)
            build(skill, skill=True)
            with self.assertRaises(FileExistsError):
                build(skill, skill=True)
            with ZipFile(skill) as package:
                guide = "document-evidence/SKILL.md"
                script = "document-evidence/scripts/evidence-bench.pyz"
                self.assertEqual(package.namelist(), [guide, script])
                self.assertEqual(package.read(guide), (ROOT / "integrations" / guide).read_bytes())
                self.assertEqual(package.read(script), app.read_bytes())
                package.extractall(folder)
            for action in ("extract", "mcp"):
                result = subprocess.check_output(
                    [sys.executable, "-I", str(folder / script), action, "--help"], cwd=folder
                )
                self.assertIn(b"--prompt-version", result)

    def test_isolated_archive_contains_only_public_runtime_and_one_example(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            app = folder / "bench.pyz"
            build(app)
            with self.assertRaises(FileExistsError):
                build(app)
            with ZipFile(app) as package:
                files = set(package.namelist())
                self.assertEqual(
                    {name for name in files if name.endswith(".json")},
                    {"evidence_bench/examples/synthetic.json"},
                )
                self.assertIn("LICENSE", files)
                for name in files - {
                    "__main__.py",
                    "LICENSE",
                    "evidence_bench/examples/synthetic.json",
                }:
                    self.assertEqual(Path(name).parent.as_posix(), "evidence_bench")
                    self.assertEqual(package.read(name), (ROOT / name).read_bytes())
            command = [sys.executable, "-I", str(app)]
            self.assertIn(b"extract", subprocess.check_output(command + ["--help"], cwd=folder))
            subprocess.run(
                command
                + [
                    "score",
                    "--dataset",
                    ROOT / "examples/synthetic.json",
                    "--predictions",
                    ROOT / "examples/scripted_predictions.jsonl",
                    "--html",
                    "out.html",
                    "--output",
                    "out.json",
                ],
                cwd=folder,
                check=True,
                stdout=subprocess.PIPE,
            )
            self.assertEqual(
                json.loads((folder / "out.json").read_bytes())["summary"][0]["accuracy"], 7 / 12
            )
            self.assertIn("Extraction results", (folder / "out.html").read_text(encoding="utf-8"))
            probe = """import sys
sys.path.insert(0,sys.argv[1])
from evidence_bench.workspace import Workspace
from importlib.resources import files
assert len(Workspace().cases)==12
for name in ['app.html', 'app.css', 'app.js', 'review.css', 'review.js']:
    assert files('evidence_bench').joinpath(name).read_bytes()
"""
            subprocess.run([sys.executable, "-I", "-c", probe, app], cwd=folder, check=True)
