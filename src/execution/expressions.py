"""Evaluate expression ASTs and fork paths for short-circuit operators."""

from collections.abc import Iterator
from math import prod

from pycparser import c_ast
import z3

from ..program.model import ArrayType, CType, Program, byte_width
from ..program.semantics import (
    ARITHMETIC_OPERATORS, division_defined, integer_binary, integer_division, pointer_equality,
)
from ..program.values import Pointer, Scalar, c_boolean, convert, integer_literal, pointer, truth, unsigned_size
from .checks import PathChecks
from .state import State


class ExpressionEvaluator:
    def __init__(self, checks: PathChecks, program: Program):
        self.checks = checks
        self.program = program

    def heap_address(
        self, state: State, node: c_ast.Node, *, formation: bool = False,
    ) -> Iterator[tuple[State, Pointer]]:
        """Resolve *p and p[i] by adding an index to the pointer's existing offset."""
        base_node = node.name if isinstance(node, c_ast.ArrayRef) else node.expr
        for evaluated, value in self.evaluate(state, base_node):
            base = pointer(value)
            # A plain dereference adds zero. Indexing can add a symbolic offset.
            if isinstance(node, c_ast.ArrayRef):
                indices = self.evaluate(evaluated, node.subscript)
            else:
                indices = ((evaluated, z3.IntVal(0)),)
            for indexed, index in indices:
                subscript = None
                if base.dimensions:
                    # A row starts at a flat offset and has its own bounds within the allocation.
                    remaining = base.dimensions[1:]
                    address = Pointer(
                        base.allocation, z3.simplify(base.offset + index * prod(remaining)),
                        remaining, (base.offset, z3.simplify(prod(base.dimensions))),
                    )
                    subscript = (index, base.dimensions[0])
                else:
                    address = Pointer(
                        base.allocation, z3.simplify(base.offset + index), region=base.region,
                    )
                checked = self.checks.heap_access(
                    indexed, address, node, formation=formation, subscript=subscript,
                )
                if checked is not None:
                    yield checked, address

    def evaluate(self, state: State, node: c_ast.Node) -> Iterator[tuple[State, Scalar | Pointer]]:
        """Yield a state and value for each outcome that survives evaluation."""
        if isinstance(node, c_ast.Constant):
            # Constants join symbolic inputs in the same Z3 integer sort.
            yield state, z3.IntVal(integer_literal(node.type, node.value))
        elif isinstance(node, c_ast.ID):
            if node.name == "NULL":
                yield state, z3.IntVal(0)
            else:
                value = state.frame.read(node.name)
                if value is None:
                    # The local has a binding and still needs a value before it can be read.
                    self.checks.note(node, f"read of uninitialized variable {node.name}")
                else:
                    yield state, value
        elif isinstance(node, c_ast.ArrayRef) or (
            isinstance(node, c_ast.UnaryOp) and node.op == "*"
        ):
            for safe, address in self.heap_address(state, node):
                if address.dimensions:
                    yield safe, address
                    continue
                number, offset = address.allocation, address.offset
                obj = safe.heap[number]
                # Even a live, in-bounds element needs a prior store before it can be read.
                storage = "heap" if obj.dynamic else "array"
                initialized = self.checks.require(
                    safe, obj.is_initialized(offset), node, f"read of uninitialized {storage} element",
                )
                if initialized is not None:
                    value = obj.read(offset)
                    recorded = initialized.record(
                        node, f"read allocation #{number}", (("index", offset), ("value", value)),
                    )
                    yield recorded, value
        elif isinstance(node, c_ast.UnaryOp):
            if node.op == "sizeof":
                kind = self.program.sizeof_types[node]
                if isinstance(kind, CType):
                    yield state, z3.IntVal(byte_width(kind))
                elif None not in kind.shape:
                    # A fixed-size operand is unevaluated, even if it names an indexed row.
                    yield state, z3.IntVal(prod(kind.shape) * byte_width(kind.element))
                else:
                    # A VLA keeps the dimensions computed at its declaration.
                    for evaluated, address in self.evaluate(state, node.expr):
                        yield evaluated, z3.simplify(prod(address.dimensions) * byte_width(kind.element))
            elif node.op == "&":
                # Form the address without reading or checking the contents of that element.
                yield from self.heap_address(state, node.expr, formation=True)
            else:
                for evaluated, value in self.evaluate(state, node.expr):
                    # Negation can overflow. Logical negation produces the C integer 0 or 1.
                    if node.op == "-":
                        if self.program.types[node] is CType.SIZE:
                            yield evaluated, unsigned_size(-value)
                        else:
                            yield from self.checks.checked_int(evaluated, -value, node)
                    elif node.op == "!":
                        yield evaluated, c_boolean(z3.Not(truth(value)))
                    else:
                        # Unary plus leaves the integer unchanged.
                        yield evaluated, value
        elif isinstance(node, c_ast.BinaryOp):
            yield from self.binary(state, node)
        elif isinstance(node, c_ast.Cast):
            for evaluated, value in self.evaluate(state, node.expr):
                yield evaluated, convert(value, self.program.types[node], self.program.types[node.expr])
        else:
            raise AssertionError(f"unexpected expression {node!r}")

    def binary(self, state: State, node: c_ast.BinaryOp) -> Iterator[tuple[State, Scalar]]:
        op = node.op
        for evaluated, left in self.evaluate(state, node.left):
            if op in ("&&", "||"):
                for branch, taken in self.checks.split(evaluated, truth(left), node.left):
                    branch = branch.record(node, f"{op} left operand {'true' if taken else 'false'}")
                    # A true left operand ends ||. A false left operand ends &&.
                    if taken == (op == "||"):
                        yield branch, z3.IntVal(int(taken))
                    else:
                        # Evaluate the right side only when it can affect the result.
                        for right_state, right in self.evaluate(branch, node.right):
                            yield right_state, c_boolean(truth(right))
            else:
                # Other binary operators need values from both operands.
                for right_state, right in self.evaluate(evaluated, node.right):
                    yield from self.binary_value(right_state, node, left, right)

    def binary_value(
        self, state: State, node: c_ast.BinaryOp, left: Scalar | Pointer, right: Scalar | Pointer,
    ) -> Iterator[tuple[State, Scalar]]:
        op = node.op
        if isinstance(left, Pointer) or isinstance(right, Pointer):
            equal, defined = pointer_equality(state.heap, pointer(left), pointer(right))
            if defined is not None:
                # Keep the cases where abstract allocation IDs suffice to decide equality.
                state = self.checks.require(
                    state, defined, node, "pointer equality depends on allocation addresses",
                )
                if state is None:
                    return
            yield state, c_boolean(equal if op == "==" else z3.Not(equal))
            return

        unsigned = CType.SIZE in (self.program.types[node.left], self.program.types[node.right])
        yield from self.integer_result(state, node, op, left, right, unsigned=unsigned)

    def integer_result(
        self, state: State, node: c_ast.Node, op: str, left: Scalar, right: Scalar, *, unsigned: bool,
    ) -> Iterator[tuple[State, Scalar]]:
        if unsigned:
            left, right = unsigned_size(left), unsigned_size(right)
        if op in ("/", "%"):
            # Limit the quotient or remainder to inputs where the operation is defined.
            valid = division_defined(left, right)
            safe = self.checks.require(state, valid, node, "undefined integer division")
            if safe is not None:
                yield safe, integer_division(op, left, right)
        elif op in ARITHMETIC_OPERATORS:
            value = integer_binary(op, left, right)
            if unsigned:
                yield state, unsigned_size(value)
            else:
                yield from self.checks.checked_int(state, value, node)
        else:
            # Comparisons already produce a Z3 Boolean. C expressions use integer 0 or 1.
            yield state, c_boolean(integer_binary(op, left, right))
