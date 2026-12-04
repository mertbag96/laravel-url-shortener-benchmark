#!/usr/bin/env python3
"""Combine the limits.py repeats into results/limits.csv (medians, with min and max of rps)
and print how each profile's samples (gzipped `sample` output) split between SQLite, waiting and the rest.

Usage: python3 -I summarize_limits.py
"""

import csv
import gzip
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

BENCH = Path(__file__).resolve().parent
RESULTS = BENCH / "results" / "limits"

# Frames where a thread is parked rather than running.
WAITS = re.compile(r"__psynch_cvwait|__semwait_signal|kevent|__workq_kernreturn|mach_msg|__ulock_wait"
                   r"|__select|nanosleep|usleep|runtime\.usleep|runtime\.pthread_cond|semasleep|__psynch_mutexwait")
SQLITE = re.compile(r"sqlite3|modernc\.org/sqlite", re.IGNORECASE)
LINE = re.compile(r"^(?P<indent>[\s+!:|]*)(?P<count>\d+)\s+(?P<frame>.+)$")


def summarize_runs():
    groups = defaultdict(list)
    for path in sorted(RESULTS.glob("*.json")):
        r = json.loads(path.read_text())
        groups[(r["setup"], r["driver"], r["connections"])].append(r)

    rows = []
    for (setup, driver, connections), runs in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1], g[0][2])):
        med = lambda key: statistics.median(r[key] for r in runs)
        rows.append({
            "setup": setup, "driver": driver, "connections": connections, "repeats": len(runs),
            "rps": round(med("rps")), "rps_min": round(min(r["rps"] for r in runs)),
            "rps_max": round(max(r["rps"] for r in runs)),
            "p50_ms": round(med("p50_ms"), 2),
            "app_cores": round(med("app_cores"), 2), "oha_cores": round(med("oha_cores"), 2),
            "machine_busy_pct": round(med("machine_busy_pct")),
            "session_rows_per_s": round(med("session_rows_written") / med("wall_s")),
            "cores": runs[0]["cores"],
        })
    with open(BENCH / "results" / "limits.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)


def summarize_profile(path):
    """Split thread samples into parked, running inside SQLite, and running elsewhere.

    The call graph lists each frame with the samples spent in it and below it. A
    frame's own samples are its count minus its children's counts; a sample is
    'in SQLite' when any frame above it is a SQLite frame.

    This is rough: frames are matched by name, so the Rust app's idle sqlx worker
    threads count as SQLite too. The disk-write frames (fsync, pwrite) are the
    clearer signal.
    """
    with gzip.open(path, "rt") as f:
        text = f.read()
    graph = text.split("Call graph:", 1)[1].split("Total number in stack", 1)[0]
    nodes = []  # (depth, count, frame)
    for line in graph.splitlines():
        m = LINE.match(line)
        if m:
            nodes.append((len(m["indent"]), int(m["count"]), m["frame"]))

    totals = defaultdict(int)
    stack = []  # (depth, in_sqlite)
    for i, (depth, count, frame) in enumerate(nodes):
        while stack and stack[-1][0] >= depth:
            stack.pop()
        in_sqlite = (stack[-1][1] if stack else False) or bool(SQLITE.search(frame))
        stack.append((depth, in_sqlite))
        # Direct children are the following nodes with the smallest depth greater than ours.
        children, j, child_depth = 0, i + 1, None
        while j < len(nodes) and nodes[j][0] > depth:
            if child_depth is None:
                child_depth = nodes[j][0]
            if nodes[j][0] == child_depth:
                children += nodes[j][1]
            j += 1
        own = count - children
        if own <= 0:
            continue
        if WAITS.search(frame):
            totals["sqlite_wait" if in_sqlite else "parked"] += own
        else:
            totals["sqlite_cpu" if in_sqlite else "other_cpu"] += own
    return dict(totals)


def main():
    summarize_runs()
    for path in sorted(RESULTS.glob("profile-*.txt.gz")):
        t = summarize_profile(path)
        running = t.get("sqlite_cpu", 0) + t.get("other_cpu", 0)
        share = 100 * t.get("sqlite_cpu", 0) / running if running else 0
        print(f"{path.name:32} {t}  SQLite share of running samples: {share:.0f}%")


if __name__ == "__main__":
    main()
