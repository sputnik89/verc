"""Run generated pointer programs across all solver modes and check against the concrete oracle."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
from time import perf_counter

import z3

from verc import verify
from verc.smt.solver import SOLVER_MODES
from .generator import generate
from .oracle import expected


ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--cases", type=int, default=600)
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    if options.cases < 1:
        parser.error("cases must be positive")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = options.output or ROOT / "artifacts/stress" / timestamp
    output.mkdir(parents=True, exist_ok=False)
    (output / "cases").mkdir()
    records, failures = [], []
    statuses, families = Counter(), Counter()
    valuations = witnesses = calls = hits = 0
    start = perf_counter()
    for number, case in enumerate(generate(options.seed, options.cases), 1):
        source = case.source()
        (output / "cases" / f"{case.name}.c").write_text(source, encoding="utf-8")
        verdict, outcomes = expected(case)
        statuses[verdict] += 1
        families[case.family] += 1
        valuations += len(outcomes)
        for mode in SOLVER_MODES:
            record = {"case": case.name, "mode": mode, "expected": verdict}
            try:
                result = verify(
                    source, filename=f"{case.name}.c", entry="entry",
                    solver_mode=mode, timeout_ms=1000, loop_bound=8,
                )
                record.update(result=asdict(result), passed=result.status == verdict)
                calls += result.solver_calls
                hits += result.cache_hits
                if result.violation:
                    inputs = result.violation.inputs
                    args = (inputs["i"], inputs["j"], inputs["flag"])
                    oracle = outcomes.get(args, {"status": "OUTSIDE_DOMAIN"})
                    valid = oracle.get("kind") == result.violation.kind
                    if "index" in oracle:
                        valid &= oracle["index"] == result.violation.trace[-1].values.get("index")
                    record.update(witness_valid=valid, oracle_witness=oracle)
                    record["passed"] &= valid
                    witnesses += 1
            except Exception as error:
                record.update(passed=False, error=f"{type(error).__name__}: {error}")
            records.append(record)
            if not record["passed"]:
                failures.append(record)
        if number % 25 == 0 or number == options.cases:
            print(f"{number}/{options.cases} programs; {len(failures)} failures", flush=True)
    files = [
        *sorted((ROOT / "tests/stress").glob("*.py")),
        *sorted((ROOT / "src/verc").rglob("*.py")),
        ROOT / "uv.lock",
    ]
    summary = {
        "seed": options.seed,
        "programs": options.cases,
        "verification_runs": len(records),
        "concrete_valuations": valuations,
        "witnesses_checked": witnesses,
        "expected_statuses": dict(statuses),
        "families": dict(families),
        "failures": len(failures),
        "solver_calls": calls,
        "cache_hits": hits,
        "elapsed_seconds": perf_counter() - start,
        "python": platform.python_version(),
        "z3": z3.get_version_string(),
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files
        },
    }
    payload = {"summary": summary, "failures": failures, "runs": records}
    (output / "results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "source_sha256"}, indent=2))
    print(f"Results: {output}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
