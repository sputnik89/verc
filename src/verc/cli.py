"""Command-line interface for Verc."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import Unsupported, verify
from .smt.solver import SOLVER_MODES


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify memory safety in a subset of sequential C.")
    parser.add_argument("file", type=Path, help="path to the C source")
    parser.add_argument("--entry", default="main", help="entry function with symbolic int or char parameters")
    parser.add_argument("--loop-bound", type=int, default=8, help="body iterations per loop invocation")
    parser.add_argument("--recursion-bound", type=int, default=8, help="recursive re-entries per call chain")
    parser.add_argument("--timeout-ms", type=int, default=1000, help="timeout per Z3 query")
    parser.add_argument("--solver-mode", choices=SOLVER_MODES, default="baseline",
                        help="solver strategy (default: baseline)")
    parser.add_argument("--json", action="store_true", help="print a machine-readable result")
    options = parser.parse_args()

    # Pass the path along with the text so diagnostics can point back to the input file.
    try:
        result = verify(
            options.file.read_text(encoding="utf-8"), filename=str(options.file),
            entry=options.entry, loop_bound=options.loop_bound,
            recursion_bound=options.recursion_bound, timeout_ms=options.timeout_ms,
            solver_mode=options.solver_mode,
        )
    except (OSError, ValueError) as error:
        # Unsupported C and file or option errors all prevent a verification verdict.
        # Keep input errors machine-readable for callers that asked for JSON.
        status = "UNSUPPORTED" if isinstance(error, Unsupported) else "ERROR"
        if options.json:
            print(json.dumps({"status": status, "reason": str(error)}))
        else:
            print(f"{status}: {error}", file=sys.stderr)
        return 3

    if options.json:
        # asdict also expands the nested violation and trace steps.
        print(json.dumps(asdict(result), indent=2))
    else:
        print(result.status)
        if violation := result.violation:
            # Show the input needed to reproduce the path before listing its events.
            print(f"  {violation.kind} at {violation.location}")
            inputs = ", ".join(f"{name} = {value}" for name, value in violation.inputs.items())
            print(f"  Inputs: {inputs or '(none)'}")
            for step in violation.trace:
                values = ", ".join(f"{name}={value}" for name, value in step.values.items())
                detail = f" ({values})" if values else ""
                print(f"    {step.location}  {step.action}{detail}")
        # A witness can still be accompanied by cutoffs found earlier in the search.
        for reason in result.incomplete_reasons:
            print(f"  {reason}")
    # Scripts can distinguish a counterexample from an unfinished search by exit code.
    return {"SAFE": 0, "UNSAFE": 1, "INCOMPLETE": 2}[result.status]
