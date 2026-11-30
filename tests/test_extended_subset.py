"""Regression checks for loops, character types, and the expanded array model."""

import unittest

from verc import Unsupported, verify


class ExtendedSubsetTests(unittest.TestCase):
    solver_mode = "baseline"

    def check(self, source, **options):
        return verify(source, solver_mode=self.solver_mode, **options)

    def main(self, body, **options):
        return self.check(f"int main(void) {{ {body} }}", **options)

    def test_for_scope_continue_update_and_break(self):
        result = self.main("""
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
        result = self.main("for (int i = 0; i < 2; i++) {}", loop_bound=2)
        self.assertEqual(result.status, "SAFE")
        result = self.main("for (;;) {}", loop_bound=1)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("loop bound 1 reached", result.incomplete_reasons[0])

    def test_do_loop_executes_before_guard_and_checks_bound(self):
        result = self.main("int a[1]; do { a[1] = 2; } while (0);")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertIn("do-while iteration 1", [step.action for step in result.violation.trace])
        result = self.main("do {} while (0);", loop_bound=0)
        self.assertEqual(result.status, "INCOMPLETE")
        result = self.main("int i = 0; do { i++; continue; } while (i < 2);", loop_bound=2)
        self.assertEqual(result.status, "SAFE")

    def test_char_conversion_and_integer_promotion(self):
        result = self.main(r"""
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

    def test_character_array_string_and_partial_brace_initialization(self):
        result = self.main(r"""
            char text[4] = "a\n";
            char filled[2] = "ab";
            int a[][3] = {{1, 2}, {3}};
            if (text[1] != '\n' || text[2] || text[3] || filled[1] != 'b') a[2][0] = 1;
            if (a[0][2] || a[1][0] != 3 || a[1][1]) a[2][0] = 1;
        """)
        self.assertEqual(result.status, "SAFE")

    def test_pointer_into_one_row_cannot_cross_into_another(self):
        result = self.main("int a[2][3]; int *row = a[0]; row[3] = 7;")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertEqual(result.violation.trace[-1].values["length"], 3)
        result = self.main("int a[2][3]; a[2][0] = 7;")
        self.assertEqual(result.violation.trace[-1].values["index"], 2)
        self.assertEqual(result.violation.trace[-1].values["length"], 2)

    def test_vla_lengths_are_evaluated_once(self):
        result = self.check("""
            int entry(int n) {
                if (n < 2 || n > 5) return 0;
                int a[2][n];
                int old = n;
                n = 1;
                a[1][old - 1] = 7;
                if (sizeof a != 2 * old * sizeof(int) || sizeof a[1] != old * sizeof(int))
                    a[2][0] = 1;
                return a[1][old - 1];
            }
        """, entry="entry")
        self.assertEqual(result.status, "SAFE")
        result = self.check("int entry(int n) { int a[n]; return 0; }", entry="entry")
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertIn("nonpositive array bound", result.incomplete_reasons[0])

    def test_sizeof_fixed_row_does_not_evaluate_its_index(self):
        result = self.main("""
            int a[2][6 / 2];
            int b[sizeof a[9] / sizeof a[0][0]] = {1};
            if (b[2] != 0 || sizeof a != 24) b[3] = 1;
        """)
        self.assertEqual(result.status, "SAFE")

    def test_array_alias_expires_on_block_exit_and_loop_jump(self):
        result = self.main("int *p; { int a[1] = {2}; p = a; } return *p;")
        self.assertEqual(result.violation.kind, "use-after-scope")
        result = self.main("int *p; for (;;) { int a[1] = {2}; p = a; break; } return *p;")
        self.assertEqual(result.violation.kind, "use-after-scope")
        result = self.check("int *f(void) { int a[1]; return a; } int main(void) { int *p = f(); return *p; }")
        self.assertEqual(result.violation.kind, "use-after-scope")

    def test_free_rejects_automatic_array(self):
        result = self.main("int a[2]; free(a);")
        self.assertEqual(result.violation.kind, "invalid-free")

    def test_symbolic_malloc_for_int_and_char(self):
        for element in ("int", "char"):
            with self.subTest(element=element):
                source = f"""
                    int entry(int n) {{
                        if (n < 1 || n > 8) return 0;
                        {element} *p = ({element} *)malloc(n * sizeof *p);
                        if (!p) return 0;
                        p[INDEX] = 7;
                        int value = p[INDEX];
                        free(p);
                        return value;
                    }}
                """
                safe = self.check(source.replace("INDEX", "n - 1"), entry="entry")
                self.assertEqual(safe.status, "SAFE")
                bad = self.check(source.replace("INDEX", "n"), entry="entry")
                self.assertEqual(bad.violation.kind, "out-of-bounds")
                self.assertEqual(bad.violation.trace[-1].values["length"], bad.violation.inputs["n"])

    def test_malloc_handles_partial_elements_and_zero_size(self):
        result = self.main("int *p = malloc(5); if (p) p[1] = 1;")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertEqual(result.violation.trace[-1].values["length"], 1)
        self.assertEqual(self.main("char *p = malloc(0); free(p);").status, "SAFE")
        result = self.main("char *p = malloc(0); if (p) p[0] = 1;")
        self.assertEqual(result.violation.kind, "out-of-bounds")

    def test_sizeof_arithmetic_uses_unsigned_size_t(self):
        result = self.main("""
            int a[1];
            if (-1 < sizeof(char) || (int)(sizeof(char) - 2) != -1) a[1] = 1;
        """)
        self.assertEqual(result.status, "SAFE")

    def test_array_initializer_forms_outside_subset_are_rejected(self):
        for body in [
            "int n = 2; int a[n] = {1};",
            "int a[2] = {a[1], 1};",
            r'char a[] = "\x01" "a";',
        ]:
            with self.subTest(body=body), self.assertRaises(Unsupported):
                self.main(body)


if __name__ == "__main__":
    unittest.main()
