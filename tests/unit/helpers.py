"""Shared test mixins and multi-mode TestCase generation."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

from verc import verify
from verc.smt.solver import SOLVER_MODES


REPO_ROOT = Path(__file__).resolve().parents[2]


class ModeTestCase:
    """Base mixin instantiated once for each solver strategy."""

    solver_mode = "baseline"

    def check(self, source: str, **options):
        options.setdefault("filename", "test.c")
        return verify(source, solver_mode=self.solver_mode, **options)

    def main_program(self, body: str, **options):
        return self.check(f"int main(void) {{ {body} }}", **options)


class MultiModeTestCase(unittest.TestCase):
    """TestCase base with an inline helper to assert identical outcomes across all modes."""

    def check_modes(self, source: str, status: str = "SAFE", kind: str | None = None,
                    reason: str | None = None, **options):
        results = []
        for mode in SOLVER_MODES:
            with self.subTest(mode=mode):
                result = verify(source, entry="entry", solver_mode=mode, **options)
                self.assertEqual(result.status, status)
                self.assertEqual(result.violation.kind if result.violation else None, kind)
                if reason:
                    self.assertTrue(any(reason in item for item in result.incomplete_reasons))
                results.append(result)
        return results


def expand_solver_modes(cls):
    """Create Baseline*, Incremental*, and Cached* TestCase classes in the caller's module."""
    module = sys.modules[cls.__module__]
    prefixes = {
        "baseline": "Baseline",
        "incremental": "Incremental",
        "incremental-cache": "Cached",
    }
    for mode, prefix in prefixes.items():
        name = f"{prefix}{cls.__name__}"
        subclass = type(
            name,
            (cls, unittest.TestCase),
            {"solver_mode": mode, "__module__": cls.__module__},
        )
        setattr(module, name, subclass)
    return cls
