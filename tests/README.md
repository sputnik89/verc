# Correctness Test Suites (`tests/`)

`tests/` contains two complementary correctness harnesses: fast deterministic unit regressions (`tests/unit/`) and a seeded random C program generator paired with a pure-Python concrete memory oracle (`tests/stress/`). Run all commands below from the repository root after syncing the environment (`uv sync --locked`).

## Directory layout

| Path | Role |
|---|---|
| `unit/helpers.py` | `ModeTestCase`, `MultiModeTestCase`, and `@expand_solver_modes` (expands suites across `baseline`, `incremental`, and `incremental-cache`) |
| `unit/test_frontend.py` | Comment/header blanking, source coordinate preservation, array initializers, and whole-AST subset validation |
| `unit/test_semantics.py` | Integer/character promotions and narrowing, C99 truncating division, `sizeof`/`size_t`, loops, short-circuiting, calls, recursion, and cutoffs |
| `unit/test_memory.py` | `malloc`/`free`, local arrays, VLAs, multidimensional row decay, one-past pointers, symbolic read-over-write aliasing, and all six `UNSAFE` kinds |
| `unit/test_solver.py` | `QuerySolver` prefix stack synchronization (`_sync`), AST cache keys, feasibility-to-witness upgrades, and `z3.unknown` handling |
| `stress/__main__.py` | Package entry point for `python -m tests.stress` |
| `stress/generator.py` | Seeded C pointer-program generator across four families (`contents`, `initialization`, `offsets`, `lifetime`) |
| `stress/oracle.py` | Independent concrete-memory interpreter using Python lists and liveness flags (zero imports from `verc` or Z3) |
| `stress/runner.py` | Differential test runner verifying all solver modes and `UNSAFE` witnesses against `oracle.py` |
| [`stress/results/2026-12-01/`](stress/results/2026-12-01/) | Preserved 600-program reference summary (`summary.json`) and compressed run log (`results.json.gz`) |

## Running the unit test harness (`tests/unit/`)

Run all 123 deterministic unit tests across every solver mode:

```sh
uv run --locked python -m unittest discover -s tests -v
```

Run a single layer module (still testing `baseline`, `incremental`, and `incremental-cache`):

```sh
uv run --locked python -m unittest tests.unit.test_frontend -v
uv run --locked python -m unittest tests.unit.test_semantics -v
uv run --locked python -m unittest tests.unit.test_memory -v
uv run --locked python -m unittest tests.unit.test_solver -v
```

Run one generated mode class or individual test method:

```sh
uv run --locked python -m unittest tests.unit.test_memory.CachedMemoryModelTests.test_vla_lengths_are_evaluated_once -v
```

### Unit harness output

`unittest` prints per-test status (`ok`, `FAIL`, or `ERROR`) for each expanded backend class (`Baseline*`, `Incremental*`, `Cached*`), total elapsed runtime (`Ran 123 tests in ...s`), assertion tracebacks for any failure, and exits with code `0` when all tests pass (or `1` on any failure/error). Discovery skips `tests/stress/` automatically because stress modules do not use the `test_*.py` prefix.

## Differential pointer stress suite

`tests/stress/` generates bounded C pointer programs over `int`, `char`, `signed char`, and `unsigned char` buffers, enumerates every guarded input tuple `(i, j, flag)` in `oracle.py` to establish the ground-truth verdict (`UNSAFE` over `INCOMPLETE` over `SAFE`), and checks that `verc.verify()` matches the oracle in all three solver modes and produces valid concrete witnesses.

### Running the stress harness

Run the default 600-program suite (`--seed 20261202 --cases 600`):

```sh
uv run --locked python -m tests.stress
```

Run a quick smoke check, explore a new seed, or write to a specific new directory:

```sh
uv run --locked python -m tests.stress --cases 40
uv run --locked python -m tests.stress --cases 200 --seed 42
uv run --locked python -m tests.stress --cases 100 --output artifacts/stress/my-run
```

| Flag | Default | Description |
|---|---|---|
| `--cases N` | `600` | Number of random C programs to generate (cycled evenly across the four bug families) |
| `--seed INT` | `20261202` | Deterministic RNG seed controlling program generation |
| `--output PATH` | `artifacts/stress/<UTC-timestamp>` | Output directory for generated `.c` files and `results.json` (must not already exist) |

The runner prints progress every 25 programs (`25/600 programs; 0 failures`), prints the JSON summary block at completion, and exits `0` only if every mode matches the oracle and every `UNSAFE` witness reproduces the expected violation in `oracle.py` (`1` otherwise).

### Reported stress metrics and output files

Each run creates `<output>/cases/<NNNN>_<family>.c` (all generated C sources) and `<output>/results.json` containing `summary`, `failures`, and `runs`. Both stdout and `results.json["summary"]` report:

| Metric | Meaning |
|---|---|
| `seed` | RNG seed used by `generator.py` |
| `programs` | Total generated C programs (`--cases`) |
| `verification_runs` | Total `verc.verify()` invocations (`3 * programs`, covering `baseline`, `incremental`, and `incremental-cache`) |
| `concrete_valuations` | Total guarded `(i, j, flag)` input tuples evaluated by the concrete Python oracle across all programs |
| `witnesses_checked` | Number of `UNSAFE` counterexamples re-evaluated in `oracle.py` (verifying both bug `kind` and effective `out-of-bounds` `index`) |
| `expected_statuses` | Ground-truth program counts by verdict (`SAFE`, `UNSAFE`, `INCOMPLETE`) |
| `families` | Program counts across `contents`, `initialization`, `offsets`, and `lifetime` |
| `failures` | Count of `(case, mode)` runs with a verdict mismatch, invalid witness, or exception (`0` on a passing run) |
| `solver_calls` | Cumulative nontrivial Z3 `solver.check()` calls across all runs (excluding formulas decided by `z3.simplify`) |
| `cache_hits` | Cumulative Z3 checks skipped via exact AST cache hits in `incremental-cache` mode |
| `elapsed_seconds` | End-to-end wall-clock duration of generation, oracle enumeration, and verification (use [`benchmarks/`](../benchmarks/README.md) for isolated timing comparisons) |
| `python`, `z3` | Interpreter and Z3 library versions (`results.json` also records `source_sha256` digests of `tests/stress/*.py`, `src/verc/**/*.py`, and `uv.lock`) |

Inside `results.json["runs"]`, each `(case, mode)` entry records `expected`, `passed`, the serialized `Result` (`status`, `violation`, `incomplete_reasons`, `solver_calls`, `solver_seconds`, `solver_mode`, `cache_hits`), and for `UNSAFE` verdicts `witness_valid` and `oracle_witness`.
