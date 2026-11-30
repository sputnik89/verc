"""Data describing a validated C program and its types."""

from dataclasses import dataclass
from enum import Enum

from pycparser import c_ast


# Literal parsing, sizeof(int), and arithmetic use the same 32-bit int model.
INT_BYTES = 4
INT_MIN = -(2**31)
INT_MAX = 2**31 - 1
SIZE_MODULUS = 2**64
# These names are handled directly by the verifier and need no prototype in the AST.
BUILTINS = {"malloc", "free", "NULL"}


class CType(Enum):
    INT = "int"
    CHAR = "char"
    SIGNED_CHAR = "signed char"
    UNSIGNED_CHAR = "unsigned char"
    POINTER = "int *"
    CHAR_POINTER = "char *"
    SIGNED_CHAR_POINTER = "signed char *"
    UNSIGNED_CHAR_POINTER = "unsigned char *"
    VOID = "void"
    SIZE = "sizeof result"
    MALLOC = "malloc result"
    # A literal zero or NULL can stand for an int or a null pointer.
    ZERO = "null pointer constant"


CHAR_TYPES = (CType.CHAR, CType.SIGNED_CHAR, CType.UNSIGNED_CHAR)
INTEGER_TYPES = (CType.INT, CType.ZERO, CType.SIZE, *CHAR_TYPES)
POINTER_TYPES = {
    CType.INT: CType.POINTER,
    CType.CHAR: CType.CHAR_POINTER,
    CType.SIGNED_CHAR: CType.SIGNED_CHAR_POINTER,
    CType.UNSIGNED_CHAR: CType.UNSIGNED_CHAR_POINTER,
}
ELEMENT_TYPES = {pointer: element for element, pointer in POINTER_TYPES.items()}


@dataclass(frozen=True)
class ArrayType:
    element: CType
    # None marks a dimension that has to be evaluated for each declaration.
    shape: tuple[int | None, ...]

    @property
    def rank(self) -> int:
        return len(self.shape)

    @property
    def value(self) -> str:
        return self.element.value + "[]" * self.rank


Type = CType | ArrayType


@dataclass(frozen=True)
class ArrayDeclaration:
    # Constant bounds are folded. Variable bounds retain their AST expressions.
    dimensions: tuple[c_ast.Node | int, ...]
    initializers: tuple[tuple[int, c_ast.Node | int], ...] | None


@dataclass(frozen=True)
class Function:
    """Keep the body together with the types the executor needs at call and return."""

    definition: c_ast.FuncDef
    result: CType
    parameters: tuple[tuple[str, CType], ...]


@dataclass(frozen=True)
class Program:
    """Keep the validated AST and look up type and size information by node."""

    functions: dict[str, Function]
    entry: str
    types: dict[c_ast.Node, Type]
    allocation_types: dict[c_ast.FuncCall, CType]
    arrays: dict[c_ast.Decl, ArrayDeclaration]
    sizeof_types: dict[c_ast.UnaryOp, Type]


def arguments(node: c_ast.FuncCall) -> list[c_ast.Node]:
    """Treat a call with no argument node as an empty argument list."""
    return node.args.exprs if node.args else []


def call_expression(node: c_ast.Node | None) -> c_ast.FuncCall | None:
    """Find the call in a whole expression, including the supported malloc cast."""
    if isinstance(node, c_ast.FuncCall):
        return node
    if isinstance(node, c_ast.Cast) and isinstance(node.expr, c_ast.FuncCall):
        return node.expr
    return None


def value_type(kind: Type) -> Type:
    if isinstance(kind, ArrayType) and kind.rank == 1:
        return POINTER_TYPES[kind.element]
    return kind


def compatible(expected: Type, actual: Type) -> bool:
    actual = value_type(actual)
    return (
        expected == actual
        or (expected in INTEGER_TYPES and actual in INTEGER_TYPES)
        or (expected in ELEMENT_TYPES and actual in (CType.ZERO, CType.MALLOC))
    )


def byte_width(kind: CType) -> int:
    if kind in CHAR_TYPES:
        return 1
    if kind in ELEMENT_TYPES or kind is CType.SIZE:
        return 8
    return INT_BYTES
