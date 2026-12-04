#!/usr/bin/env python3
"""Find what limits the Rust and Go apps on the dashboard test: CPU or SQLite.

Usage: python3 -I limits.py

Every dashboard request starts a new session, and both apps store sessions in
SQLite, so each request also writes a row. For each app, the script runs the
dashboard test with the database session driver (as in the matrix) and with the
cookie driver (no write), and records:

- requests per second, as in matrix.py
- CPU used by the app and by oha, in cores (CPU seconds / wall seconds)
- the whole machine's CPU use, from iostat
- the session rows written, to confirm which driver ran

A final pass profiles each app with macOS `sample` at 200 connections, to see
how much of its CPU time goes to SQLite.

Environment overrides: REPEATS (3), DURATION (10s), WARMUP (3s), SETUPS (rust,go),
DRIVERS (database,cookie), SWEEP (10,50,200), PROFILE (1, 0 to skip).
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix  # noqa: E402

BENCH = matrix.BENCH
RESULTS = BENCH / "results" / "limits"

REPEATS = int(os.environ.get("REPEATS", "3"))
DURATION = os.environ.get("DURATION", "10s")
WARMUP = os.environ.get("WARMUP", "3s")
SETUPS = os.environ.get("SETUPS", "rust,go").split(",")
DRIVERS = os.environ.get("DRIVERS", "database,cookie").split(",")
SWEEP = [int(c) for c in os.environ.get("SWEEP", "10,50,200").split(",")]
PROFILE = os.environ.get("PROFILE", "1") == "1"
PROFILE_CONNECTIONS = 200
PROFILE_SECONDS = 5

DASHBOARD = next(t for t in matrix.TESTS if t[0] == "dashboard")
CORES = int(subprocess.run(["sysctl", "-n", "hw.ncpu"], capture_output=True, text=True).stdout)


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def cpu_seconds(pid):
    """User + system CPU time of a running process, from ps (formats M:SS.ss or H:MM:SS.ss)."""
    out = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    if not out:
        return None
    seconds = 0.0
    for part in out.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


class Iostat(threading.Thread):
    """Machine-wide CPU use, one sample per second."""

    def __init__(self, seconds):
        super().__init__(daemon=True)
        self.seconds, self.rows = seconds, []

    def run(self):
        # The first row is the average since boot, so ask for one more and drop it.
        out = subprocess.run(["iostat", "-n", "0", "-w", "1", "-c", str(self.seconds + 1)],
                             capture_output=True, text=True).stdout
        rows = [line.split() for line in out.splitlines() if re.match(r"\s*\d", line)]
        self.rows = [(int(r[0]), int(r[1]), int(r[2])) for r in rows[1:]]


def session_rows(app):
    with sqlite3.connect(matrix.DB_DIR / f"{app}.sqlite") as db:
        return db.execute("select count(*) from sessions").fetchone()[0]


def setup_for(name, driver):
    s = dict(next(s for s in matrix.SETUPS if s["name"] == name))
    s["env"] = {**s["env"], "SESSION_DRIVER": driver}
    return s


def oha_command(s, connections, duration, output):
    base = f"http://127.0.0.1:{s['port']}/"
    return ["oha", "-z", duration, "-c", str(connections), "-w", "--no-tui",
            "--output-format", output, "-H", f"Host: {s['host']}", base]


def run_oha(command):
    """Run oha and return its stdout and the CPU seconds it used."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    stdout = process.stdout.read()
    _, _, usage = os.wait4(process.pid, 0)
    process.returncode = 0
    return stdout, usage.ru_utime + usage.ru_stime


def measure(name, driver, connections, repeat):
    s = setup_for(name, driver)
    matrix.restore_db(s["app"])
    process, _ = matrix.start(s)
    try:
        run_oha(oha_command(s, connections, WARMUP, "quiet"))
        rows_before = session_rows(s["app"])
        seconds = int(DURATION.rstrip("s"))
        iostat = Iostat(seconds)
        app_before = cpu_seconds(process.pid)
        started = time.time()
        iostat.start()
        stdout, oha_cpu = run_oha(oha_command(s, connections, DURATION, "json"))
        wall = time.time() - started
        app_after = cpu_seconds(process.pid)
        iostat.join()
        rows_after = session_rows(s["app"])
    finally:
        matrix.stop(process)

    result = json.loads(stdout)
    busy = [us + sy for us, sy, _ in iostat.rows]
    record = {
        "setup": name, "driver": driver, "connections": connections, "repeat": repeat,
        "rps": result["summary"]["requestsPerSec"],
        "p50_ms": result["latencyPercentiles"]["p50"] * 1000,
        "status": result.get("statusCodeDistribution", {}),
        "wall_s": wall,
        "app_cores": (app_after - app_before) / wall,
        "oha_cores": oha_cpu / wall,
        "machine_busy_pct": sum(busy) / len(busy) if busy else None,
        "machine_samples": iostat.rows,
        "session_rows_written": rows_after - rows_before,
        "cores": CORES,
    }
    out = RESULTS / f"{name}-{driver}-c{connections}-r{repeat}.json"
    out.write_text(json.dumps(record, indent=1))
    log(f"{name:4} {driver:8} c{connections:<3} r{repeat}  {record['rps']:>7.0f} req/s  "
        f"app {record['app_cores']:.2f} cores  oha {record['oha_cores']:.2f}  "
        f"machine {record['machine_busy_pct']:.0f}%  sessions +{record['session_rows_written']}")


def profile(name, driver):
    s = setup_for(name, driver)
    matrix.restore_db(s["app"])
    process, _ = matrix.start(s)
    path = RESULTS / f"profile-{name}-{driver}.txt"
    try:
        run_oha(oha_command(s, PROFILE_CONNECTIONS, WARMUP, "quiet"))
        load = subprocess.Popen(oha_command(s, PROFILE_CONNECTIONS, f"{PROFILE_SECONDS + 4}s", "quiet"),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
        subprocess.run(["sample", str(process.pid), str(PROFILE_SECONDS), "-mayDie", "-file", str(path)],
                       capture_output=True, text=True)
        load.wait()
    finally:
        matrix.stop(process)
    log(f"profile written: {path.name}")


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    for repeat in range(1, REPEATS + 1):
        for name in SETUPS:
            for driver in DRIVERS:
                for connections in SWEEP:
                    measure(name, driver, connections, repeat)
    if PROFILE:
        for name in SETUPS:
            for driver in DRIVERS:
                profile(name, driver)
    log("done")


if __name__ == "__main__":
    main()
