"""Independent or incremental Z3 queries, with optional exact-query caching."""

from dataclasses import dataclass
from time import perf_counter

import z3


SOLVER_MODES = ("baseline", "incremental", "incremental-cache")


@dataclass(frozen=True)
class QueryResult:
    """Keep the outcome plus the extra details available for sat or unknown."""

    status: z3.CheckSatResult
    model: z3.ModelRef | None = None
    reason_unknown: str | None = None


class QuerySolver:
    def __init__(self, timeout_ms: int, mode: str = "baseline"):
        if mode not in SOLVER_MODES:
            raise ValueError(f"unknown solver mode {mode!r}; choose from {', '.join(SOLVER_MODES)}")
        self.timeout_ms = timeout_ms
        self.mode = mode
        self.calls = 0
        self.seconds = 0.0
        self.cache_hits = 0
        self._solver: z3.Solver | None = None
        self._constraints: tuple[z3.BoolRef, ...] = ()
        # AST keys retain their terms and compare structurally, including symbol sorts.
        # All memory-dependent terms are already embedded in the complete query.
        # This is per verification run, never keyed by source location or heap ID.
        self._cache: dict[tuple[tuple[z3.BoolRef, ...], z3.BoolRef], QueryResult] = {}

    def _new_solver(self) -> z3.Solver:
        solver = z3.Solver()
        solver.set(timeout=self.timeout_ms)
        return solver

    def _sync(self, constraints: tuple[z3.BoolRef, ...]) -> None:
        """Keep the common prefix and replace only the changed path suffix.

        Queries can visit siblings, ancestors, or unrelated paths in any order.
        One push per path constraint lets us restore exactly the requested path.
        """
        assert self._solver is not None
        common = 0
        for old, new in zip(self._constraints, constraints):
            if not old.eq(new):
                break
            common += 1
        if len(self._constraints) > common:
            self._solver.pop(len(self._constraints) - common)
        for constraint in constraints[common:]:
            self._solver.push()
            self._solver.add(constraint)
        self._constraints = constraints

    def check(
        self, constraints: tuple[z3.BoolRef, ...], condition: z3.BoolRef, *, witness: bool = False,
    ) -> QueryResult:
        """Check whether the condition can hold on an already feasible path."""
        # Simplification can settle a condition before we allocate a solver.
        condition = z3.simplify(condition)
        if z3.is_false(condition):
            return QueryResult(z3.unsat)
        # A true condition leaves the path feasible. A witness still needs a model.
        if z3.is_true(condition) and not witness:
            return QueryResult(z3.sat)

        key = (constraints, condition)
        if self.mode == "incremental-cache":
            cached = self._cache.get(key)
            # SAT feasibility alone is insufficient when the caller needs a witness.
            if cached is not None and (not witness or cached.status == z3.unsat or cached.model is not None):
                self.cache_hits += 1
                return cached

        incremental = self.mode != "baseline"
        if incremental:
            if self._solver is None:
                self._solver = self._new_solver()
            solver = self._solver
        else:
            solver = self._new_solver()
        # Preserve the baseline timing convention: assertion loading, checking,
        # model retrieval, and (for incremental modes) stack maintenance.
        # Construction, simplification, and cache lookup are in total runtime only.
        start = perf_counter()
        if incremental:
            self._sync(constraints)
            solver.push()
        try:
            if incremental:
                solver.add(condition)
            else:
                solver.add(*constraints, condition)
            self.calls += 1
            outcome = solver.check()
            model = solver.model() if witness and outcome == z3.sat else None
            reason = solver.reason_unknown() if outcome == z3.unknown else None
            result = QueryResult(outcome, model, reason)
        finally:
            # A query condition must never leak into a later branch or safety check.
            if incremental:
                solver.pop()
            self.seconds += perf_counter() - start
        # Unknown (including timeout) is not a reusable logical result.
        if self.mode == "incremental-cache" and outcome != z3.unknown:
            self._cache[key] = result
        return result
