# Verc

Verc is a path-sensitive symbolic memory-safety verifier for a sequential subset of C99, built on [`pycparser`](https://github.com/eliben/pycparser) and [Z3](https://github.com/z3prover/z3). Given a C source file and an entry function, Verc treats scalar entry parameters as symbolic inputs, explores feasible bounded paths across branches, loops, and function calls, and checks every pointer access and `free()` call against a symbolic memory model. Whenever a violation is reachable, Verc extracts concrete input values from Z3 and prints a step-by-step source trace leading to the fault.

## What Verc checks

Verc detects six spatial and temporal memory-safety bugs:

- **`null-dereference`**: dereferencing, indexing, or forming `&p[i]` from a `NULL` pointer (including unchecked `malloc` failure paths).
- **`use-after-free`**: reading, writing, or indexing a heap allocation after `free()`, including across pointer aliases and function boundaries.
- **`use-after-scope`**: accessing a pointer to a local array after its lexical block or function has exited.
- **`invalid-free`**: passing a stack array or a non-zero interior offset (`&p[1]`) to `free()`.
- **`double-free`**: freeing a heap allocation that has already been released.
- **`out-of-bounds`**: reading or writing outside an allocation's valid element range (including multidimensional row-decay bounds and trailing partial bytes from `malloc`), or forming an address past one-past-the-end.

Rather than silently ignoring unmodeled C features or exploration cutoffs, every run exits with one of four explicit verdicts:

| Verdict | Exit code | Meaning |
|---|---:|---|
| `SAFE` | `0` | Every feasible path within the modeled subset finished with no memory violations, bound cutoffs, or guarded undefined behavior. |
| `UNSAFE` | `1` | At least one feasible path triggers a memory violation; Verc reports concrete inputs and a source trace. |
| `INCOMPLETE` | `2` | No violation was found, but a feasible path hit a loop/recursion bound, solver timeout, or guarded undefined behavior (such as signed overflow, division by zero, or an uninitialized read). |
| `UNSUPPORTED` | `3` | The file could not be parsed, contains C constructs outside the supported subset, or had an invalid CLI/file input. |

## Installation

Requires **Python 3.10+**.

With `uv` (recommended, from the repository root):

```sh
uv sync --locked
```

With standard `venv` and `pip`:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

## Quick start

Verify a safe program ([`examples/safe.c`](examples/safe.c), where `main` checks `malloc` for `NULL`, initializes four elements, reads `p[3]`, and frees `p`):

```sh
$ uv run --locked verc examples/safe.c
SAFE
```

Verify an interprocedural function with a symbolic parameter ([`examples/use_after_free.c`](examples/use_after_free.c)):

```sh
$ uv run --locked verc --entry verify examples/use_after_free.c
UNSAFE
  use-after-free at examples/use_after_free.c:16:16
  Inputs: read_after_release = 1
    examples/use_after_free.c:7:5    enter verify
    examples/use_after_free.c:8:21   malloc returned allocation #1 (1 int elements)
    examples/use_after_free.c:9:5    if false
    examples/use_after_free.c:12:5   write allocation #1 (index=0, value=42)
    examples/use_after_free.c:14:5   call release
    examples/use_after_free.c:4:5    free allocation #1
    examples/use_after_free.c:3:6    return from release
    examples/use_after_free.c:15:5   if true
    examples/use_after_free.c:16:16  use-after-free (allocation=1, index=0, length=1)
```

Emit machine-readable JSON or switch to the incremental Z3 backend for multi-branch and loop-heavy programs:

```sh
uv run --locked verc --solver-mode incremental --json --entry verify examples/use_after_free.c
```

In an activated virtual environment, `verc ...` and `python -m verc ...` invoke the same CLI.

## CLI reference

```text
verc [--entry FUNC] [--loop-bound N] [--recursion-bound N]
     [--timeout-ms MS] [--solver-mode MODE] [--json] FILE
```

| Option | Default | Description |
|---|---|---|
| `FILE` | *(required)* | Path to the C source file to verify |
| `--entry FUNC` | `main` | Entry function to execute symbolically (parameters must be `int` or `char` types) |
| `--solver-mode MODE` | `baseline` | Z3 query strategy: `baseline`, `incremental`, or `incremental-cache` |
| `--loop-bound N` | `8` | Maximum loop body executions per loop invocation (`>= 0`) |
| `--recursion-bound N` | `8` | Maximum recursive re-entries per active call chain (`>= 0`) |
| `--timeout-ms MS` | `1000` | Per-query Z3 timeout in milliseconds (`1` to `2^32 - 1`) |
| `--json` | off | Print the full `Result` object (verdict, witness inputs, trace, incomplete reasons, and solver stats) as JSON |

### Choosing a solver mode

- **`baseline`**: creates a fresh Z3 solver on each nontrivial query. Good default for tiny scripts or fast-fail checks.
- **`incremental`**: keeps one persistent Z3 solver per run and synchronizes shared path-constraint prefixes with `push`/`pop`, cutting aggregate verification time by ~`3.6×` (`~10×` faster Z3 time) on branching and recursive code.
- **`incremental-cache`**: adds an exact Z3 AST query cache in front of `incremental`, avoiding repeated bounds checks inside loops whose path constraints stay fixed.

## Python API

```python
from verc import Unsupported, verify

source = """
#include <stdlib.h>
int check(int i) {
    if (i < 0 || i > 4) return 0;
    int a[4] = {0};
    return a[i];
}
"""

try:
    result = verify(
        source,
        filename="snippet.c",
        entry="check",
        loop_bound=8,
        recursion_bound=8,
        timeout_ms=1000,
        solver_mode="incremental",
    )
except Unsupported as err:
    print("Unsupported C construct:", err)
else:
    print(result.status, "calls:", result.solver_calls)
    if result.violation:
        print(result.violation.kind, "with inputs:", result.violation.inputs)
```

`verify()` returns a frozen `Result` dataclass with `status`, `violation` (`Violation(kind, location, inputs, trace)` or `None`), `incomplete_reasons`, `solver_calls`, `solver_seconds`, `solver_mode`, and `cache_hits`.

## Supported C subset

See [`docs/language.md`](docs/language.md) for the complete specification. In brief:

- **Types:** 32-bit signed `int`, 8-bit `char` / `signed char` / `unsigned char`, single-level pointers to those types, `sizeof` (`size_t`), and `void` returns.
- **Control flow & calls:** lexical blocks, `if`/`else`, `while`/`for`/`do-while`, `break`, `continue`, short-circuit `&&`/`||`, direct calls, prototypes, and bounded direct recursion.
- **Arrays & heap:** single- and multi-dimensional local arrays, symbolic variable-length arrays (VLAs), brace and string-literal initializers, row decay with sub-object bounds tracking, and symbolic-size `malloc`/`free` (modeling both allocation success and `NULL` failure).
- **Pointers:** `*p`, `p[i]`, `&p[i]` (including one-past pointers), pointer copying, and `==`/`!=` comparisons.
- **Out of scope (`UNSUPPORTED`):** `struct`/`union`, multi-level pointers (`int **`), `&x` on scalar locals, general pointer arithmetic (`p + k`, `p < q`), `calloc`/`realloc`, bitwise operators, globals, function pointers, mutual recursion, and general preprocessor macros (optional `#include <stdlib.h>` and `#include <stddef.h>` are supported).

## Testing, benchmarks, and documentation

```sh
# Run all 123 unit tests across baseline, incremental, and incremental-cache
uv run --locked python -m unittest discover -s tests -v

# Run the 600-program differential pointer stress suite against the Python memory oracle
uv run --locked python -m tests.stress --cases 600

# Run the 30-case isolated-process solver benchmark suite
uv run --locked python -m benchmarks
```

| Resource | Contents |
|---|---|
| [`docs/language.md`](docs/language.md) | Supported C99 grammar, type conversions, bounds, and verdict semantics |
| [`docs/architecture.md`](docs/architecture.md) | Frontend, symbolic execution engine, heap model, solver modes, and public API |
| [`tests/README.md`](tests/README.md) | Unit test layers, differential pointer-stress oracle, CLI flags, and metrics |
| [`benchmarks/README.md`](benchmarks/README.md) | Benchmark protocol, CLI flags, and CSV/JSON output schemas |
