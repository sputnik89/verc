"""Source traces, verification results, and concrete counterexamples."""

from dataclasses import dataclass

import z3

from .program.values import Scalar


Details = tuple[tuple[str, Scalar], ...]


@dataclass(frozen=True)
class Step:
    """A source event with its values filled in by the witness."""

    location: str
    action: str
    values: dict[str, int]


@dataclass(frozen=True)
class Violation:
    """The first reported memory error and one input that reaches it."""

    kind: str
    location: str
    inputs: dict[str, int]
    trace: tuple[Step, ...]


@dataclass(frozen=True)
class Result:
    """The verdict and what the search learned before it stopped."""

    status: str
    violation: Violation | None
    incomplete_reasons: tuple[str, ...]
    solver_calls: int
    solver_seconds: float
    solver_mode: str = "baseline"
    cache_hits: int = 0


@dataclass(frozen=True)
class Event:
    """Keep values symbolic until a counterexample supplies concrete inputs."""

    location: str
    action: str
    details: Details = ()


class FoundViolation(Exception):
    """Carry a confirmed violation back to the executor's worklist loop."""

    def __init__(self, violation: Violation):
        self.violation = violation


def make_violation(
    inputs: dict[str, Scalar], trace: tuple[Event, ...], location: str,
    kind: str, model: z3.ModelRef, details: Details,
) -> Violation:
    """Use one Z3 model for the inputs and every value shown in the trace."""
    def evaluate(value: Scalar) -> int:
        # A satisfying model can leave unconstrained inputs unspecified.
        return model.eval(value, model_completion=True).as_long()

    # Add the failed operation itself after the events that led up to it.
    steps = tuple(
        Step(event.location, event.action, {name: evaluate(value) for name, value in event.details})
        for event in (*trace, Event(location, kind, details))
    )
    return Violation(kind, location, {name: evaluate(value) for name, value in inputs.items()}, steps)
