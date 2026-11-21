# Sequential C memory-safety verifier

The verifier uses pycparser and Z3 to explore a restricted subset of sequential C. It checks for use-after-free, use-after-scope, double free, null dereference, invalid free, and out-of-bounds access. It stops at the first confirmed violation and reports concrete entry arguments, allocation outcomes, and a source-level trace.

## Run it

Use Python 3.10 or later. From the project directory, run these commands with that Python version.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m src examples/safe.c
python -m src --entry verify examples/use_after_free.c
python -m unittest discover -s tests -v
```

The second example reports `use-after-free` with `read_after_release = 1` and exits with code 1. `--json` includes the trace, incomplete reasons, solver call count, and time spent adding constraints and checking them. The default entry is `main`. Use `--entry` to select a function with symbolic `int` or character parameters.

| Verdict | Exit code | Meaning |
|---|---:|---|
| `SAFE` | 0 | All modeled paths finished without a checked violation. |
| `UNSAFE` | 1 | A feasible path reaches an operation that violates a checked property. |
| `INCOMPLETE` | 2 | A feasible path reached a bound or encountered behavior outside the memory model, or Z3 returned unknown. |
| `UNSUPPORTED` | 3 | The source could not be parsed or contains a construct outside the subset. |

## Supported subset

- Signed 32-bit `int`, 8-bit `char`, `signed char`, `unsigned char`, and pointers to those types, plus `void` returns. Plain `char` is signed, ordinary character literals use ASCII, and narrowing uses two's-complement conversion. Character values promote to `int` for arithmetic. `sizeof` uses a 64-bit unsigned size type, with four-byte `int` and eight-byte pointers.
- Local declarations, lexical blocks, assignments, `if` / `else`, bounded `while`, `for`, and `do ... while`, plus `break`, `continue`, and `return`. Standalone increment, decrement, and arithmetic compound assignments apply to integer and character locals. Calls can stand alone or supply an entire initializer, local assignment value, or return value. Functions can call previously declared functions and themselves.
- Local arrays of `int` or character elements can have multiple dimensions and runtime bounds. Fixed-size arrays support brace initialization and inferred outer lengths. Character arrays also accept a single ordinary string literal as an initializer. One-dimensional array parameters with `[]` or a positive literal bound are treated as pointer parameters. A row can decay to a pointer with that row's bounds. Aliases to a local array expire when its block or function ends.
- `malloc` accepts a runtime byte count and produces storage for the destination's `int` or character elements. The verifier explores success and failure. Partial bytes at the end of an allocation do not provide space for another element. A zero-byte allocation can be freed but has no accessible elements.
- `*p`, `p[i]`, and `&p[i]` support symbolic indices. Pointers can be copied and compared for equality. Reads and writes require a live, in-bounds element, while address formation allows one past the end. `free` requires the base of a live dynamic allocation. `NULL` and literal zero work in pointer contexts, and `free(NULL)` is a no-op.
- Comments and optional `#include <stdlib.h>` or `#include <stddef.h>` directives. The frontend models the allocator built-ins and `NULL` directly.

The frontend rejects general preprocessing, globals, arrays of pointers, pointer-to-array declarations, variable-length array initializers, designated initializers, general pointer arithmetic, addresses of scalar locals, structures, function pointers, `calloc`, `realloc`, and concurrency. Uninitialized storage, nonpositive runtime array bounds, signed overflow, undefined division, and comparisons that depend on allocation placement can yield `INCOMPLETE`.

`--loop-bound` limits the number of body executions per loop invocation. Reaching that number still allows the loop to exit if the guard is false. `--recursion-bound` limits recursive re-entries per active call chain, so zero allows a function's initial call. Both bounds default to eight. `--timeout-ms` sets the Z3 timeout per query and defaults to 1000 ms.

The baseline uses a fresh solver for each nontrivial query. It explores feasible paths depth-first, checking each operation against the path constraints and current heap state. A query that returns unknown leaves the result incomplete unless another path supplies a definite counterexample.

## Code layout

- `src/program/` defines the program model, symbolic values, heap, and C semantics. Its functions build formulas and return updated values or heap objects.
- `src/frontend/` parses the source and validates the AST to construct the program model.
- `src/execution/` explores paths, evaluates expressions, and applies safety checks. Start with `engine.py` for the worklist and statement dispatch.
- `src/smt/` runs Z3 queries, collects models, and measures solver calls and time.
- `src/diagnostics.py` defines verdicts and turns symbolic trace events into concrete counterexamples.
