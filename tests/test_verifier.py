from pathlib import Path
import unittest
from unittest.mock import patch

import z3

from verc import Unsupported, verify


class VerifierTests(unittest.TestCase):
    solver_mode = "baseline"

    def check(self, source, **options):
        # A stable filename lets tests check source locations without writing a file.
        return verify(source, filename="test.c", solver_mode=self.solver_mode, **options)

    def program(self, body, **options):
        # Keep one-line fixtures on line 1 so the expected diagnostic stays simple.
        return self.check(f"int main(void) {{ {body} }}", **options)

    def test_all_five_heap_violations(self):
        # Guard malloc failure in cases that need a real allocation.
        setup = "int *p = malloc(2 * sizeof *p); if (!p) return 0;"
        cases = {
            "use-after-free": setup + "int *alias = p; free(p); *alias = 1;",
            "double-free": setup + "int *alias = p; free(alias); free(p);",
            "invalid-free": setup + "free(&p[1]);",
            "out-of-bounds": setup + "p[-1] = 42;",
            "null-dereference": "int *p = malloc(4); *p = 1;",
        }
        # The kind check catches fixtures that hit a different error first.
        for kind, body in cases.items():
            with self.subTest(kind=kind):
                result = self.program(body)
                self.assertEqual(result.status, "UNSAFE")
                self.assertEqual(result.violation.kind, kind)
                self.assertTrue(result.violation.location.startswith("test.c:1:"))

    def test_symbolic_bounds_witness(self):
        # The guard pins the witness to the first index past the allocation.
        result = self.check(
            """int test(int i) {
                int *p = malloc(sizeof(int) * 3);
                if (!p) return 0;
                if (i == 3) p[i] = 9;
                return 0;
            }""",
            entry="test",
        )
        # The trace should show the concrete index and the length that made it invalid.
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.inputs, {"i": 3})
        self.assertEqual(result.violation.trace[-1].values, {"allocation": 1, "index": 3, "length": 3})

    def test_symbolic_write_is_visible_through_alias(self):
        # The out-of-bounds write should be unreachable if the alias reads back 42.
        result = self.check(
            """int test(int i) {
                int *p = malloc(4 * sizeof(int));
                if (!p || i < 0 || i >= 4) return 0;
                int *alias = p;
                p[i] = 42;
                if (alias[i] != 42) p[4] = 0;
                free(alias);
                return 0;
            }""",
            entry="test",
        )
        self.assertEqual(result.status, "SAFE")

    def test_release_in_callee_with_source_trace(self):
        source = (Path(__file__).resolve().parents[1] / "examples/use_after_free.c").read_text(encoding="utf-8")
        result = self.check(source, entry="verify")
        # The witness must show the callee entering and freeing the caller's allocation.
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.inputs, {"read_after_release": 1})
        self.assertIn("call release", [event.action for event in result.violation.trace])
        self.assertIn("free allocation #1", [event.action for event in result.violation.trace])

    def test_branch_heap_isolation(self):
        # Freeing p on the first branch must leave the sibling branch's p live.
        result = self.check(
            """int test(int x) {
                int *p = malloc(4);
                if (!p) return 0;
                if (x == 0) free(p);
                else { *p = 42; free(p); }
                return 0;
            }""",
            entry="test",
        )
        self.assertEqual(result.status, "SAFE")

    def test_old_alias_survives_as_dangling_after_new_allocation(self):
        # A new allocation must leave an old dangling pointer tied to its freed object.
        result = self.program(
            "int *p = malloc(4); if (!p) return 0; free(p); "
            "int *q = malloc(4); if (!q) return 0; *q = 42; return *p;"
        )
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.kind, "use-after-free")

    def test_safe_one_past_pointer_can_index_back_into_object(self):
        # The pointer may start one past the end and index back to a valid element.
        result = self.program(
            "int *p = malloc(8); if (!p) return 0; int *end = &p[2]; "
            "end[-1] = 1; int out = p[1]; free(&p[0]); return out;"
        )
        self.assertEqual(result.status, "SAFE")

    def test_loop_bound_checks_guard_at_boundary(self):
        # At two iterations the guard is false. At one, another iteration is feasible.
        result = self.program("int i = 0; while (i < 2) i++; return i;", loop_bound=2)
        self.assertEqual(result.status, "SAFE")
        result = self.program("int i = 0; while (i < 2) i++; return i;", loop_bound=1)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("loop bound 1 reached", result.incomplete_reasons[0])

    def test_loop_finds_bug_in_later_iteration(self):
        # Two stores fit. The third iteration writes to the first invalid index.
        result = self.program(
            "int *p = malloc(8); if (!p) return 0; int i = 0; "
            "while (i <= 2) { p[i] = i; i++; } free(p);"
        )
        self.assertEqual(result.status, "UNSAFE")
        self.assertIn("while iteration 3", [event.action for event in result.violation.trace])

    def test_direct_recursion_preserves_locals_and_checks_bound(self):
        # The innermost call writes to the shared heap. Each caller keeps its own n.
        source = """int descend(int n, int *p) {
            if (n == 0) { *p = 42; return 0; }
            int result = descend(n - 1, p);
            if (n == 2 && *p != 42) p[1] = 0;
            return result;
        }
        int main(void) {
            int *p = malloc(4);
            if (!p) return 0;
            descend(2, p);
            free(p);
            return 0;
        }"""
        # Reaching n == 0 from n == 2 takes two re-entries after the first call.
        self.assertEqual(self.check(source, recursion_bound=2).status, "SAFE")
        bound = self.check(source, recursion_bound=1)
        self.assertEqual(bound.status, "INCOMPLETE")
        self.assertIn("recursion bound 1 reached for descend", bound.incomplete_reasons[0])

    def test_prototypes_return_values_and_scope_shadowing(self):
        # The call uses the prototype. The inner p shadows the returned pointer.
        result = self.check(
            """int *allocate(void);
            int main(void) {
                int *p = allocate();
                if (!p) return 0;
                { int *p = NULL; free(p); }
                *p = 7;
                free(p);
                return 0;
            }
            int *allocate(void) { return (int *)malloc(sizeof(int)); }""",
        )
        self.assertEqual(result.status, "SAFE")

    def test_short_circuit_skips_null_access(self):
        # Each left operand decides the result before the null dereference could run.
        result = self.program("int *p = NULL; if (p && *p) return 1; if (!p || *p) return 0;")
        self.assertEqual(result.status, "SAFE")

    def test_infeasible_loop_branch_does_not_count_as_cutoff(self):
        # The outer guard makes the loop body unreachable even with a zero iteration bound.
        result = self.check(
            "int test(int i) { if (i < 0) { while (i >= 0) {} } return 0; }",
            entry="test", loop_bound=0,
        )
        self.assertEqual(result.status, "SAFE")

    def test_other_undefined_behavior_prevents_safe_verdict(self):
        # Reaching any of these operations should leave the verdict incomplete.
        cases = {
            "uninitialized variable": "int x; return x;",
            "uninitialized heap element": "int *p = malloc(4); if (p) return *p; return 0;",
            "signed int overflow": "return 2147483647 + 1;",
            "undefined integer division": "return 22 / 0;",
        }
        for reason, body in cases.items():
            with self.subTest(reason=reason):
                result = self.program(body)
                self.assertEqual(result.status, "INCOMPLETE")
                self.assertIn(reason, result.incomplete_reasons[0])

    def test_division_and_remainder_truncate_toward_zero(self):
        # Any rounding error would send execution into the null dereference.
        result = self.program("if (-5 / 2 != -2 || -5 % 2 != -1) { int *p = NULL; *p = 1; }")
        self.assertEqual(result.status, "SAFE")

    def test_solver_unknown_is_incomplete(self):
        # Force unknown to make the test independent of solver speed.
        with patch("verc.smt.solver.z3.Solver") as solver:
            solver.return_value.check.return_value = z3.unknown
            solver.return_value.reason_unknown.return_value = "test timeout"
            result = self.check("int test(int i) { if (i) return 1; return 0; }", entry="test")
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("test timeout", result.incomplete_reasons[0])

    def test_unsupported_source_is_rejected_even_when_unreachable(self):
        # Validation scans the whole AST, including the body of if (0).
        bodies = [
            "if (0) { struct local { int field; } a; } return 0;",
            "int *p = calloc(4, sizeof *p);",
            "int *p = NULL; p = realloc(p, 4);",
            "int n = 1; int *p = &n;",
            "int *p = NULL; p = p + 1;",
            "return *0;",
        ]
        for body in bodies:
            with self.subTest(body=body), self.assertRaises(Unsupported):
                self.program(body)
        # The prototype makes f visible. The call graph still has a two-function cycle.
        with self.assertRaisesRegex(Unsupported, "direct recursion"):
            self.check(
                "int f(void); int g(void) { return f(); } int f(void) { return g(); }",
                entry="f",
            )

    def test_supported_header_and_comments_preserve_source_coordinates(self):
        # Blanking the include and a multiline comment must keep the reported line at 5.
        result = self.check(
            "#include <stdlib.h> /* header */\n"
            "int main(void) {\n"
            "    int *p = NULL; /* comment\n"
            "    continued */\n"
            "    *p = 1;\n}\n",
        )
        self.assertTrue(result.violation.location.startswith("test.c:5:"))


if __name__ == "__main__":
    unittest.main()
