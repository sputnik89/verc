# Solver Reuse Benchmark Harness (`benchmarks/`)

`benchmarks/` measures verification wall-clock time, Z3 solver time, query counts, and cache hit rates across `baseline`, `incremental`, and `incremental-cache` modes on 30 fixed C workloads, while checking every verdict and replaying `UNSAFE` counterexample witnesses.

## Directory layout

| Path | Role |
|---|---|
| `cases/safe/` | 14 verified-safe workloads (aliases, symbolic indices/sizes, VLAs, branches, loops, calls, recursion, and repeated-access reuse) |
| `cases/unsafe/` | 12 bug-triggering workloads spanning all six spatial and temporal violation kinds |
| `cases/incomplete/` | 4 workloads reaching loop/recursion cutoffs or guarded undefined behavior (overflow, uninitialized read) |
| `manifest.json` | Workload registry defining `name`, `file`, `category`, `entry`, `expected_status`, `expected_kind` / `expected_reason`, and custom bounds |
| `__main__.py` | Package entry point for `python -m benchmarks` |
| `runner.py` | Subprocess trial driver, mode-order rotation, and concrete C witness replay |
| `report.py` | Per-case median/range statistics, geometric-mean aggregation, CSV/JSON serialization, and SHA-256 provenance |
| [`results/2026-11-30/`](results/2026-11-30/) | Preserved 5-repetition reference benchmark data and source snapshot (analyzed in [`docs/evaluation.md`](../docs/evaluation.md)) |

## Running the benchmark harness

Run commands from the repository root after installing the environment (`uv sync --locked`).

Run the full 30-case suite with the standard protocol (1 warmup + 5 measured repetitions per case and solver mode, 540 worker subprocesses total):

```sh
uv run --locked python -m benchmarks
```

Run one or more specific cases by manifest name:

```sh
uv run --locked python -m benchmarks --case safe_repeated_access --case safe_branch_tree
```

Run a fast single-pass check or customize repetitions, timeouts, and output location:

```sh
uv run --locked python -m benchmarks --repetitions 1 --warmups 0
uv run --locked python -m benchmarks --repetitions 5 --warmups 1 --output artifacts/benchmarks/my-run
```

| Flag | Default | Description |
|---|---|---|
| `--repetitions N` | `5` | Measured trials per `(case, mode)` after warmups (`>= 1`) |
| `--warmups N` | `1` | Unrecorded warmup trials per `(case, mode)` (`>= 0`, still checked for correctness) |
| `--case NAME` | all 30 | Manifest case name to run; pass `--case` multiple times to select a subset |
| `--output PATH` | `artifacts/benchmarks/<UTC-timestamp>` | Destination directory for `results.json`, `summary.csv`, and `runs.csv` (must not already exist) |
| `--solver-timeout-ms MS` | `1000` | Per-query Z3 timeout passed to `verc.verify()` |
| `--timeout-seconds SEC` | `30` | Hard wall-clock timeout per isolated Python worker subprocess |

### Measurement protocol and exit status

- **Subprocess isolation:** Every `(case, mode, round)` trial runs in a fresh Python subprocess with `PYTHONHASHSEED=0` and `PYTHONDONTWRITEBYTECODE=1`, rotating the order of `baseline`, `incremental`, and `incremental-cache` across cases and rounds so OS/library caching does not favor one mode.
- **Timing boundary:** Worker subprocesses time `verc.verify()` directly (`perf_counter()`), excluding Python startup, imports, C file reading, JSON serialization, and witness replay.
- **Correctness & witness replay:** Every trial must match `manifest.json` (`expected_status`, `expected_kind`, and `expected_reason`). On the first measured repetition (`repetition == 0`) of each `UNSAFE` case, the runner appends a concrete C wrapper `benchmark_replay()` passing the reported witness inputs and verifies under `baseline` that the exact violation kind and source location reproduce.
- **Exit code:** Exits `0` when `failures` is empty across all warmups, measured trials, and witness replays (`1` otherwise; normal verifier `UNSAFE`/`INCOMPLETE` verdicts on expected cases count as passing).

## Reported metrics and output files

During execution, the harness prints `[k/N] <case_name>: ok|FAILED` as each case finishes, followed by a JSON summary (`failures`, `replays`, `aggregates`) and the output path (`artifacts/benchmarks/<UTC-timestamp>/`). Each output directory contains `results.json`, `summary.csv`, and `runs.csv`.

### 1. Suite-level aggregate metrics (`stdout` and `results.json["aggregates"]`)

Computed for each solver mode across all cases whose measured repetitions succeeded in all three modes:

| Metric | Meaning |
|---|---|
| `mode` | Solver backend (`baseline`, `incremental`, or `incremental-cache`) |
| `cases` | Number of complete benchmark cases included in the aggregate (`30` on a clean full run) |
| `total_seconds` | Sum of per-case median `verify()` wall-clock times (parsing, validation, symbolic execution, `z3.simplify`, cache lookup/insertion, and Z3 solving) |
| `solver_seconds` | Sum of per-case median Z3 engine times (assertion loading, `solver.check()`, model extraction, and incremental `push`/`pop`; excludes solver construction, `z3.simplify`, and Python cache hashing) |
| `solver_calls` | Sum of per-case median nontrivial Z3 `solver.check()` calls (conditions folded to `True`/`False` by `z3.simplify` make `0` calls) |
| `cache_hits` | Sum of per-case median Z3 checks bypassed via exact AST cache hits (`0` in `baseline` and `incremental`; excludes `z3.simplify` shortcuts) |
| `geomean_speedup` | Equal-weight geometric mean of per-case `speedup` values relative to `baseline` (distinct from the aggregate time ratio `baseline.total_seconds / mode.total_seconds`) |

### 2. Per-case summary metrics (`summary.csv` and `results.json["summaries"]`)

One row per `(case, mode)` summarizing the valid measured repetitions:

| Column / Field | Meaning |
|---|---|
| `case`, `category`, `mode`, `expected_status` | Manifest workload identifier, feature category, solver mode, and expected verdict |
| `valid_runs`, `failed_runs` | Counts of measured repetitions that matched or failed `manifest.json` expectations |
| `total_seconds` | Median `verify()` runtime (seconds) across `valid_runs` |
| `min_seconds`, `max_seconds` | Minimum and maximum `verify()` runtime (seconds) across `valid_runs` |
| `solver_seconds` | Median Z3 solver time (seconds) across `valid_runs` |
| `solver_calls` | Median nontrivial Z3 `solver.check()` count across `valid_runs` |
| `cache_hits` | Median exact-query cache hit count across `valid_runs` |
| `speedup` | Per-case wall-clock speedup vs. baseline: `median(baseline total_seconds) / median(mode total_seconds)` |

### 3. Raw trial, replay, and provenance records (`runs.csv` and `results.json`)

- **`runs.csv`** (one row per measured repetition): `case`, `mode`, `repetition`, `matches_expected`, `total_seconds`, `status`, `solver_seconds`, `solver_calls`, and `cache_hits` (`results.json["runs"]` additionally retains the full serialized `Result` and counterexample trace).
- **`results.json["replays"]`**: one entry per `(unsafe_case, mode)` recording `passed`, concrete witness `inputs`, and the baseline replay `result`.
- **`results.json["failures"]`**: any unexpected verdicts, timeouts, worker errors, or failed replays (`[]` when clean).
- **`results.json["metadata"]`**: UTC timestamp, OS/CPU platform, Python/`pycparser`/`z3-solver` versions, CLI parameters, timing boundary note, and `source_sha256` digests of `src/verc/**/*.py`, `benchmarks/**/*.py`, `benchmarks/cases/**/*.c`, `manifest.json`, `pyproject.toml`, and `uv.lock`.
