"""Call frames, pending instructions, and state for an execution path."""

from dataclasses import dataclass, replace

from pycparser import c_ast
import z3

from ..diagnostics import Details, Event
from ..program.heap import Allocation, Heap, release
from ..program.values import Pointer, Value


# A standalone call has no place to put a return value.
Destination = c_ast.Node | None


@dataclass(frozen=True)
class EndScope:
    """Drop the block's locals after its last statement."""

    pass


@dataclass(frozen=True)
class Loop:
    """Check a loop guard before the next body execution."""

    node: c_ast.While | c_ast.DoWhile | c_ast.For
    iterations: int


@dataclass(frozen=True)
class LoopEnd:
    """Resume a guard or for update after a body, including after continue."""

    next_test: Loop


@dataclass(frozen=True)
class Deliver:
    """Apply a function's returned value in the caller's frame."""

    target: Destination
    value: Value


# A frame queues both source statements and instructions for resuming execution.
Instruction = c_ast.Node | EndScope | Loop | LoopEnd | Deliver


@dataclass(frozen=True)
class Frame:
    """Keep one call's locals and pending instructions, with the next one first."""

    name: str
    scopes: tuple[dict[str, Value], ...]
    pending: tuple[Instruction, ...]
    return_to: Destination = None

    def read(self, name: str) -> Value:
        # The innermost binding wins when a block shadows an outer variable.
        return next(scope[name] for scope in reversed(self.scopes) if name in scope)

    def bind(self, name: str, value: Value, declare: bool = False) -> "Frame":
        scopes = list(self.scopes)
        index = len(scopes) - 1
        # Declarations bind in the current block. Assignments update the nearest binding.
        if not declare:
            while name not in scopes[index]:
                index -= 1
        # Copy the changed scope so another path can keep its old bindings.
        scopes[index] = {**scopes[index], name: value}
        return replace(self, scopes=tuple(scopes))


@dataclass(frozen=True)
class State:
    """Snapshot of one feasible path. Its call frames share the same heap.

    Branches can share unchanged data because updates create new frames,
    heap mappings, or constraint tuples.
    """

    frames: tuple[Frame, ...]
    heap: Heap
    # Every constraint must hold for this path to reach its next instruction.
    constraints: tuple[z3.BoolRef, ...] = ()
    trace: tuple[Event, ...] = ()

    @property
    def frame(self) -> Frame:
        return self.frames[-1]

    def with_frame(self, frame: Frame) -> "State":
        """Update the active call while keeping the suspended callers."""
        return replace(self, frames=(*self.frames[:-1], frame))

    def prepend(self, *instructions: Instruction) -> "State":
        """Run the new instructions before the existing ones, in the given order."""
        return self.with_frame(replace(self.frame, pending=(*instructions, *self.frame.pending)))

    def record(self, node: c_ast.Node, action: str, details: Details = ()) -> "State":
        return replace(self, trace=(*self.trace, Event(str(node.coord), action, details)))

    def with_allocation(self, number: int, allocation: Allocation) -> "State":
        """Update one heap object on this path, keeping its ID for every alias."""
        return replace(self, heap={**self.heap, number: allocation})

    def expire_arrays(self, scopes: tuple[dict[str, Value], ...]) -> "State":
        # Owning array bindings keep their dimensions. Aliases produced by decay do not.
        expired = {
            value.allocation: release(self.heap[value.allocation])
            for scope in scopes for value in scope.values()
            if isinstance(value, Pointer) and value.dimensions
        }
        return replace(self, heap={**self.heap, **expired}) if expired else self
