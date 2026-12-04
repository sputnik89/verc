# Six-minute presentation script

Target duration: 6:00. Timings include slide transitions.

## 1. Verc (20s)

Verc is a symbolic memory-safety verifier for a restricted subset of sequential C. The project connects three pieces: an explicit memory model, path-sensitive execution across loops and function calls, and reusable Z3 queries. I will show how an access becomes a safety query, then report what the implementation and benchmark results support.

Sources: `README.md`, `docs/architecture.md`

## 2. Why memory safety needs path reasoning (40s)

C exposes allocation, pointer aliases, and explicit deallocation. An access that looks ordinary can become invalid because of an earlier branch or a release through another pointer. Here, p and q name the same allocation. When flag is nonzero, freeing p also invalidates q, so the later write is a use-after-free. When flag is zero, the allocation remains live. A concrete test exercises a selected execution. Verc uses symbolic inputs to ask whether any feasible execution reaches the invalid access. The goal is a concrete counterexample with the input values and source trace that explain it.

Sources: `src/verc/program/values.py`, `src/verc/program/heap.py`, `src/verc/execution/checks.py`, `src/verc/diagnostics.py`

## 3. Implementation contributions (55s)

The implementation starts with pycparser and a validator that accepts a defined C subset and rejects unsupported syntax, even in unreachable code. The executor then maintains a state for each feasible path: call frames, a heap, path constraints, and an execution trace. It supports branches, bounded loops, direct calls and recursion, automatic arrays, and malloc and free. Each access combines its pointer and allocation state with the current path constraints. Z3 checks whether a violation is reachable. A satisfying model supplies an input and trace. Complete exploration gives SAFE, while a bound or unresolved behavior gives INCOMPLETE. These are the project’s implementation contributions; symbolic execution and SMT arrays are established techniques.

Sources: `src/verc/frontend/validation.py`, `src/verc/execution/state.py`, `src/verc/execution/engine.py`, `src/verc/execution/checks.py`, `docs/language.md`

## 4. Memory updates become solver expressions (60s)

This example shows how memory actually enters checking. Assume i and j are both in bounds for a. Array a initially contains zeros. The write through p creates Store of the previous memory, index i, and value five. The read through the same allocation creates Select of that updated memory at j. Z3 can simplify this to five when i equals j, and zero otherwise. The next write uses that loaded value as an index into a four-element array. Verc asks whether the path constraints allow that index to fall outside zero through three. They do when i equals j, so it reports out-of-bounds. Writes live in the symbolic heap. Reads carry those expressions into safety queries, and into path constraints when a branch depends on the loaded value.

Sources: `src/verc/program/heap.py:29-41`, `src/verc/execution/expressions.py:70-89`, `src/verc/execution/engine.py:240-258`, `src/verc/execution/checks.py:94`, `Example verified in all relevant bounds with baseline during the project walkthrough.`

## 5. Control flow and function boundaries (45s)

The state representation also handles interprocedural effects. Calling release creates a new frame and copies the pointer value, so the callee and caller still refer to allocation A. The branch adds the appropriate restriction on flag. On the taken path, free marks A as dead. Returning removes the callee’s frame but keeps that heap update. The caller’s later write therefore finds use-after-free on the nonzero-flag path. Loops apply the same process at each guard and body execution. Break, continue, and return unwind scopes, which expires local arrays. Reaching a feasible loop or recursion cutoff records incompleteness instead of claiming safety.

Sources: `src/verc/execution/engine.py:181-219`, `src/verc/execution/engine.py:260-336`, `src/verc/execution/state.py:119`, `tests/unit/test_memory.py`

## 6. Two optimizations reuse solver work (50s)

Safety checks along one execution often share most of their assumptions. The baseline creates a fresh solver and reloads the path for every nontrivial query. Incremental mode keeps one solver. It retains the common prefix of path constraints, pops an obsolete suffix, and pushes the new suffix. The safety condition is temporary and is popped after its query. A second mode adds an exact-query cache keyed by the ordered constraints and condition. Memory-derived expressions are part of that key, so a changed memory expression changes the query. Unknown results are not cached. If a later check needs a counterexample model that a cached SAT result lacks, the solver runs again. The optimization preserves the same checking semantics.

Sources: `src/verc/smt/solver.py:42-113`, `tests/unit/test_solver.py`

## 7. Incremental solving cuts aggregate time 3.64× (60s)

The preserved performance benchmark contains thirty small synthetic C programs. It uses five measured repetitions and one warmup for each case and each of three solver modes, in fresh processes. The chart sums the per-case median verification times. Baseline takes about 371 milliseconds, while incremental solving takes about 102, a 3.64-fold aggregate speedup. The per-case geometric mean speedup is 1.86-fold, which weights cases differently. Caching reduces calls from 251 to 161, but leaves aggregate runtime essentially unchanged. All 450 measured runs matched expectations. Separately, the current regression suite passes 123 tests. A generated pointer suite matched an independent concrete-memory oracle on 600 programs across three modes, with zero mismatches. These results establish evidence on small supported programs, not large production software.

Sources: `benchmarks/results/2026-11-30/results.json: aggregates, failures, replays`, `docs/evaluation.md`, `benchmarks/README.md`, `tests/stress/results/2026-12-01/summary.json`, `tests/README.md`, `Regression suite: 123 passing tests, verified 2026-12-02. Performance run predates package-layout migration.`

## 8. Scope, limitations, and next steps (30s)

Verc currently targets sequential C with integers, characters, arrays, pointers, branches, loops, and direct calls. Structures, pointers to pointers, general pointer arithmetic, and concurrency remain outside the subset. Unresolved bounds or behavior produce INCOMPLETE. The benchmark is small and synthetic, so the next step is larger workloads and comparisons with established tools, alongside further language coverage. The project demonstrates how explicit memory state and feasible paths can produce explainable safety findings, and how incremental solving reduces repeated solver work on this suite.

Sources: `docs/language.md`, `docs/evaluation.md`, `src/verc/frontend/validation.py`
