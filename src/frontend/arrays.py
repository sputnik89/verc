"""Validate the shape of local array initializers before execution."""

from math import prod
import operator

from pycparser import c_ast

from ..program.model import CHAR_TYPES, INT_MAX, INT_MIN, SIZE_MODULUS, CType, Type, byte_width
from ..program.values import integer_literal, quoted_bytes
from .parser import Unsupported


_OPERATORS = {
    "+": operator.add, "-": operator.sub, "*": operator.mul,
    "==": operator.eq, "!=": operator.ne, "<": operator.lt,
    "<=": operator.le, ">": operator.gt, ">=": operator.ge,
    "&&": lambda left, right: bool(left) and bool(right),
    "||": lambda left, right: bool(left) or bool(right),
}


def constant_int(
    node: c_ast.Node, sizes: dict[c_ast.UnaryOp, Type], types: dict[c_ast.Node, Type],
) -> int | None:
    def normalize(value: int) -> int | None:
        if types[node] is CType.SIZE:
            return value % SIZE_MODULUS
        return value if INT_MIN <= value <= INT_MAX else None

    if isinstance(node, c_ast.Constant):
        return integer_literal(node.type, node.value)
    if isinstance(node, c_ast.ID) and node.name == "NULL":
        return 0
    if isinstance(node, c_ast.Cast):
        value = constant_int(node.expr, sizes, types)
        if value is None:
            return None
        kind = types[node]
        bits = 8 if kind in CHAR_TYPES else 32
        wrapped = value % (2**bits)
        if kind is not CType.UNSIGNED_CHAR and wrapped >= 2 ** (bits - 1):
            return wrapped - 2**bits
        return wrapped
    if isinstance(node, c_ast.UnaryOp):
        if node.op == "sizeof":
            kind = sizes[node]
            if isinstance(kind, CType):
                return byte_width(kind)
            if None not in kind.shape:
                return prod(kind.shape) * byte_width(kind.element)
        if node.op in ("+", "-", "!"):
            value = constant_int(node.expr, sizes, types)
            if value is not None:
                if node.op == "!":
                    return int(not value)
                return normalize(value if node.op == "+" else -value)
    if isinstance(node, c_ast.BinaryOp):
        left = constant_int(node.left, sizes, types)
        if (node.op == "&&" and left == 0) or (node.op == "||" and left not in (None, 0)):
            return int(bool(left))
        right = constant_int(node.right, sizes, types)
        if left is not None and right is not None:
            if CType.SIZE in (types[node.left], types[node.right]):
                left, right = left % SIZE_MODULUS, right % SIZE_MODULUS
            if node.op in _OPERATORS:
                return normalize(int(_OPERATORS[node.op](left, right)))
            if node.op in ("/", "%") and right != 0 and (left, right) != (INT_MIN, -1):
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                return normalize(quotient if node.op == "/" else left - quotient * right)
    return None


def initializers(
    node: c_ast.Node, shape: tuple[int | None, ...], element: CType,
) -> tuple[int, tuple[tuple[int, c_ast.Node | int], ...]]:
    """Return the inferred outer length and the explicitly initialized elements."""
    entries: list[tuple[int, c_ast.Node | int]] = []

    def fail(at: c_ast.Node, reason: str):
        raise Unsupported(f"{at.coord}: {reason}")

    def string_values(literal: c_ast.Constant, limit: int | None, start: int) -> int:
        if element not in CHAR_TYPES:
            fail(literal, "string initializers require a character array")
        try:
            chars = quoted_bytes(literal.value, '"')
        except ValueError as error:
            fail(literal, str(error))
        if limit is not None and len(chars) > limit:
            fail(literal, "string initializer exceeds the array length")
        # C allows a sized array to omit the trailing zero when the text fills it.
        if limit is None or len(chars) < limit:
            chars = (*chars, 0)
        entries.extend(enumerate(chars, start))
        return len(chars)

    def walk(initializer: c_ast.Node, dims: tuple[int | None, ...], start: int) -> int:
        if isinstance(initializer, c_ast.Constant) and initializer.type == "string" and len(dims) == 1:
            return string_values(initializer, dims[0], start)
        if not isinstance(initializer, c_ast.InitList):
            fail(initializer, "expected a brace initializer or a character array string")

        stride = prod(dims[1:])
        limit = None if dims[0] is None else dims[0] * stride
        index = 0
        items = initializer.exprs or []
        if (len(dims) == 1 and len(items) == 1 and isinstance(items[0], c_ast.Constant)
                and items[0].type == "string"):
            return string_values(items[0], dims[0], start)
        for item in items:
            if limit is not None and index >= limit:
                fail(item, "too many array initializer elements")
            is_string = isinstance(item, c_ast.Constant) and item.type == "string"
            if len(dims) > 1 and index % stride == 0 and (
                isinstance(item, c_ast.InitList) or (is_string and len(dims) == 2)
            ):
                walk(item, dims[1:], start + index)
                index += stride
            else:
                while isinstance(item, c_ast.InitList) and len(item.exprs or []) == 1:
                    item = item.exprs[0]
                if isinstance(item, (c_ast.InitList, c_ast.NamedInitializer)):
                    fail(item, "unsupported array initializer")
                entries.append((start + index, item))
                index += 1
        return (index + stride - 1) // stride

    outer = walk(node, shape, 0)
    if shape[0] is None and outer == 0:
        fail(node, "an inferred array bound must be positive")
    return outer, tuple(entries)
