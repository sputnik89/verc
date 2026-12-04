"""Seeded random C pointer-program generator across four memory bug families."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import random


TYPES = ("int", "char", "signed char", "unsigned char")
VALUES = (-129, -1, 0, 1, 7, 127, 128, 255, 256, 511)
GUARDS = ("1", "flag", "!flag", "i == j", "i != j")
FAMILIES = ("contents", "initialization", "offsets", "lifetime")


@dataclass(frozen=True)
class Operation:
    kind: str
    pointer: str
    index: str = "i"
    value: int = 0
    guard: str = "1"
    trigger: int | None = None


@dataclass(frozen=True)
class Case:
    name: str
    family: str
    length: int
    element: str
    dynamic: bool
    zeroed: bool
    offset: int
    lower: int
    upper: int
    operations: tuple[Operation, ...]

    def source(self) -> str:
        n, element = self.length, self.element
        lines = [
            "int entry(int i, int j, int flag) {",
            f"    if (i < {self.lower} || i > {self.upper} || j < {self.lower} || j > {self.upper}) return 0;",
            "    if (flag < 0 || flag > 1) return 0;",
        ]
        if self.dynamic:
            lines.extend([
                f"    {element} *a = malloc({n} * sizeof({element}));",
                "    if (!a) return 0;",
                f"    {element} *b = malloc({n} * sizeof({element}));",
                "    if (!b) { free(a); return 0; }",
            ])
            if self.zeroed:
                lines.append(f"    for (int k = 0; k < {n}; k++) {{ a[k] = 0; b[k] = 0; }}")
        else:
            init = " = {0}" if self.zeroed else ""
            lines.extend([f"    {element} a[{n}]{init};", f"    {element} b[{n}]{init};"])
        lines.extend([
            f"    {element} *p = a;",
            f"    {element} *q = a;",
            "    if (flag) q = b;",
            f"    q = &q[{self.offset}];",
        ])
        for number, operation in enumerate(self.operations):
            lines.append(f"    if ({operation.guard}) {{")
            access = f"{operation.pointer}[{operation.index}]"
            if operation.kind == "write":
                lines.append(f"        {access} = {operation.value};")
            elif operation.kind == "read":
                lines.append(f"        int value{number} = {access};")
                if operation.trigger is not None:
                    # Expose incorrect data propagation as a verdict difference.
                    lines.append(f"        if (value{number} == {operation.trigger}) p[{n}] = 1;")
            else:
                lines.append(f"        free({operation.pointer});")
            lines.append("    }")
        lines.extend(["    return 0;", "}"])
        return "\n".join(lines) + "\n"


def generate(seed: int, count: int) -> Iterator[Case]:
    rng = random.Random(seed)
    for number in range(count):
        family = FAMILIES[number % len(FAMILIES)]
        n = rng.randint(1, 5)
        element = rng.choice(TYPES)
        dynamic = family == "lifetime" or bool(rng.getrandbits(1))
        zeroed = family != "initialization"
        offset = rng.randint(0, n) if family in ("offsets", "lifetime") else 0
        lower, upper = (-1, n) if family == "offsets" else (0, n - 1)
        operations = []
        if family == "lifetime":
            operations.append(Operation("free", rng.choice(("p", "q")), guard=rng.choice(GUARDS)))
        else:
            operations.append(Operation("write", "p", "i", rng.choice(VALUES)))
        for _ in range(rng.randint(3, 9)):
            kind = rng.choice(("read", "write", "free") if family == "lifetime" else ("read", "write"))
            index = rng.choice(("i", "j", "0", "-1", "i - j", "j - i") if family == "offsets" else ("i", "j", "0"))
            operations.append(Operation(
                kind, rng.choice(("p", "q")), index, rng.choice(VALUES), rng.choice(GUARDS),
                rng.choice(VALUES) if kind == "read" and rng.random() < 0.5 else None,
            ))
        yield Case(
            f"{number:04d}_{family}", family, n, element, dynamic, zeroed,
            offset, lower, upper, tuple(operations),
        )
