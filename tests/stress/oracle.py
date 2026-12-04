"""Independent pure-Python concrete memory oracle (free of verc and Z3 imports)."""

from __future__ import annotations

from itertools import product

from .generator import Case


def narrowed(value: int, element: str) -> int:
    if element == "int":
        return value
    value %= 256
    return value if element == "unsigned char" or value < 128 else value - 256


def concrete(case: Case, i: int, j: int, flag: int) -> dict:
    """Interpret one finite input tuple using plain Python lists and liveness flags."""
    if not (case.lower <= i <= case.upper and case.lower <= j <= case.upper and flag in (0, 1)):
        return {"status": "SAFE"}
    memory = [[0 if case.zeroed else None for _ in range(case.length)] for _ in range(2)]
    live = [True, True]
    pointers = {"p": (0, 0), "q": (flag, case.offset)}
    guards = {
        "1": True, "flag": bool(flag), "!flag": not flag,
        "i == j": i == j, "i != j": i != j,
    }
    indices = {"i": i, "j": j, "0": 0, "-1": -1, "i - j": i - j, "j - i": j - i}

    def access(pointer: str, index: int):
        allocation, base = pointers[pointer]
        offset = base + index
        if not live[allocation]:
            return {"status": "UNSAFE", "kind": "use-after-free"}, allocation, offset
        if not 0 <= offset < case.length:
            return {"status": "UNSAFE", "kind": "out-of-bounds", "index": offset}, allocation, offset
        return None, allocation, offset

    for operation in case.operations:
        if not guards[operation.guard]:
            continue
        allocation, base = pointers[operation.pointer]
        if operation.kind == "free":
            if not case.dynamic or base != 0:
                return {"status": "UNSAFE", "kind": "invalid-free"}
            if not live[allocation]:
                return {"status": "UNSAFE", "kind": "double-free"}
            live[allocation] = False
            continue
        error, allocation, offset = access(operation.pointer, indices[operation.index])
        if error:
            return error
        if operation.kind == "write":
            memory[allocation][offset] = narrowed(operation.value, case.element)
        else:
            value = memory[allocation][offset]
            if value is None:
                return {"status": "INCOMPLETE"}
            if operation.trigger is not None and value == operation.trigger:
                error, _, _ = access("p", case.length)
                return error
    return {"status": "SAFE"}


def expected(case: Case) -> tuple[str, dict[tuple[int, int, int], dict]]:
    """Enumerate all guarded concrete inputs to establish ground-truth verdict and outcomes."""
    outcomes = {}
    for args in product(range(case.lower, case.upper + 1), range(case.lower, case.upper + 1), (0, 1)):
        outcomes[args] = concrete(case, *args)
    statuses = {item["status"] for item in outcomes.values()}
    verdict = "UNSAFE" if "UNSAFE" in statuses else "INCOMPLETE" if "INCOMPLETE" in statuses else "SAFE"
    return verdict, outcomes
