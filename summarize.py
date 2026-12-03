"""Collect oha results into results/summary.json and print a Markdown table.

Usage: python3 -I summarize.py label [label ...]
"""

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def read_number(path: Path):
    return int(path.read_text().strip()) if path.exists() else None


def scenario(label: str, name: str) -> dict:
    data = json.loads((RESULTS / f"{label}-{name}.json").read_text())
    summary, pct = data["summary"], data["latencyPercentiles"]
    codes = data["statusCodeDistribution"]
    ok = sum(n for code, n in codes.items() if code in ("200", "302"))
    total = sum(codes.values()) + sum(data.get("errorDistribution", {}).values())

    return {
        "rps": round(summary["requestsPerSec"]),
        "p50_ms": round(pct["p50"] * 1000, 2),
        "p90_ms": round(pct["p90"] * 1000, 2),
        "p99_ms": round(pct["p99"] * 1000, 2),
        "success_rate": round(summary["successRate"] * 100, 2),
        "expected_status_rate": round(ok / total * 100, 2) if total else 0,
        "requests": total,
        "status_codes": codes,
        "errors": data.get("errorDistribution", {}),
        "peak_memory_mb": read_number(RESULTS / f"{label}-{name}-memory-mb.txt"),
    }


def main(labels: list[str]) -> None:
    summary = {}
    for label in labels:
        summary[label] = {
            "cold_start_ms": read_number(RESULTS / f"{label}-cold-start-ms.txt"),
            "redirect": scenario(label, "redirect"),
            "dashboard": scenario(label, "dashboard"),
        }
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    print("| App | Scenario | req/s | p50 ms | p90 ms | p99 ms | OK % | Peak MB |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for label, result in summary.items():
        for name in ("redirect", "dashboard"):
            r = result[name]
            print(f"| {label} | {name} | {r['rps']:,} | {r['p50_ms']} | {r['p90_ms']} | {r['p99_ms']} "
                  f"| {r['expected_status_rate']} | {r['peak_memory_mb']} |")
    for label, result in summary.items():
        if result["cold_start_ms"] is not None:
            print(f"cold start {label}: {result['cold_start_ms']} ms")


if __name__ == "__main__":
    main(sys.argv[1:])
