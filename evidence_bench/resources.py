"""Align optional process-tree measurements to UTC request intervals."""

from __future__ import annotations

import csv
import hashlib
import io
import math
from bisect import bisect_left
from datetime import datetime, timedelta
from itertools import pairwise

_COLUMNS = ["utc", "process_count", "rss_bytes_sum", "cpu_percent_sum", "complete"]


def _time(value):
    if not isinstance(value, str):
        raise ValueError("Missing UTC timestamp")
    parsed = datetime.fromisoformat(
        value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else "")
    )
    if parsed.tzinfo is None:
        raise ValueError("Resource alignment requires timestamps with UTC offsets")
    return parsed


def _samples(raw):
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    if next(reader, None) != _COLUMNS:
        raise ValueError("Expected the monitor_resources.py CSV header")
    times, memory, cpu = [], [], []
    for line in reader:
        if len(line) != len(_COLUMNS):
            raise ValueError("Invalid resource row length")
        stamp, count, rss, percent, complete = line
        stamp = _time(stamp)
        if times and stamp <= times[-1]:
            raise ValueError("Resource timestamps must strictly increase")
        if int(count) <= 0 or complete not in ("True", "False"):
            raise ValueError("Invalid process count or completeness flag")
        rss = int(rss) if rss else None
        percent = float(percent) if percent else None
        if rss is not None and rss < 0:
            raise ValueError("Negative RSS")
        if percent is not None and (not math.isfinite(percent) or percent < 0):
            raise ValueError("Invalid CPU measurement")
        times.append(stamp)
        memory.append(rss)
        cpu.append(percent if complete == "True" else None)
    return times, memory, cpu


def join_resources(rows, path):
    raw = path.read_bytes()
    try:
        times, memory, cpu = _samples(raw)
    except csv.Error as exc:
        raise ValueError("Invalid resource CSV") from exc
    windows = []
    for row in rows:
        start = _time(row["started_utc"])
        try:
            end = start + timedelta(milliseconds=row["elapsed_ms"])
        except OverflowError as exc:
            raise ValueError("Invalid request interval") from exc
        windows.append((row, bisect_left(times, start), bisect_left(times, end)))

    # Runs are sequential, but UTC starts and monotonic durations can drift.
    # Reject only ambiguous observations, not unsampled overlaps between clocks.
    sampled = sorted((first, stop) for _, first, stop in windows if first < stop)
    if not sampled:
        raise ValueError("No resource samples overlap the report. Check clock and CSV order")
    if any(stop > following for (_, stop), (following, _) in pairwise(sampled)):
        raise ValueError(
            "A resource sample matches multiple requests. Check timestamps or replay without --resources"
        )

    for row, first, stop in windows:
        rss = [value for value in memory[first:stop] if value is not None]
        # CPU at i measures the interval (i-1, i]. Exclude intervals crossing
        # a request boundary, even if the second observation is inside it.
        duration = weighted = 0.0
        for i in range(first + 1, stop):
            if cpu[i] is not None:
                seconds = (times[i] - times[i - 1]).total_seconds()
                duration += seconds
                weighted += seconds * cpu[i]
        row["resources"] = {
            "samples": stop - first,
            "rss_samples": len(rss),
            "rss_peak_bytes": max(rss, default=None),
            "cpu_observed_seconds": duration,
            "cpu_mean_percent": weighted / duration if duration else None,
        }
    return hashlib.sha256(raw).hexdigest()


def summarize_resources(rows):
    measurements = [r["resources"] for r in rows if "resources" in r]
    if not measurements:
        return None
    peaks = [s["rss_peak_bytes"] for s in measurements if s["rss_peak_bytes"] is not None]
    cpu = [s for s in measurements if s["cpu_mean_percent"] is not None]
    # Built-in float summation differs between supported Python versions.
    # Keep a replay of the same CSV and attempts comparable across runtimes.
    duration = math.fsum(s["cpu_observed_seconds"] for s in cpu)
    weighted = math.fsum(s["cpu_observed_seconds"] * s["cpu_mean_percent"] for s in cpu)
    return {
        "requests_with_rss": len(peaks),
        "rss_peak_bytes": max(peaks, default=None),
        "requests_with_cpu": len(cpu),
        "cpu_observed_seconds": duration,
        "cpu_mean_percent": weighted / duration if duration else None,
    }
