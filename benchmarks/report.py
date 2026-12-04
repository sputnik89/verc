"""Statistical summaries, CSV/JSON serialization, and provenance metadata."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
from statistics import geometric_mean, median

import pycparser
import z3

from verc.smt.solver import SOLVER_MODES


def summarize(cases: list[dict], rows: list[dict]) -> list[dict]:
    """Compute per-case median/min/max runtimes, solver counts, and baseline speedups."""
    summaries = []
    for case in cases:
        baseline = [
            r["total_seconds"] for r in rows
            if r["case"] == case["name"] and r["mode"] == "baseline" and r["matches_expected"]
        ]
        for mode in SOLVER_MODES:
            group = [r for r in rows if r["case"] == case["name"] and r["mode"] == mode]
            valid = [r for r in group if r["matches_expected"]]
            summary = {
                "case": case["name"],
                "category": case["category"],
                "mode": mode,
                "expected_status": case["expected_status"],
                "valid_runs": len(valid),
                "failed_runs": len(group) - len(valid),
            }
            if valid:
                timings = [r["total_seconds"] for r in valid]
                summary.update(
                    total_seconds=median(timings),
                    min_seconds=min(timings),
                    max_seconds=max(timings),
                    solver_seconds=median(r["result"]["solver_seconds"] for r in valid),
                    solver_calls=median(r["result"]["solver_calls"] for r in valid),
                    cache_hits=median(r["result"]["cache_hits"] for r in valid),
                    speedup=median(baseline) / median(timings) if baseline else None,
                )
            summaries.append(summary)
    return summaries


def aggregate(cases: list[dict], summaries: list[dict], repetitions: int) -> list[dict]:
    """Sum per-case medians and compute geometric-mean speedups over complete cases."""
    complete = {
        case["name"] for case in cases
        if all(s["valid_runs"] == repetitions for s in summaries if s["case"] == case["name"])
    }
    aggregates = []
    for mode in SOLVER_MODES:
        group = [s for s in summaries if s["mode"] == mode and s["case"] in complete]
        aggregates.append({
            "mode": mode,
            "cases": len(group),
            **{
                field: sum(s[field] for s in group)
                for field in ("total_seconds", "solver_seconds", "solver_calls", "cache_hits")
            },
            "geomean_speedup": geometric_mean(s["speedup"] for s in group) if group else None,
        })
    return aggregates


def write_csv(path: Path, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def metadata(root: Path, manifest: Path, options) -> dict:
    files = (
        sorted((root / "src/verc").rglob("*.py"))
        + sorted((root / "benchmarks/cases").rglob("*.c"))
        + sorted((root / "benchmarks").glob("*.py"))
        + [manifest, root / "pyproject.toml", root / "uv.lock"]
    )
    return {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "z3": z3.get_version_string(),
        "z3_solver_package": version("z3-solver"),
        "pycparser": pycparser.__version__,
        "repetitions": options.repetitions,
        "warmups": options.warmups,
        "solver_timeout_ms": options.solver_timeout_ms,
        "process_timeout_seconds": options.timeout_seconds,
        "timing": "verify() including parsing; excludes interpreter startup, imports, file I/O, and replay",
        "source_sha256": {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in files
        },
    }


def write_report(
    output: Path, meta: dict, cases: list[dict], rows: list[dict],
    replays: list[dict], failures: list[dict], repetitions: int,
) -> list[dict]:
    summaries = summarize(cases, rows)
    aggregates = aggregate(cases, summaries, repetitions)
    payload = {
        "metadata": meta,
        "failures": failures,
        "replays": replays,
        "aggregates": aggregates,
        "summaries": summaries,
        "runs": rows,
    }
    (output / "results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    write_csv(output / "summary.csv", summaries)
    write_csv(output / "runs.csv", [
        {key: value for key, value in row.items() if key != "result"} |
        {key: row["result"].get(key) for key in ("status", "solver_seconds", "solver_calls", "cache_hits")}
        for row in rows
    ])
    return aggregates
