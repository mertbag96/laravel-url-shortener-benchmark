"""Combine the matrix runs into one row per setup, test and connection count.

Usage: python3 -I summarize_matrix.py

Reads results/matrix/<setup>/<test>-c<connections>-r<repeat>.json and writes
results/matrix.csv: the median of the repeats, with the slowest and fastest run.
"""

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
SETUP_ORDER = ["php-fpm", "php-fpm-jit", "php-fpm-preload", "octane-frankenphp", "octane-roadrunner", "rust", "go"]
TEST_ORDER = ["up", "redirect", "missing", "dashboard", "stats", "create", "static"]

COLUMNS = [
    "setup", "test", "connections", "repeats",
    "rps", "rps_min", "rps_max", "valid",
    "p50_ms", "p90_ms", "p99_ms", "p99_ms_min", "p99_ms_max",
    "expected_pct", "requests", "peak_memory_mb", "cold_start_ms",
]


def expected_share(run: dict) -> float:
    codes = run.get("statusCodeDistribution", {})
    total = sum(codes.values()) + sum(run.get("errorDistribution", {}).values())
    ok = sum(n for code, n in codes.items() if code in run["bench"]["expected"])

    return ok / total if total else 0


def main() -> None:
    groups = defaultdict(list)
    for path in sorted((RESULTS / "matrix").glob("*/*.json")):
        run = json.loads(path.read_text())
        bench = run["bench"]
        groups[(bench["setup"], bench["test"], bench["connections"])].append(run)

    rows = []
    for (setup, test, connections), runs in groups.items():
        # Only responses with the expected status count, so failures can't look fast...
        rps = [r["summary"]["requestsPerSec"] * expected_share(r) for r in runs]
        p99 = [r["latencyPercentiles"]["p99"] * 1000 for r in runs]
        requests = expected = 0
        for r in runs:
            codes = r.get("statusCodeDistribution", {})
            errors = sum(r.get("errorDistribution", {}).values())
            requests += sum(codes.values()) + errors
            expected += sum(n for code, n in codes.items() if code in r["bench"]["expected"])
        cold = [r["bench"]["cold_start_ms"] for r in runs if r["bench"]["cold_start_ms"] is not None]
        rows.append({
            "setup": setup, "test": test, "connections": connections, "repeats": len(runs),
            "rps": round(statistics.median(rps)), "rps_min": round(min(rps)), "rps_max": round(max(rps)),
            "p50_ms": round(statistics.median(r["latencyPercentiles"]["p50"] * 1000 for r in runs), 2),
            "p90_ms": round(statistics.median(r["latencyPercentiles"]["p90"] * 1000 for r in runs), 2),
            "p99_ms": round(statistics.median(p99), 2), "p99_ms_min": round(min(p99), 2), "p99_ms_max": round(max(p99), 2),
            "expected_pct": round(expected / requests * 100, 2) if requests else 0,
            "valid": "yes" if requests and expected / requests >= 0.95 else "no",
            "requests": requests,
            "peak_memory_mb": round(statistics.median(r["bench"]["peak_memory_mb"] for r in runs)),
            "cold_start_ms": round(statistics.median(cold)) if cold else "",
        })

    rows.sort(key=lambda r: (SETUP_ORDER.index(r["setup"]), TEST_ORDER.index(r["test"]), r["connections"]))
    with open(RESULTS / "matrix.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"{'setup':18} {'test':10} {'c':>4} {'ok req/s':>8} {'range':>15} {'p99 ms':>8} {'ok %':>7} {'MB':>5}")
    for r in rows:
        print(f"{r['setup']:18} {r['test']:10} {r['connections']:>4} {r['rps']:>8,} "
              f"{r['rps_min']:>7,}-{r['rps_max']:<7,} {r['p99_ms']:>8} {r['expected_pct']:>7} {r['peak_memory_mb']:>5}{'' if r['valid'] == 'yes' else '  FAILED'}")


if __name__ == "__main__":
    main()
