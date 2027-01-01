"""Resource monitor tests use fake process samples, without a psutil dependency."""

import csv
import io
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tools import monitor_resources


class Denied(Exception):
    pass


class Gone(Exception):
    pass


def process(pid, created, rss, percentages):
    proc = Mock(pid=pid)
    proc.is_running.return_value = True
    proc.children.return_value = []
    proc.create_time.return_value = created
    proc.memory_info.return_value = SimpleNamespace(rss=rss)
    proc.cpu_percent.side_effect = percentages
    return proc


class MonitorTests(TestCase):
    def sample(self, root, count):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "monitor.csv"
            fake = SimpleNamespace(
                Process=Mock(return_value=root), AccessDenied=Denied, NoSuchProcess=Gone
            )
            args = ["monitor_resources.py", "1", "--samples", str(count), "--output", str(target)]
            with (
                patch.dict(sys.modules, psutil=fake),
                patch.object(sys, "argv", args),
                patch.object(monitor_resources.time, "sleep"),
            ):
                monitor_resources.main()
            with target.open(newline="") as file:
                return list(csv.DictReader(file))

    def test_cpu_gap_requires_a_fresh_baseline(self):
        root = process(1, 1, 100, [0, 5, Denied(), 0, 9])
        rows = self.sample(root, 5)
        self.assertEqual([r["cpu_percent_sum"] for r in rows], ["", "5.0", "", "", "9.0"])
        self.assertTrue(all(r["rss_bytes_sum"] == "100" for r in rows))
        self.assertEqual([r["complete"] for r in rows], ["False", "True", "False", "False", "True"])

    def test_missing_memory_does_not_create_a_cpu_measurement(self):
        root = process(1, 1, 100, [0, 0])
        root.memory_info.side_effect = [
            Denied(),
            SimpleNamespace(rss=102),
            SimpleNamespace(rss=104),
        ]
        rows = self.sample(root, 3)
        self.assertEqual([r["rss_bytes_sum"] for r in rows], ["", "102", "104"])
        self.assertEqual([r["cpu_percent_sum"] for r in rows], ["", "", "0.0"])

    def test_child_replacement_and_exit_break_cpu_intervals(self):
        root = process(1, 1, 100, [0, 30, 30, 30, 30, 30])
        first = process(2, 2, 20, [0, 4])
        replacement = process(2, 3, 35, [0, 5])
        root.children.side_effect = [[first], [first], [replacement], [replacement], [], [], Gone()]
        rows = self.sample(root, 8)
        self.assertEqual(
            [r["rss_bytes_sum"] for r in rows], ["120", "120", "135", "135", "100", "100"]
        )
        self.assertEqual([r["cpu_percent_sum"] for r in rows], ["", "34.0", "", "35.0", "", "30.0"])

    def test_bad_arguments_are_rejected_without_opening_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "monitor.csv"
            for opt in (["--samples", "-1"], ["--interval", "nan"], ["--interval", "0"]):
                with (
                    self.subTest(opt=opt),
                    patch.object(sys, "argv", ["monitor", "1", "--output", str(target), *opt]),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as exc,
                ):
                    monitor_resources.main()
                self.assertEqual(exc.exception.code, 2)
            self.assertFalse(target.exists())
