"""Abstract allocations, memory predicates, and pure heap updates."""

from dataclasses import dataclass, replace

import z3

from .values import Pointer, Scalar


@dataclass(frozen=True)
class Allocation:
    """A heap object with symbolic arrays for contents and initialization."""

    length: Scalar
    live: bool
    contents: z3.ArrayRef
    initialized: z3.ArrayRef
    dynamic: bool

    def contains(
        self, offset: Scalar, *, region: tuple[Scalar, Scalar] | None = None,
        allow_one_past: bool = False,
    ) -> z3.BoolRef:
        # A pointer may point one past the last element. Reads and writes need an element.
        start, length = region if region is not None else (0, self.length)
        limit = start + length + int(allow_one_past)
        return z3.And(start <= offset, offset < limit)

    def is_initialized(self, offset: Scalar) -> z3.BoolRef:
        """Build a predicate for a prior write to this exact, possibly symbolic offset."""
        return z3.Select(self.initialized, offset)

    def read(self, offset: Scalar) -> Scalar:
        """Read the value after the caller has checked bounds and initialization."""
        return z3.simplify(z3.Select(self.contents, offset))

    def store(self, offset: Scalar, value: Scalar) -> "Allocation":
        # Z3 Store returns a new array term. Sibling paths can keep the old one.
        return replace(
            self, contents=z3.Store(self.contents, offset, value),
            initialized=z3.Store(self.initialized, offset, z3.BoolVal(True)),
        )


# IDs belong to one path's heap. The executor keeps each path's updates separate.
Heap = dict[int, Allocation]


def allocate(
    heap: Heap, length: Scalar, *, dimensions: tuple[Scalar, ...] = (), zeroed: bool = False,
) -> tuple[Heap, Pointer]:
    """Create a dynamic object or an automatic array on this execution path."""
    # Freed entries stay in the heap, so each new object gets a fresh ID.
    number = len(heap) + 1
    # The initial zeros are placeholders. Every element starts uninitialized.
    allocation = Allocation(
        z3.simplify(length), True, z3.K(z3.IntSort(), z3.IntVal(0)),
        z3.K(z3.IntSort(), z3.BoolVal(zeroed)), dynamic=not dimensions,
    )
    return {**heap, number: allocation}, Pointer(number, z3.IntVal(0), dimensions)


def release(allocation: Allocation) -> Allocation:
    """Mark the object dead so later accesses through its aliases can be checked."""
    return replace(allocation, live=False)


def is_allocation_base(address: Pointer) -> z3.BoolRef:
    # The base-pointer check also works for a symbolic index that could be zero.
    return address.offset == 0
