"""Sample a local inference process tree; requires optional psutil (not the core CLI)."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("--output", required=True)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--samples", type=int, default=0, help="0 means until interrupted")
    args = parser.parse_args()
    if args.pid <= 0 or args.interval <= 0 or not math.isfinite(args.interval) or args.samples < 0:
        parser.error("PID and interval must be positive; samples must be nonnegative")
    try:
        import psutil
    except ImportError:
        parser.error("Install optional dependency: python -m pip install psutil")
    root = psutil.Process(args.pid)
    known = {}
    count = 0
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["utc", "process_count", "rss_bytes_sum", "cpu_percent_sum", "complete"])
        try:
            while not args.samples or count < args.samples:
                try:
                    if not root.is_running():
                        break
                    procs = [root, *root.children(recursive=True)]
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    break
                rss = []
                cpu = []
                complete = True
                active = {}
                for p in procs:
                    try:
                        key = (p.pid, p.create_time())
                        reused = key in known
                        obj = known.get(key, p)
                        rss.append(obj.memory_info().rss)
                        value = obj.cpu_percent(None)
                        # A failed sample cannot start the next CPU interval.
                        # Prime the counter again after any gap before using it.
                        active[key] = obj
                        if reused:
                            cpu.append(value)
                        else:
                            complete = False
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        complete = False
                if set(known) != set(active):
                    complete = False
                # Empty numeric cells are unknown; never report unknown as 0.
                writer.writerow(
                    [
                        dt.datetime.now(dt.timezone.utc).isoformat(),
                        len(procs),
                        sum(rss) if len(rss) == len(procs) else "",
                        math.fsum(cpu) if complete and len(cpu) == len(procs) else "",
                        complete,
                    ]
                )
                f.flush()
                known = active
                count += 1
                if not args.samples or count < args.samples:
                    time.sleep(args.interval)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
