# Architecture

The public entry point is `verc.verify()`. It validates options, parses and validates the full input program, and runs a depth-first symbolic executor. The CLI in `verc.cli` renders the resulting diagnostics; both `verc` and `python -m verc` use that CLI.

## Components

- `frontend/` parses C and rejects unsupported constructs before execution.
- `program/` defines types, symbolic values, allocation contents and lifetimes, and the modeled C arithmetic semantics.
- `execution/` maintains the path worklist, call frames, scopes, heap snapshots, and safety checks. Branches retain separate states so changes on one path do not affect siblings.
- `smt/` checks feasibility and safety formulas, supplies witness models, and records solver metrics.
- `diagnostics.py` records verdicts and instantiates source traces with a counterexample model.

The executor accumulates path constraints and asks whether a safety condition can fail. A satisfiable violation query provides a model for concrete inputs and trace values. Unknown queries and reachable exploration bounds contribute incomplete reasons. A confirmed violation takes precedence over incomplete paths.

## Solver strategies

Choose a backend with `--solver-mode` or `verify(source, solver_mode="incremental-cache")`:

| Mode | Behavior |
|---|---|
| `baseline` (default) | Create a fresh solver for every nontrivial query. |
| `incremental` | Keep a solver for the verification run, preserve the common path-constraint prefix, and replace the changed suffix with push/pop. Each query condition has its own temporary scope. |
| `incremental-cache` | Add a per-run cache of exact queries to incremental solving. |

Cache keys contain the ordered path constraints and simplified query condition as Z3 ASTs, including memory-content and bound expressions. They distinguish symbol sorts and never use source location or allocation ID alone. Logically equivalent but structurally different queries need not hit. Unknown results are not cached. A cached SAT result without a model is checked again if a counterexample witness is requested. The cache retains entries until that verification run ends; it has no size limit yet.

`solver_calls` counts actual Z3 checks; `cache_hits` counts checks avoided by the cache. Trivial conditions settled by simplification count toward neither. `solver_seconds` measures assertion loading, checking, model retrieval, and incremental stack maintenance. Solver construction, simplification, and cache bookkeeping are included only in the benchmark's total verification runtime. Different modes may choose different valid witnesses or reach different timeout outcomes.

## Public API

```python
from verc import verify

result = verify(source, entry="main", solver_mode="incremental-cache")
print(result.status, result.solver_calls, result.cache_hits)
```

The installed package contains only the verifier. Examples, regression tests, generated stress suites, and the benchmark runner remain repository resources. Correctness tooling lives under `tests/` (`tests/unit/` for deterministic regressions and `tests/stress/` for generative oracle suites); solver performance evaluation lives under `benchmarks/`. From the repository root after installing the package, run `python -m tests.stress` for pointer stress testing or `python -m benchmarks` for performance evaluation. See the [test guide](../tests/README.md) and [benchmark guide](../benchmarks/README.md) for commands and output locations.
