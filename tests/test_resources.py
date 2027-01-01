import tempfile
from pathlib import Path
from unittest import TestCase

from evidence_bench.resources import join_resources, summarize_resources

HEADER = "utc,process_count,rss_bytes_sum,cpu_percent_sum,complete\n"
ORIGIN = "2030-01-01T00:00:"


def attempt(second, ms):
    return {"started_utc": f"{ORIGIN}{second:02d}+00:00", "elapsed_ms": ms}


class ResourceTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "monitor.csv"
        self.csv.write_text(
            HEADER
            + "".join(
                (
                    f"{ORIGIN}00Z,1,1000,,False\n",
                    f"{ORIGIN}01Z,2,900,77,True\n",
                    f"{ORIGIN}02Z,2,800,0,True\n",
                    f"{ORIGIN}04Z,2,700,150,True\n",
                    f"{ORIGIN}05Z,2,600,50,True\n",
                    f"{ORIGIN}06Z,2,,,False\n",
                    f"{ORIGIN}07Z,2,500,40,True\n",
                )
            )
        )

    def test_half_open_window_and_time_weighted_cpu(self):
        rows = [attempt(1, 4000), attempt(5, 2100), attempt(8, 200)]
        self.assertEqual(len(join_resources(rows, self.csv)), 64)
        first, second, last = (r["resources"] for r in rows)
        self.assertEqual(first["samples"], 3)
        self.assertEqual(first["rss_peak_bytes"], 900)
        self.assertEqual(first["cpu_mean_percent"], 100)
        self.assertEqual(second["rss_samples"], 2)
        self.assertEqual(second["cpu_observed_seconds"], 1)
        self.assertIsNone(last["cpu_mean_percent"])
        self.assertIsNone(last["rss_peak_bytes"])
        summary = summarize_resources(rows)
        self.assertEqual(summary["requests_with_cpu"], 2)
        self.assertEqual(summary["requests_with_rss"], 2)
        self.assertEqual(summary["cpu_mean_percent"], 85)
        self.assertEqual(summary["rss_peak_bytes"], 900)

    def test_single_sample_has_no_cpu_and_zero_is_measured(self):
        rows = [attempt(4, 500), attempt(1, 1500)]
        join_resources(rows, self.csv)
        self.assertIsNone(rows[0]["resources"]["cpu_mean_percent"])
        self.assertEqual(rows[1]["resources"]["cpu_mean_percent"], 0)
        self.assertIsNone(summarize_resources([{}]))

    def test_detects_reused_observation_before_attaching_any_resources(self):
        # A sample exactly at 2 s also falls inside the first request.
        rows = [attempt(2, 1000), attempt(6, 500), attempt(1, 1000.001)]
        with self.assertRaisesRegex(ValueError, "multiple requests"):
            join_resources(rows, self.csv)
        self.assertTrue(all("resources" not in row for row in rows))

    def test_clock_overlap_without_a_shared_observation_is_unambiguous(self):
        rows = [attempt(3, 1500), attempt(1, 2006), attempt(3, 1)]
        join_resources(rows, self.csv)
        self.assertEqual([r["resources"]["samples"] for r in rows], [1, 2, 0])
        self.assertEqual([r["resources"]["rss_peak_bytes"] for r in rows], [700, 900, None])

    def test_fractional_cpu_intervals_are_stable_across_runtimes(self):
        def measurement(seconds, usage):
            return {
                "resources": {
                    "rss_peak_bytes": None,
                    "cpu_observed_seconds": seconds,
                    "cpu_mean_percent": usage,
                }
            }

        # Ten 100 ms observations must yield a full second even on Python 3.10.
        summary = summarize_resources([measurement(0.1, 50)] * 10)
        self.assertEqual(summary["cpu_observed_seconds"], 1.0)
        self.assertEqual(summary["cpu_mean_percent"], 50.0)
        summary = summarize_resources([measurement(1, 0.1)] * 10)
        self.assertEqual(summary["cpu_mean_percent"], 0.1)

    def test_no_matching_times_or_naive_clock(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            join_resources([attempt(8, 500)], self.csv)
        with self.assertRaisesRegex(ValueError, "offsets"):
            join_resources([{"started_utc": ORIGIN + "01", "elapsed_ms": 1000}], self.csv)

    def test_incompatible_csv(self):
        for text in (
            "unrelated",
            HEADER + "invalid",
            HEADER + f"{ORIGIN}01Z,1,10,nan,True\n",
            HEADER + f"{ORIGIN}01Z,1,-1,50,True\n",
            HEADER + (f"{ORIGIN}01Z,1,10,50,True\n" * 2),
        ):
            with self.subTest(text=text):
                self.csv.write_text(text)
                with self.assertRaises(ValueError):
                    join_resources([attempt(1, 500)], self.csv)
