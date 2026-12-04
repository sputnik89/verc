"""Scalar arithmetic, C99 division, sizeof, control flow, calls, and bound cutoff tests."""

import unittest
from unittest.mock import patch

import z3

from .helpers import ModeTestCase, expand_solver_modes


@expand_solver_modes
class SemanticsTests(ModeTestCase):
    def test_loop_bound_checks_guard_at_boundary(self):
        # At two iterations the guard is false. At one, another iteration is feasible.
        result = self.main_program("int i = 0; while (i < 2) i++; return i;", loop_bound=2)
        self.assertEqual(result.status, "SAFE")
        result = self.main_program("int i = 0; while (i < 2) i++; return i;", loop_bound=1)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("loop bound 1 reached", result.incomplete_reasons[0])

    def test_infeasible_loop_branch_does_not_count_as_cutoff(self):
        # The outer guard makes the loop body unreachable even with a zero iteration bound.
        result = self.check(
            "int test(int i) { if (i < 0) { while (i >= 0) {} } return 0; }",
            entry="test", loop_bound=0,
        )
        self.assertEqual(result.status, "SAFE")

    def test_for_scope_continue_update_and_break(self):
        result = self.main_program("""
            int i = 42;
            int a[4] = {0};
            for (int i = 0; i < 4; i += 1) {
                if (i == 1) continue;
                if (i == 3) break;
                a[i] = i;
            }
            if (i != 42 || a[2] != 2 || a[3] != 0) a[4] = 1;
        """, loop_bound=4)
        self.assertEqual(result.status, "SAFE")

    def test_for_bound_after_update_and_missing_guard(self):
        result = self.main_program("for (int i = 0; i < 2; i++) {}", loop_bound=2)
        self.assertEqual(result.status, "SAFE")
        result = self.main_program("for (;;) {}", loop_bound=1)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("loop bound 1 reached", result.incomplete_reasons[0])

    def test_do_loop_executes_before_guard_and_checks_bound(self):
        result = self.main_program("int a[1]; do { a[1] = 2; } while (0);")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertIn("do-while iteration 1", [step.action for step in result.violation.trace])
        result = self.main_program("do {} while (0);", loop_bound=0)
        self.assertEqual(result.status, "INCOMPLETE")
        result = self.main_program("int i = 0; do { i++; continue; } while (i < 2);", loop_bound=2)
        self.assertEqual(result.status, "SAFE")

    def test_short_circuit_skips_null_access(self):
        # Each left operand decides the result before the null dereference could run.
        result = self.main_program("int *p = NULL; if (p && *p) return 1; if (!p || *p) return 0;")
        self.assertEqual(result.status, "SAFE")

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

    def test_char_conversion_and_integer_promotion(self):
        result = self.main_program(r"""
            char c = '\xff';
            unsigned char byte = 255;
            signed char s = (signed char)129;
            int a[1];
            if (c != -1 || c != '\xff' || byte + 1 != 256 || s != -127) a[1] = 1;
            byte++;
            if (byte != 0 || '\n' != 10 || sizeof(byte) != 1) a[1] = 1;
        """)
        self.assertEqual(result.status, "SAFE")

    def test_character_input_and_array_parameter(self):
        result = self.check("""
            int helper(char a[2]) { return a[1]; }
            int entry(unsigned char byte) {
                char text[] = "az";
                int value = helper(text);
                if (byte == 255 && value == 'z') text[3] = 'x';
                return 0;
            }
        """, entry="entry")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertEqual(result.violation.inputs, {"byte": 255})

    def test_division_and_remainder_truncate_toward_zero(self):
        # Any rounding error would send execution into the null dereference.
        result = self.main_program("if (-5 / 2 != -2 || -5 % 2 != -1) { int *p = NULL; *p = 1; }")
        self.assertEqual(result.status, "SAFE")

    def test_sizeof_fixed_row_does_not_evaluate_its_index(self):
        result = self.main_program("""
            int a[2][6 / 2];
            int b[sizeof a[9] / sizeof a[0][0]] = {1};
            if (b[2] != 0 || sizeof a != 24) b[3] = 1;
        """)
        self.assertEqual(result.status, "SAFE")

    def test_sizeof_arithmetic_uses_unsigned_size_t(self):
        result = self.main_program("""
            int a[1];
            if (-1 < sizeof(char) || (int)(sizeof(char) - 2) != -1) a[1] = 1;
        """)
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
                result = self.main_program(body)
                self.assertEqual(result.status, "INCOMPLETE")
                self.assertIn(reason, result.incomplete_reasons[0])

    def test_solver_unknown_is_incomplete(self):
        # Force unknown to make the test independent of solver speed.
        with patch("verc.smt.solver.z3.Solver") as solver:
            solver.return_value.check.return_value = z3.unknown
            solver.return_value.reason_unknown.return_value = "test timeout"
            result = self.check("int test(int i) { if (i) return 1; return 0; }", entry="test")
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("test timeout", result.incomplete_reasons[0])


if __name__ == "__main__":
    unittest.main()
