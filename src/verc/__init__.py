"""Public API for the sequential C verifier."""

from .diagnostics import Result, Step, Violation
from .execution.engine import Executor
from .frontend import Unsupported, parse_program
from .smt.solver import SOLVER_MODES

__all__ = ["Result", "Step", "Unsupported", "Violation", "verify"]


def verify(
    source: str, *, filename: str = "<input>", entry: str = "main",
    loop_bound: int = 8, recursion_bound: int = 8, timeout_ms: int = 1000,
    solver_mode: str = "baseline",
) -> Result:
    """Check C source for memory safety. Entry parameters are symbolic integers or chars.

    The filename labels source locations in reports. The loop bound applies
    to each loop invocation, and the recursion bound counts re-entries after
    the first call. The timeout applies to each Z3 query.
    Solver modes are baseline, incremental, and incremental-cache.
    """
    # Zero is a valid exploration bound. The timeout must be positive and fit in 32 bits.
    if loop_bound < 0 or recursion_bound < 0 or not 1 <= timeout_ms <= 2**32 - 1:
        raise ValueError("bounds must be nonnegative and timeout must be a positive 32-bit unsigned integer")
    if solver_mode not in SOLVER_MODES:
        raise ValueError(f"unknown solver mode {solver_mode!r}; choose from {', '.join(SOLVER_MODES)}")
    # Finish subset validation before starting a search.
    program = parse_program(source, filename, entry)
    return Executor(program, loop_bound, recursion_bound, timeout_ms, solver_mode).run()
