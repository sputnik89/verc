"""Compare solver modes in isolated processes and check expected outcomes."""

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from statistics import geometric_mean, median
import subprocess
import sys
from time import perf_counter

import pycparser
import z3

from verc import Unsupported, verify
from verc.smt.solver import SOLVER_MODES


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "benchmarks/manifest.json"


def worker(case, mode, timeout_ms, replay_inputs=None):
    path = ROOT / "benchmarks" / case["file"]
    source = path.read_text(encoding="utf-8")
    entry = case["entry"]
    if replay_inputs is not None:
        # Inputs retain parameter order from the verifier's JSON result. Spell
        # INT_MIN without an out-of-subset positive integer token.
        args = ["(-2147483647 - 1)" if value == -(2**31) else str(value)
                for value in replay_inputs.values()]
        source += f"\nint benchmark_replay(void) {{ return {entry}({', '.join(args)}); }}\n"
        entry = "benchmark_replay"
    start = perf_counter()
    try:
        result = asdict(verify(
            source, filename=case["file"], entry=entry, solver_mode=mode,
            loop_bound=case.get("loop_bound", 8),
            recursion_bound=case.get("recursion_bound", 8), timeout_ms=timeout_ms,
        ))
    except Unsupported as error:
        result = {"status": "UNSUPPORTED", "reason": str(error)}
    return {"total_seconds": perf_counter() - start, "result": result}


def invoke(case, mode, options, replay_inputs=None):
    command = [sys.executable, "-m", "benchmarks.run", "--worker", "--case", case["name"],
               "--mode", mode, "--solver-timeout-ms", str(options.solver_timeout_ms)]
    if replay_inputs is not None:
        command.extend(["--replay-inputs", json.dumps(replay_inputs)])
    try:
        completed = subprocess.run(
            command, cwd=ROOT, text=True, capture_output=True, check=True,
            timeout=options.timeout_seconds,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"},
        )
        return json.loads(completed.stdout)
    except subprocess.TimeoutExpired:
        return {"result": {"status": "TIMEOUT", "reason": "benchmark process timeout"}}
    except subprocess.CalledProcessError as error:
        return {"result": {"status": "ERROR", "reason": error.stderr}}


def matches_expected(case, result):
    if result["status"] != case["expected_status"]:
        return False
    if case.get("expected_kind") != (result.get("violation") or {}).get("kind"):
        return False
    reason = case.get("expected_reason")
    return not reason or any(reason in item for item in result.get("incomplete_reasons", []))


def summarize(cases, rows):
    summaries = []
    for case in cases:
        baseline = [r["total_seconds"] for r in rows if r["case"] == case["name"]
                    and r["mode"] == "baseline" and r["matches_expected"]]
        for mode in SOLVER_MODES:
            group = [r for r in rows if r["case"] == case["name"] and r["mode"] == mode]
            valid = [r for r in group if r["matches_expected"]]
            summary = {"case": case["name"], "category": case["category"], "mode": mode,
                       "expected_status": case["expected_status"],
                       "valid_runs": len(valid), "failed_runs": len(group) - len(valid)}
            if valid:
                timings = [r["total_seconds"] for r in valid]
                summary.update(total_seconds=median(timings), min_seconds=min(timings),
                               max_seconds=max(timings),
                               solver_seconds=median(r["result"]["solver_seconds"] for r in valid),
                               solver_calls=median(r["result"]["solver_calls"] for r in valid),
                               cache_hits=median(r["result"]["cache_hits"] for r in valid),
                               speedup=median(baseline) / median(timings) if baseline else None)
            summaries.append(summary)
    return summaries


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def metadata(options):
    files = sorted((ROOT / "src/verc").rglob("*.py")) + sorted((ROOT / "benchmarks/cases").glob("*.c"))
    files += [MANIFEST, Path(__file__).resolve(), ROOT / "pyproject.toml", ROOT / "uv.lock"]
    return {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "platform": platform.platform(),
        "machine": platform.machine(), "z3": z3.get_version_string(),
        "z3_solver_package": version("z3-solver"),
        "pycparser": pycparser.__version__, "repetitions": options.repetitions,
        "warmups": options.warmups, "solver_timeout_ms": options.solver_timeout_ms,
        "process_timeout_seconds": options.timeout_seconds,
        "timing": "verify() including parsing; excludes interpreter startup, imports, file I/O, and replay",
        "source_sha256": {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in files},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--solver-timeout-ms", type=int, default=1000)
    parser.add_argument("--output", type=Path,
                        help="new output directory (default: artifacts/benchmarks/<UTC timestamp>)")
    parser.add_argument("--case", action="append", help="case name (repeat to select several)")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--mode", choices=SOLVER_MODES, default="baseline", help=argparse.SUPPRESS)
    parser.add_argument("--replay-inputs", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if (options.repetitions < 1 or options.warmups < 0 or options.timeout_seconds <= 0
            or not 1 <= options.solver_timeout_ms <= 2**32 - 1):
        parser.error("repetitions and timeouts must be positive; warmups must be nonnegative")
    cases = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if options.case:
        missing = set(options.case) - {case["name"] for case in cases}
        if missing:
            parser.error(f"unknown cases: {', '.join(sorted(missing))}")
        cases = [case for case in cases if case["name"] in options.case]
    if options.worker:
        if len(cases) != 1:
            parser.error("worker requires exactly one case")
        print(json.dumps(worker(cases[0], options.mode, options.solver_timeout_ms,
                                json.loads(options.replay_inputs) if options.replay_inputs else None)))
        return 0

    if options.output is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        options.output = ROOT / "artifacts/benchmarks" / timestamp
    # Reserve a fresh directory before doing any work so prior results are never overwritten.
    try:
        options.output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error(f"output directory already exists: {options.output}; choose a new directory")

    rows, replays, failures = [], [], []
    for index, case in enumerate(cases):
        for round_index in range(-options.warmups, options.repetitions):
            # Rotate modes to reduce systematic execution-order effects.
            offset = (index + round_index) % len(SOLVER_MODES)
            for mode in SOLVER_MODES[offset:] + SOLVER_MODES[:offset]:
                data = invoke(case, mode, options)
                valid = matches_expected(case, data["result"])
                if not valid:
                    failures.append({"case": case["name"], "mode": mode,
                                     "round": round_index, "result": data["result"]})
                if round_index >= 0:
                    rows.append({"case": case["name"], "mode": mode, "repetition": round_index,
                                 "matches_expected": valid, **data})
                if round_index == 0 and valid and data["result"].get("violation"):
                    violation = data["result"]["violation"]
                    # Check each backend's witness using the independent baseline.
                    replay = invoke(case, "baseline", options, violation["inputs"])
                    found = replay["result"].get("violation") or {}
                    passed = (replay["result"]["status"] == "UNSAFE"
                              and found.get("kind") == violation["kind"]
                              and found.get("location") == violation["location"])
                    replays.append({"case": case["name"], "mode": mode, "passed": passed,
                                    "inputs": violation["inputs"], "result": replay["result"]})
                    if not passed:
                        failures.append({"case": case["name"], "mode": mode, "replay": replay})
        print(f"[{index + 1}/{len(cases)}] {case['name']}: "
              f"{'FAILED' if any(f['case'] == case['name'] for f in failures) else 'ok'}", flush=True)

    summaries = summarize(cases, rows)
    # Aggregate only cases with every repetition correct in all three modes.
    complete = {case["name"] for case in cases if all(
        s["valid_runs"] == options.repetitions for s in summaries if s["case"] == case["name"])}
    aggregates = []
    for mode in SOLVER_MODES:
        group = [s for s in summaries if s["mode"] == mode and s["case"] in complete]
        aggregates.append({"mode": mode, "cases": len(group),
                           **{field: sum(s[field] for s in group) for field in
                              ("total_seconds", "solver_seconds", "solver_calls", "cache_hits")},
                           "geomean_speedup": geometric_mean(s["speedup"] for s in group) if group else None})
    report = {"metadata": metadata(options), "failures": failures, "replays": replays,
              "aggregates": aggregates, "summaries": summaries, "runs": rows}
    (options.output / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_csv(options.output / "summary.csv", summaries)
    write_csv(options.output / "runs.csv", [
        {key: value for key, value in row.items() if key != "result"} |
        {key: row["result"].get(key) for key in ("status", "solver_seconds", "solver_calls", "cache_hits")}
        for row in rows
    ])
    print(json.dumps({"failures": len(failures), "replays": len(replays), "aggregates": aggregates}, indent=2))
    print(f"Results: {options.output}")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
