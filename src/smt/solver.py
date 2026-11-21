"""Check formulas with a fresh Z3 solver and collect query metrics."""

from dataclasses import dataclass
from time import perf_counter

import z3


@dataclass(frozen=True)
class QueryResult:
    """Keep the outcome plus the extra details available for sat or unknown."""

    status: z3.CheckSatResult
    model: z3.ModelRef | None = None
    reason_unknown: str | None = None


class QuerySolver:
    def __init__(self, timeout_ms: int):
        self.timeout_ms = timeout_ms
        self.calls = 0
        self.seconds = 0.0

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

        # The baseline creates a fresh solver for every query that reaches this point.
        solver = z3.Solver()
        solver.set(timeout=self.timeout_ms)
        # Time assertion loading, the check, and model retrieval when requested.
        start = perf_counter()
        solver.add(*constraints, condition)
        outcome = solver.check()
        # Branch checks need only feasibility. A confirmed violation needs concrete values.
        model = solver.model() if witness and outcome == z3.sat else None
        self.seconds += perf_counter() - start
        self.calls += 1
        # Preserve the reason so execution can attach it to a source location.
        reason = solver.reason_unknown() if outcome == z3.unknown else None
        return QueryResult(outcome, model, reason)
