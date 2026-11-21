"""Establish branch feasibility and safety under the current path constraints."""

from collections.abc import Iterator
from dataclasses import replace

from pycparser import c_ast
import z3

from ..diagnostics import Details, FoundViolation, make_violation
from ..program.semantics import int_range
from ..program.values import Pointer, Scalar
from ..smt.solver import QueryResult, QuerySolver
from .state import State


class PathChecks:
    """Make solver decisions and keep the reasons exploration was incomplete."""

    def __init__(self, solver: QuerySolver, inputs: dict[str, Scalar]):
        self.solver = solver
        self.inputs = inputs
        # A loop can hit the same limit on several paths. Record each reason once per location.
        self.incomplete: dict[str, None] = {}

    def note(self, node: c_ast.Node, reason: str) -> None:
        self.incomplete[f"{node.coord}: {reason}"] = None

    def query(
        self, state: State, condition: z3.BoolRef, node: c_ast.Node, *, witness: bool = False,
    ) -> QueryResult:
        result = self.solver.check(state.constraints, condition, witness=witness)
        if result.status == z3.unknown:
            # A stopped path still leaves an unresolved query that rules out SAFE.
            self.note(node, f"solver returned unknown ({result.reason_unknown})")
        return result

    def feasible(self, state: State, condition: z3.BoolRef, node: c_ast.Node) -> State | None:
        """Carry the condition forward only when Z3 confirms the path is feasible."""
        condition = z3.simplify(condition)
        if self.query(state, condition, node).status == z3.sat:
            # True adds no restriction. Otherwise remember the guard for later queries.
            if z3.is_true(condition):
                return state
            return replace(state, constraints=(*state.constraints, condition))
        return None

    def split(
        self, state: State, condition: z3.BoolRef, node: c_ast.Node,
    ) -> Iterator[tuple[State, bool]]:
        # Try both decisions against the same parent path.
        for decision, restriction in ((True, condition), (False, z3.Not(condition))):
            branch = self.feasible(state, restriction, node)
            if branch is not None:
                yield branch, decision

    def require(
        self, state: State, condition: z3.BoolRef, node: c_ast.Node, reason: str,
        *, violation: bool = False, details: Details = (),
    ) -> State | None:
        """Look for an input on this path that breaks the condition.

        If that query is unsatisfiable, the condition already holds on the
        whole path. A confirmed heap violation stops the search. An unknown
        result or a case outside the model is recorded as incomplete, and
        the search can continue with any inputs that satisfy the condition.
        """
        result = self.query(state, z3.Not(condition), node, witness=violation)
        if result.status == z3.unsat:
            return state
        if result.status == z3.sat:
            if violation:
                # Use the model from the failing query to fill in the trace.
                assert result.model is not None
                raise FoundViolation(make_violation(
                    self.inputs, state.trace, str(node.coord), reason, result.model, details,
                ))
            self.note(node, reason)
        # Keep exploring the part of the path where the operation is defined.
        return self.feasible(state, condition, node)

    def checked_int(
        self, state: State, value: Scalar, node: c_ast.Node,
    ) -> Iterator[tuple[State, Scalar]]:
        # Compute in Z3's integer sort, then check whether the result fits in a C int.
        value = z3.simplify(value)
        safe = self.require(state, int_range(value), node, "signed int overflow")
        if safe is not None:
            yield safe, value

    def heap_access(
        self, state: State, address: Pointer, node: c_ast.Node, *, formation: bool,
        subscript: tuple[Scalar, Scalar] | None = None,
    ) -> State | None:
        number, offset = address.allocation, address.offset
        if number is None:
            # Use the current path to find inputs that reach this null access.
            self.require(state, z3.BoolVal(False), node, "null-dereference", violation=True)
            return None

        obj = state.heap[number]
        # Keep the offset symbolic so the witness can show the index within the row or allocation.
        start, length = address.region if address.region is not None else (0, obj.length)
        index, length = subscript if subscript is not None else (offset - start, length)
        details = (("allocation", z3.IntVal(number)), ("index", index), ("length", length))
        # Diagnose a dead allocation before looking at its bounds.
        kind = "use-after-free" if obj.dynamic else "use-after-scope"
        live = self.require(
            state, z3.BoolVal(obj.live), node, kind, violation=True, details=details,
        )
        if live is None:
            return None
        return self.require(
            live, obj.contains(offset, region=address.region, allow_one_past=formation),
            node, "out-of-bounds",
            violation=True, details=details,
        )
