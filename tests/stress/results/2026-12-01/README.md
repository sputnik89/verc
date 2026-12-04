# 2026-12-01 pointer stress reference run

Preserved evidence from the 600-program differential pointer-stress check (`--seed 20261202`, `--cases 600`) across `baseline`, `incremental`, and `incremental-cache` solver modes (`1,800` verification runs, `17,586` concrete oracle valuations, `1,089` validated witnesses, `0` failures).

- `summary.json`: top-level run metadata, counts, source SHA-256 hashes, and failure list (`[]`).
- `results.json.gz`: compressed full per-run verdicts, traces, and oracle witness checks (`gzip -dc results.json.gz` to inspect).

See [`../../../README.md`](../../../README.md#differential-pointer-stress-suite) for reproduction instructions and oracle details.
