# Reference run: 2026-11-30

This directory preserves the original five-repetition comparison of 30 programs across three solver modes. The JSON and CSV files are unchanged from the run made before the package-layout migration.

- `results.json` contains measurements, witnesses, environment information, and original source SHA-256 hashes.
- `runs.csv` and `summary.csv` contain raw measurements and per-case summaries.
- `source.tar.gz` contains every original file listed in `results.json` under `metadata.source_sha256`, at its original path. Each file was checked against its recorded hash before archiving.

The recorded paths intentionally use the old `src/` and `benchmark/` layout. Extract the archive into a separate directory to inspect or reproduce that implementation. With Python 3.12.14, install `pycparser==3.0` and `z3-solver==5.4.1.0`, then run `python -m benchmark.run` from that extracted directory. Do not extract it over the current checkout.

See [the evaluation report](../../../docs/evaluation.md) for interpretation and limitations. New runs should use their own output directories.
