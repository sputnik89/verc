# Solver reuse evaluation

These results come from the preserved [2026-11-30 reference run](../benchmarks/results/2026-11-30/). See the [benchmark guide](../benchmarks/README.md) for case selection, measurement definitions, and reproduction commands.

The run predates the package-layout migration. Its JSON, CSV files, and recorded source hashes are unchanged. The accompanying `source.tar.gz` contains the original files named by those hashes, including the former `src/` package, `benchmark/` runner, and `requirements.txt`. Results from the current layout go to separate run directories.

## Recorded results (2026-11-30)

All 450 measured runs and 90 warmups matched the expected outcomes. All 36 counterexample-input replays passed. The regression suite also passed all 108 tests, and CLI JSON output and exit codes were checked for `SAFE`, `UNSAFE`, and `INCOMPLETE` in each mode.

The following totals sum the median for each of the 30 cases; they are not the elapsed time of launching all benchmark processes or the sum of all five repetitions.

| Mode | Total verification time | Solver time | Solver calls | Cache hits | Geometric mean speedup |
|---|---:|---:|---:|---:|---:|
| Baseline | 370.532 ms | 273.650 ms | 251 | 0 | 1.00x |
| Incremental | 101.664 ms | 27.495 ms | 251 | 0 | 1.86x |
| Incremental + cache | 101.746 ms | 25.081 ms | 161 | 90 | 1.85x |

Incremental solving reduced the sum of per-case median runtimes by about 3.64x. Adding caching avoided 90 checks (35.9%) but left aggregate runtime essentially unchanged relative to incremental alone. On the repeated-access case, caching reduced calls from 69 to five and median runtime from 19.635 ms to 18.793 ms. On the branch-tree case, calls fell from 80 to 64 while runtime rose from 15.306 ms to 15.822 ms. The direct null-dereference case needed one query in every mode and ran faster with the baseline (1.206 ms versus 1.380 ms incremental). These measurements show why avoiding solver calls does not guarantee lower total runtime; small differences need larger workloads and repeated experiment sessions before drawing strong conclusions.

## Limits

These are synthetic correctness and reuse workloads in the supported C subset. Most individual runs take milliseconds or less, so small timing differences can reflect noise. The suite does not establish performance on large real-world programs, does not measure peak memory, and does not include an external verifier comparison. The exact-query cache is unbounded within a run and can consume memory even when queries do not repeat. It does not identify logically equivalent formulas with different ASTs or reordered path constraints. Timeouts can yield different `INCOMPLETE` results across solver modes on harder inputs.
