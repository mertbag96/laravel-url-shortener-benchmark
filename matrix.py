#!/usr/bin/env python3
"""Run the full benchmark matrix: every setup, endpoint, connection count and repeat.

Usage: python3 -I matrix.py

Environment overrides: REPEATS (3), DURATION (10s), WARMUP (3s), SETUPS and TESTS
(comma-separated names to run a subset), SWEEP (comma-separated connection counts).

The script switches Herd's PHP-FPM setup between variants and puts the PHP app's
.env into production mode while it runs. It restores Herd's config, the site's TLS
and the .env in a finally block, so an error or Ctrl+C still leaves the machine as
it was.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BENCH = Path(__file__).resolve().parent
HERD = BENCH.parent
RESULTS = BENCH / "results" / "matrix"
DB_DIR = BENCH / "db"
TEMPLATES = BENCH / "templates"
BACKUP = BENCH / "herd-backup"

HERD_CONFIG = Path.home() / "Library/Application Support/Herd/config"
FPM_CONF = HERD_CONFIG / "fpm/8.5-fpm.conf"
BENCH_INI = HERD_CONFIG / "php/85/zz-benchmark.ini"
PHP_DIR = HERD / "laravel-php-url-shortener"
PHP_SITE = "laravel-php-url-shortener"

REPEATS = int(os.environ.get("REPEATS", "3"))
DURATION = os.environ.get("DURATION", "10s")
WARMUP = os.environ.get("WARMUP", "3s")
SWEEP = [int(c) for c in os.environ.get("SWEEP", "1,10,50,100,200").split(",")]
DEFAULT_CONNECTIONS = 50

PROD_ENV = {"APP_ENV": "production", "APP_DEBUG": "false", "LOG_LEVEL": "error"}

INI = {
    "fpm": None,
    "fpm-jit": "opcache.jit=tracing\nopcache.jit_buffer_size=128M\n",
    "fpm-preload": f"opcache.preload={BENCH / 'php/preload.php'}\n",
}

# name, method, path, rand-regex, expected statuses, swept over connection counts
TESTS = [
    ("up", "GET", "/up", False, {"200"}, False),
    ("redirect", "GET", "/bench-[0-9]{3}", True, {"302"}, True),
    ("missing", "GET", "/missing-[0-9]{3}", True, {"404"}, False),
    ("dashboard", "GET", "/", False, {"200"}, True),
    ("stats", "GET", "/links/[1-9][0-9]{0,2}/stats", True, {"200"}, False),
    ("create", "POST", "/links", False, {"302", "303"}, False),
    ("static", "GET", "/build/manifest.json", False, {"200"}, False),
]


def setup(name, app, port, host, herd_state, command=None, cwd=None, env=None, pids=None):
    return {
        "name": name, "app": app, "port": port, "host": host, "herd_state": herd_state,
        "command": command, "cwd": cwd, "env": env or {}, "pids": pids,
    }


def octane(server, port):
    return setup(
        f"octane-{server}", "php", port, f"localhost:{port}", "fpm",
        command=["php", "artisan", "octane:start", f"--server={server}", "--host=127.0.0.1", f"--port={port}", "--workers=10"],
        cwd=PHP_DIR,
    )


def compiled(app, port, binary, database_url):
    return setup(
        app, app, port, f"localhost:{port}", "fpm",
        command=[str(binary)], cwd=HERD / f"laravel-{app}-url-shortener",
        env={**PROD_ENV, "SERVER_PORT": str(port), "APP_URL": f"http://localhost:{port}", "DATABASE_URL": database_url},
    )


SETUPS = [
    setup("php-fpm", "php", 80, f"{PHP_SITE}.test", "fpm", pids="fpm"),
    setup("php-fpm-jit", "php", 80, f"{PHP_SITE}.test", "fpm-jit", pids="fpm"),
    setup("php-fpm-preload", "php", 80, f"{PHP_SITE}.test", "fpm-preload", pids="fpm"),
    octane("frankenphp", 9003),
    octane("roadrunner", 9004),
    compiled("rust", 9001, HERD / "laravel-rust-url-shortener/target/release/laravel-rust-url-shortener",
             f"sqlite://{DB_DIR / 'rust.sqlite'}?mode=rwc"),
    compiled("go", 9002, HERD / "laravel-go-url-shortener/app", f"sqlite://{DB_DIR / 'go.sqlite'}"),
]


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def run(command, **kwargs):
    return subprocess.run(command, check=False, capture_output=True, text=True, **kwargs)


# --- Herd and PHP app state -------------------------------------------------------

def prepare_machine():
    BACKUP.mkdir(exist_ok=True)
    shutil.copy2(FPM_CONF, BACKUP / "8.5-fpm.conf.orig")
    shutil.copy2(PHP_DIR / ".env", PHP_DIR / ".env.backup")

    env = (PHP_DIR / ".env").read_text()
    lines = [line for line in env.splitlines() if not line.startswith(("APP_ENV=", "APP_DEBUG=", "LOG_LEVEL=", "DB_DATABASE="))]
    lines += [f"{key}={value}" for key, value in PROD_ENV.items()] + [f"DB_DATABASE={DB_DIR / 'php.sqlite'}"]
    (PHP_DIR / ".env").write_text("\n".join(lines) + "\n")
    run(["php", "artisan", "optimize"], cwd=PHP_DIR)

    conf = FPM_CONF.read_text()
    tuned = "\n".join(
        line for line in conf.splitlines()
        if not line.strip().startswith(("pm =", "pm.max_children", "pm.start_servers", "pm.min_spare_servers", "pm.max_spare_servers"))
    )
    FPM_CONF.write_text(tuned.rstrip() + "\npm = static\npm.max_children = 10\n")

    run(["herd", "unsecure", PHP_SITE])
    apply_herd_state("fpm", force=True)


def restore_machine():
    log("restoring Herd, TLS and .env")
    if (BACKUP / "8.5-fpm.conf.orig").exists():
        shutil.copy2(BACKUP / "8.5-fpm.conf.orig", FPM_CONF)
    BENCH_INI.unlink(missing_ok=True)
    run(["herd", "restart"])
    run(["herd", "secure", PHP_SITE])
    if (PHP_DIR / ".env.backup").exists():
        shutil.copy2(PHP_DIR / ".env.backup", PHP_DIR / ".env")
        (PHP_DIR / ".env.backup").unlink()
    run(["php", "artisan", "optimize:clear"], cwd=PHP_DIR)


current_state = None


def apply_herd_state(state, force=False):
    global current_state
    if state == current_state and not force:
        return
    ini = INI[state]
    if ini:
        BENCH_INI.write_text(ini)
    else:
        BENCH_INI.unlink(missing_ok=True)
    run(["herd", "restart"])
    wait_up(f"http://127.0.0.1/up", f"{PHP_SITE}.test", 120)
    current_state = state
    log(f"herd state: {state}")


# --- Servers ----------------------------------------------------------------------

def wait_up(url, host, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            request = urllib.request.Request(url, headers={"Host": host})
            with urllib.request.urlopen(request, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.05)
    raise RuntimeError(f"{url} did not come up")


def restore_db(app):
    target = DB_DIR / f"{app}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    shutil.copy2(TEMPLATES / f"{app}.sqlite", target)


def start(s):
    if not s["command"]:
        return None, None
    started = time.time()
    process = subprocess.Popen(
        s["command"], cwd=s["cwd"], env={**os.environ, **s["env"]},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    wait_up(f"http://127.0.0.1:{s['port']}/up", s["host"])
    return process, round((time.time() - started) * 1000)


def stop(process):
    if process is None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=25)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        pass


def tree_rss_mb(root_pid):
    rows = run(["ps", "-A", "-o", "pid=,ppid=,rss="]).stdout.split()
    table = [(int(rows[i]), int(rows[i + 1]), int(rows[i + 2])) for i in range(0, len(rows) - 2, 3)]
    pids, total, changed = {root_pid}, 0, True
    while changed:
        changed = False
        for pid, ppid, _ in table:
            if ppid in pids and pid not in pids:
                pids.add(pid)
                changed = True
    total = sum(rss for pid, _, rss in table if pid in pids)
    return total / 1024


def fpm_rss_mb():
    pids = run(["pgrep", "-f", r"php-fpm: (pool herd|master process .*/8\.5-fpm\.conf)"]).stdout.split()
    if not pids:
        return 0
    out = run(["ps", "-o", "rss=", "-p", ",".join(pids)]).stdout.split()
    return sum(int(x) for x in out) / 1024


class Sampler(threading.Thread):
    def __init__(self, measure):
        super().__init__(daemon=True)
        self.measure, self.peak, self.done = measure, 0.0, threading.Event()

    def run(self):
        while not self.done.is_set():
            self.peak = max(self.peak, self.measure())
            self.done.wait(0.25)


# --- Load -------------------------------------------------------------------------

def oha(s, test, connections, duration, output):
    name, method, path, regex, _, _ = test
    base = f"http://127.0.0.1" + ("" if s["port"] == 80 else f":{s['port']}")
    command = ["oha", "-z", duration, "-c", str(connections), "-w", "--no-tui", "--output-format", output, "-H", f"Host: {s['host']}"]
    if regex:
        command.append("--rand-regex-url")
    if method == "POST":
        command += ["-m", "POST", "-d", "url=https://example.com/new-link", "-T", "application/x-www-form-urlencoded",
                    "-H", "Sec-Fetch-Site: same-origin"]
    return run(command + [base + path]).stdout


def measure(s, test, connections, repeat):
    out = RESULTS / s["name"]
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{test[0]}-c{connections}-r{repeat}"

    restore_db(s["app"])
    process, cold_ms = start(s)
    try:
        oha(s, test, connections, WARMUP, "quiet")
        sampler = Sampler(fpm_rss_mb if s["pids"] == "fpm" else (lambda: tree_rss_mb(process.pid)))
        sampler.start()
        result = json.loads(oha(s, test, connections, DURATION, "json"))
        sampler.done.set()
        sampler.join()
    finally:
        stop(process)

    result["bench"] = {
        "setup": s["name"], "test": test[0], "connections": connections, "repeat": repeat,
        "peak_memory_mb": round(sampler.peak), "cold_start_ms": cold_ms, "expected": sorted(test[4]),
    }
    (out / f"{stem}.json").write_text(json.dumps(result))
    codes = result.get("statusCodeDistribution", {})
    log(f"{s['name']:18} {stem:22} {result['summary']['requestsPerSec']:>9.0f} req/s  {codes}")


def main():
    wanted_setups = set(filter(None, os.environ.get("SETUPS", "").split(",")))
    wanted_tests = set(filter(None, os.environ.get("TESTS", "").split(",")))
    setups = [s for s in SETUPS if not wanted_setups or s["name"] in wanted_setups]
    tests = [t for t in TESTS if not wanted_tests or t[0] in wanted_tests]

    RESULTS.mkdir(parents=True, exist_ok=True)
    prepare_machine()
    try:
        for repeat in range(1, REPEATS + 1):
            for s in setups:
                apply_herd_state(s["herd_state"])
                for test in tests:
                    for connections in (SWEEP if test[5] else [DEFAULT_CONNECTIONS]):
                        measure(s, test, connections, repeat)
    finally:
        restore_machine()
    log("done")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    main()
