"""Create automatic arrays and evaluate their initializers on each path."""

from collections.abc import Iterator
from dataclasses import replace
from math import prod

from pycparser import c_ast
import z3

from ..program.heap import allocate
from ..program.model import SIZE_MODULUS, CType, Program, byte_width
from ..program.values import Pointer, convert
from .expressions import ExpressionEvaluator
from .state import State


def declare_array(
    state: State, node: c_ast.Decl, program: Program, expressions: ExpressionEvaluator,
) -> Iterator[State]:
    declaration = program.arrays[node]
    kind = program.types[node]
    dimensions = [(state, ())]
    for bound in declaration.dimensions:
        if isinstance(bound, int):
            dimensions = [(path, (*shape, z3.IntVal(bound))) for path, shape in dimensions]
            continue
        # Evaluate each variable length once, before the array enters scope.
        checked_dimensions = []
        for path, shape in dimensions:
            for evaluated, value in expressions.evaluate(path, bound):
                safe = expressions.checks.require(evaluated, value > 0, node, "nonpositive array bound")
                if safe is not None:
                    checked_dimensions.append((safe, (*shape, value)))
        dimensions = checked_dimensions

    for evaluated, shape in dimensions:
        length = prod(shape)
        safe = expressions.checks.require(
            evaluated, length * byte_width(kind.element) < SIZE_MODULUS, node,
            "array size exceeds the size_t range",
        )
        if safe is None:
            continue
        heap, address = allocate(
            safe.heap, length, dimensions=shape, zeroed=declaration.initializers is not None,
        )
        allocated = replace(safe, heap=heap).with_frame(
            safe.frame.bind(node.name, address, declare=True),
        ).record(
            node, f"declare array {node.name} as allocation #{address.allocation}", (("length", length),),
        )
        yield from _initialize_array(
            allocated, address, kind.element, declaration.initializers or (), expressions,
        )


def _initialize_array(
    state: State, address: Pointer, element: CType, entries: tuple[tuple[int, c_ast.Node | int], ...],
    expressions: ExpressionEvaluator,
) -> Iterator[State]:
    states = [state]
    number = address.allocation
    for index, initializer in entries:
        updated = []
        for partial in states:
            if isinstance(initializer, int):
                values = ((partial, z3.IntVal(initializer)),)
                source = CType.INT
            else:
                values = expressions.evaluate(partial, initializer)
                source = expressions.program.types[initializer]
            for evaluated, value in values:
                obj = evaluated.heap[number]
                stored = obj.store(z3.IntVal(index), convert(value, element, source))
                updated.append(evaluated.with_allocation(number, stored))
        states = updated
    yield from states

