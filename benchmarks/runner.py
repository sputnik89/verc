"""Compare solver modes in isolated processes and replay counterexample witnesses."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from verc import Unsupported, verify
from verc.smt.solver import SOLVER_MODES
from .report import metadata, write_report


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "benchmarks/manifest.json"


def worker(case: dict, mode: str, timeout_ms: int, replay_inputs: dict[str, int] | None = None) -> dict:
    path = ROOT / "benchmarks" / case["file"]
    source = path.read_text(encoding="utf-8")
    entry = case["entry"]
    if replay_inputs is not None:
        # Inputs retain parameter order from the verifier's JSON result. Spell
        # INT_MIN without an out-of-subset positive integer token.
        args = [
            "(-2147483647 - 1)" if value == -(2**31) else str(value)
            for value in replay_inputs.values()
        ]
        source += f"\nint benchmark_replay(void) {{ return {entry}({', '.join(args)}); }}\n"
        entry = "benchmark_replay"
    start = perf_counter()
    try:
        result = asdict(verify(
            source,
            filename=case["file"],
            entry=entry,
            solver_mode=mode,
            loop_bound=case.get("loop_bound", 8),
            recursion_bound=case.get("recursion_bound", 8),
            timeout_ms=timeout_ms,
        ))
    except Unsupported as error:
        result = {"status": "UNSUPPORTED", "reason": str(error)}
    return {"total_seconds": perf_counter() - start, "result": result}


def invoke(case: dict, mode: str, options, replay_inputs: dict[str, int] | None = None) -> dict:
    command = [
        sys.executable, "-m", "benchmarks", "--worker", "--case", case["name"],
        "--mode", mode, "--solver-timeout-ms", str(options.solver_timeout_ms),
    ]
    if replay_inputs is not None:
        command.extend(["--replay-inputs", json.dumps(replay_inputs)])
    try:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
            timeout=options.timeout_seconds,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"},
        )
        return json.loads(completed.stdout)
    except subprocess.TimeoutExpired:
        return {"result": {"status": "TIMEOUT", "reason": "benchmark process timeout"}}
    except subprocess.CalledProcessError as error:
        return {"result": {"status": "ERROR", "reason": error.stderr}}


def matches_expected(case: dict, result: dict) -> bool:
    if result["status"] != case["expected_status"]:
        return False
    if case.get("expected_kind") != (result.get("violation") or {}).get("kind"):
        return False
    reason = case.get("expected_reason")
    return not reason or any(reason in item for item in result.get("incomplete_reasons", []))


def main() -> int:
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
        replay_args = json.loads(options.replay_inputs) if options.replay_inputs else None
        print(json.dumps(worker(cases[0], options.mode, options.solver_timeout_ms, replay_args)))
        return 0

    if options.output is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        options.output = ROOT / "artifacts/benchmarks" / timestamp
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
                    failures.append({
                        "case": case["name"], "mode": mode,
                        "round": round_index, "result": data["result"],
                    })
                if round_index >= 0:
                    rows.append({
                        "case": case["name"], "mode": mode, "repetition": round_index,
                        "matches_expected": valid, **data,
                    })
                if round_index == 0 and valid and data["result"].get("violation"):
                    violation = data["result"]["violation"]
                    # Check each backend's witness using the independent baseline.
                    replay = invoke(case, "baseline", options, violation["inputs"])
                    found = replay["result"].get("violation") or {}
                    passed = (
                        replay["result"]["status"] == "UNSAFE"
                        and found.get("kind") == violation["kind"]
                        and found.get("location") == violation["location"]
                    )
                    replays.append({
                        "case": case["name"], "mode": mode, "passed": passed,
                        "inputs": violation["inputs"], "result": replay["result"],
                    })
                    if not passed:
                        failures.append({"case": case["name"], "mode": mode, "replay": replay})
        status_label = "FAILED" if any(f["case"] == case["name"] for f in failures) else "ok"
        print(f"[{index + 1}/{len(cases)}] {case['name']}: {status_label}", flush=True)

    aggregates = write_report(
        options.output, metadata(ROOT, MANIFEST, options),
        cases, rows, replays, failures, options.repetitions,
    )
    print(json.dumps({"failures": len(failures), "replays": len(replays), "aggregates": aggregates}, indent=2))
    print(f"Results: {options.output}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
