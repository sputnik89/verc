# Verc six-minute presentation

Eight slides cover motivation, implementation, symbolic memory, control flow and calls, solver reuse, measured results, and limitations. Speaker notes total six minutes.

## Deliverables and evidence

- `verc-6min.pptx`: finalized eight-slide PowerPoint deck with embedded speaker notes.
- `speaker-notes.md`: rehearsal script with per-slide timings and source references.
- Performance evidence: [`benchmarks/results/2026-11-30/`](../../benchmarks/results/2026-11-30/) and [`docs/evaluation.md`](../../docs/evaluation.md). The chart reports the sum of per-case median runtimes (`370.5 ms` baseline vs. `101.7 ms` incremental, a `3.64×` aggregate speedup and `1.86×` geometric mean).
- Pointer correctness evidence: [`tests/stress/results/2026-12-01/`](../../tests/stress/results/2026-12-01/) (`600` generated programs across three solver modes, `0` mismatches).
