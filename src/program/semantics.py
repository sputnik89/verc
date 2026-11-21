"""C operator meanings and the conditions under which they are defined."""

import operator

import z3

from .heap import Heap
from .model import INT_MAX, INT_MIN
from .values import Pointer, Scalar


ARITHMETIC_OPERATORS = {"+", "-", "*"}
INTEGER_OPERATORS = ARITHMETIC_OPERATORS | {"/", "%", "<", "<=", ">", ">="}
# These operators build Z3 terms directly. Division needs C-specific rounding below.
_BINARY_OPERATIONS = {
    "+": operator.add, "-": operator.sub, "*": operator.mul,
    "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
    "==": operator.eq, "!=": operator.ne,
}


def int_range(value: Scalar) -> z3.BoolRef:
    """Use the same range for entry inputs and the results of signed arithmetic."""
    return z3.And(INT_MIN <= value, value <= INT_MAX)


def integer_binary(op: str, left: Scalar, right: Scalar) -> Scalar | z3.BoolRef:
    return _BINARY_OPERATIONS[op](left, right)


def division_defined(left: Scalar, right: Scalar) -> z3.BoolRef:
    # INT_MIN / -1 has an unrepresentable quotient. That also makes % undefined.
    return z3.And(right != 0, z3.Not(z3.And(left == INT_MIN, right == -1)))


def integer_division(op: str, left: Scalar, right: Scalar) -> Scalar:
    # Divide the magnitudes, then restore the sign to match C's rounding toward zero.
    # Compute the remainder from the signed quotient so it follows the dividend's sign.
    abs_left = z3.If(left < 0, -left, left)
    abs_right = z3.If(right < 0, -right, right)
    quotient = abs_left / abs_right
    quotient = z3.If((left < 0) == (right < 0), quotient, -quotient)
    return z3.simplify(quotient if op == "/" else left - quotient * right)


def pointer_equality(
    heap: Heap, left: Pointer, right: Pointer,
) -> tuple[z3.BoolRef, z3.BoolRef | None]:
    """Return equality and a guard for comparisons that can depend on placement."""
    if left.allocation == right.allocation:
        # Within one object, the two offsets are enough to decide equality.
        return left.offset == right.offset, None
    if left.allocation is None or right.allocation is None:
        # Here the IDs differ, so exactly one pointer is null.
        return z3.BoolVal(False), None

    # A one-past pointer could equal the base of an adjacent object.
    adjacent = z3.Or(
        z3.And(left.offset == heap[left.allocation].length, right.offset == 0),
        z3.And(right.offset == heap[right.allocation].length, left.offset == 0),
    )
    # Distinct objects compare unequal whenever the one-past case is ruled out.
    return z3.BoolVal(False), z3.Not(adjacent)
