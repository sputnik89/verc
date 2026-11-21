"""Symbolic C values and their conversions."""

from dataclasses import dataclass
import re

import z3

from .model import CHAR_TYPES, ELEMENT_TYPES, INT_MAX, SIZE_MODULUS, CType, Type


# Integer terms can depend on inputs. The C int range is checked separately.
Scalar = z3.ArithRef


@dataclass(frozen=True)
class Pointer:
    """Identify an allocation and an element offset, which can be symbolic."""

    # None represents NULL.
    allocation: int | None
    offset: Scalar
    dimensions: tuple[Scalar, ...] = ()
    # A pointer into a multidimensional row keeps that row's bounds after decay.
    region: tuple[Scalar, Scalar] | None = None


NULL = Pointer(None, z3.IntVal(0))
# None as a whole value denotes an uninitialized local or a void return.
Value = Scalar | Pointer | None


def integer_literal(kind: str, spelling: str) -> int:
    if kind == "char":
        chars = quoted_bytes(spelling, "'")
        if len(chars) != 1:
            raise ValueError("expected a single-byte character constant")
        return chars[0] if chars[0] < 128 else chars[0] - 256
    # Accept plain int tokens in decimal, octal, or hex. Unary minus is a separate AST node.
    if kind != "int" or not re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)", spelling):
        raise ValueError("expected a signed int literal")
    base = 16 if spelling.lower().startswith("0x") else 8 if spelling.startswith("0") else 10
    try:
        value = int(spelling, base)
    except ValueError as error:
        raise ValueError("literal does not fit a signed 32-bit int") from error
    # A token that needs a wider or unsigned C type falls outside this subset.
    if value > INT_MAX:
        raise ValueError("literal does not fit a signed 32-bit int")
    return value


_ESCAPES = {
    "a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11,
    "'": 39, '"': 34, "?": 63, "\\": 92,
}
_BYTE = re.compile(r"\\(?:x[0-9a-fA-F]+|[0-7]{1,3}|.)|[^\\]")


def quoted_bytes(spelling: str, quote: str) -> tuple[int, ...]:
    """Decode ordinary C literals in the model's ASCII execution character set."""
    if not spelling.startswith(quote) or not spelling.endswith(quote):
        raise ValueError("expected an ordinary quoted literal")
    body = spelling[1:-1]
    units = _BYTE.findall(body)
    if "".join(units) != body:
        raise ValueError("invalid escape sequence")

    values = []
    for unit in units:
        if len(unit) == 1 and unit != quote:
            value = ord(unit)
            if value > 127:
                raise ValueError("only ASCII source characters are supported in literals")
        elif unit[1:2] in _ESCAPES:
            value = _ESCAPES[unit[1:]]
        elif unit.startswith("\\x") and len(unit) > 2:
            value = int(unit[2:], 16)
        elif len(unit) > 1 and unit[1] in "01234567":
            value = int(unit[1:], 8)
        else:
            raise ValueError("unsupported escape sequence or literal spelling")
        if value > 255:
            raise ValueError("escape sequence does not fit in a byte")
        values.append(value)
    return tuple(values)


def pointer(value: Value) -> Pointer:
    if isinstance(value, Pointer):
        return value
    # The frontend allows literal zero and NULL as the only integer inputs here.
    assert z3.is_int_value(value) and value.as_long() == 0
    return NULL


def unsigned_size(value: Scalar) -> Scalar:
    return z3.simplify(value % SIZE_MODULUS)


def narrow(value: Scalar, bits: int, *, signed: bool) -> Scalar:
    wrapped = z3.simplify(value % (2**bits))
    if not signed:
        return wrapped
    return z3.simplify(z3.If(wrapped >= 2 ** (bits - 1), wrapped - 2**bits, wrapped))


def convert(value: Value, kind: CType, source: Type | None = None) -> Value:
    if kind in ELEMENT_TYPES:
        address = pointer(value)
        if address.dimensions:
            return Pointer(address.allocation, address.offset, region=(address.offset, address.dimensions[0]))
        return address
    if kind in CHAR_TYPES:
        return narrow(value, 8, signed=kind is not CType.UNSIGNED_CHAR)
    if kind is CType.INT and source is CType.SIZE:
        return narrow(value, 32, signed=True)
    return value


def truth(value: Scalar | Pointer) -> z3.BoolRef:
    # Pointer truth depends on nullness. Integer truth depends on whether the term is zero.
    if isinstance(value, Pointer):
        return z3.BoolVal(value.allocation is not None)
    return value != 0


def c_boolean(condition: z3.BoolRef) -> Scalar:
    """Give a comparison or logical operator its C int result."""
    return z3.If(condition, 1, 0)
