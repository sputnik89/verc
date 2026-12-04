# Verc

Verc checks memory safety in a restricted subset of sequential C using symbolic execution and Z3. It detects use-after-free, use-after-scope, double free, null dereference, invalid free, and out-of-bounds access, and reports concrete inputs and source-level traces.

## Quick start

Use Python 3.10 or later. With uv installed, run these commands from the repository root:

```sh
uv sync --locked
uv run --locked verc examples/safe.c
uv run --locked verc --entry verify examples/use_after_free.c
uv run --locked verc --solver-mode incremental-cache --json examples/safe.c
```

The use-after-free example intentionally exits with code 1. Verdicts are `SAFE` (0), `UNSAFE` (1), `INCOMPLETE` (2), and `UNSUPPORTED` (3). `SAFE` applies to the modeled subset; a reachable exploration bound produces `INCOMPLETE`.

The default solver mode is `baseline`; `incremental` and `incremental-cache` enable constraint reuse and optional exact-query caching. `--entry`, `--loop-bound`, `--recursion-bound`, and `--timeout-ms` configure exploration. Use `verc --help` for options. `python -m verc` provides the same CLI in an activated environment.

For a pip installation instead of uv, create and activate a Python 3.10+ virtual environment, then run `python -m pip install -e .`. Dependencies and package metadata are defined in `pyproject.toml`; `uv.lock` pins the environment used by the uv commands.

## Develop and evaluate

```sh
uv run --locked python -m unittest discover -s tests -v
uv run --locked python -m benchmarks
uv run --locked python -m tests.stress --cases 600
```

Benchmarks check expected verdicts and replay counterexample inputs. New results go to ignored, timestamped directories under `artifacts/benchmarks/`. Selected reference runs are preserved under `benchmarks/results/`.

The [pointer stress suite](tests/README.md#differential-pointer-stress-suite) checks generated programs and their error witnesses against an independent concrete-memory oracle in all three solver modes. New runs write to `artifacts/stress/`, while the 600-case reference summary and archive live under [`tests/stress/results/2026-12-01/`](tests/stress/results/2026-12-01/).

## Repository guide

| Location | Purpose |
|---|---|
| `src/verc/` | Installable verifier package and CLI |
| [tests/](tests/README.md) | Layered unit suites (`unit/`) and generative differential-oracle stress testing (`stress/`) |
| `examples/` | Small quick-start programs |
| [benchmarks/](benchmarks/README.md) | Solver performance harness, verdict-grouped C workloads (`cases/`), and reference results |
| [docs/language.md](docs/language.md) | Supported C subset, bounds, and verdict semantics |
| [docs/architecture.md](docs/architecture.md) | Implementation layers, solver strategies, and API |
| [docs/evaluation.md](docs/evaluation.md) | Recorded findings and limitations |
| `project/` | Course deliverables: [`proposal/`](project/proposal/), [`report/`](project/report/), and [`presentation/`](project/presentation/README.md) |
| `artifacts/` | Ignored local outputs created on demand by benchmark and stress runs |

Keep verifier implementation under `src/verc/`, correctness checks under `tests/`, and performance measurement under `benchmarks/`. Put runnable user examples in `examples/`, technical design and evaluation notes in `docs/`, and formal course deliverables under `project/`. Generated programs, logs, and scratch results belong under `artifacts/`; retain published benchmark and stress-test evidence under `benchmarks/results/` and `tests/stress/results/`.
