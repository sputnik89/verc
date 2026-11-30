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
uv run --locked python -m benchmarks.run
```

Benchmarks check expected verdicts and replay counterexample inputs. New results go to ignored, timestamped directories under `artifacts/benchmarks/`. Selected reference runs are preserved under `benchmarks/results/`.

## Repository guide

| Location | Purpose |
|---|---|
| `src/verc/` | Installable verifier package and CLI |
| `tests/` | Semantic and solver regression tests |
| `examples/` | Small quick-start programs |
| [benchmarks/](benchmarks/README.md) | Cases, expected outcomes, runner, and reference results |
| [docs/language.md](docs/language.md) | Supported C subset, bounds, and verdict semantics |
| [docs/architecture.md](docs/architecture.md) | Implementation layers, solver strategies, and API |
| [docs/evaluation.md](docs/evaluation.md) | Recorded findings and limitations |
| [docs/project/](docs/project/) | Project proposal and supporting documents |
| `artifacts/` | Ignored local outputs and temporary files |
