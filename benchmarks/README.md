# Solver reuse evaluation

The suite contains 30 small C programs: 14 expected `SAFE`, 12 expected `UNSAFE`, and four expected `INCOMPLETE`. The manifest records the entry point, expected verdict, violation kind or incomplete reason, and any nondefault exploration bounds. Cases cover aliases, allocation failure, symbolic indices and sizes, branches, loops, calls, recursion, automatic storage lifetime, characters, and undefined behavior.

Two cases deliberately exercise reuse: `safe_repeated_access` repeats accesses at one symbolic index for 32 iterations, while `safe_branch_tree` explores combinations of four independent branch conditions. The remaining cases include small checks with few or no solver calls, where bookkeeping overhead may outweigh reuse.

## Reproduce

From the repository root, with Python 3.10 or later and the package installed (`uv sync --locked`):

```sh
uv run --locked python -m unittest discover -s tests -v
uv run --locked python -m benchmarks.run --repetitions 5 --warmups 1
```

The lockfile records the development environment. The historical reference run and its original source snapshot are documented in [the evaluation report](../docs/evaluation.md).

Use `--case safe_repeated_access` to select a case; repeat `--case` for several. `--output PATH` selects a new output directory. Existing output directories are rejected to prevent overwriting a previous run. `--solver-timeout-ms` defaults to 1000 per query, and `--timeout-seconds` defaults to 30 per worker process. Normal verifier exit codes do not signal a failed benchmark: the runner exits nonzero if an expected verdict, violation, incomplete reason, or witness replay fails, or a worker errors or times out.

## Measurement and correctness checks

- Run each case and solver mode in a fresh process, sequentially, with deterministic Python hashing. Rotate mode order across cases and repetitions. One unrecorded warmup per case/mode precedes five measured repetitions; solver state and query caches never persist between runs.
- Measure `verify()` from parsing through result construction. Interpreter startup, imports, source-file reading, result serialization, and witness replay are excluded. The process timeout includes startup and imports.
- Check every warmup and measured verdict against the manifest. Unsafe cases must have the expected violation kind; incomplete cases must contain the expected reason. All three modes run the same program with the same bounds and per-query timeout.
- Replay the first measured unsafe witness from each mode by adding a wrapper with concrete entry arguments and checking it with the baseline backend. Require the same violation kind and original source location. This validates the reported inputs under the verifier's memory model; allocator outcomes remain nondeterministic. It is not native C execution or an independent proof of the memory model.
- Report per-case medians, minimums, and maximums for total runtime, and medians for solver time, calls, and cache hits. A cache hit counts a skipped Z3 check, not a simplification shortcut. SAT feasibility entries without models must be solved again when a witness is needed; unknown results are never reused.
- Aggregate only cases whose measured repetitions all match expectations in every mode. Aggregate times and counts are sums of per-case medians. Geometric mean speedup weights each case equally and differs from the ratio of aggregate times. Failures and replay results remain in the raw report even if a case is excluded from aggregates.

`solver_seconds` includes assertion loading, checks, model retrieval, and incremental stack operations. It excludes solver construction, formula simplification, and cache lookup/insertion; those costs remain included in total runtime. Compare total runtime when judging the optimization's benefit.

## Outputs and reference runs

Each ordinary run writes to a fresh `artifacts/benchmarks/<UTC timestamp>/` directory, which Git ignores. Every run produces:

- `results.json`: environment and source SHA-256 hashes, all measured results and traces, replay checks, failures, per-case summaries, and aggregates.
- `runs.csv`: one row per measured case/mode/repetition.
- `summary.csv`: per-case medians, ranges, counts, and speedups relative to baseline.

Keep scratch measurements under `artifacts/`. To retain a run as project evidence, copy its complete directory to a descriptive, unique directory under `benchmarks/results/`, include the corresponding source snapshot or source revision, and link it from `docs/evaluation.md`. Treat retained runs as immutable.

The [2026-11-30 reference run](results/2026-11-30/) contains the original result files and a verified source archive. [Findings and limitations](../docs/evaluation.md) are kept separately from this runner guide.
