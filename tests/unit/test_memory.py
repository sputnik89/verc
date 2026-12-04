"""Symbolic heap, automatic arrays, VLAs, row decay, aliasing, and memory-safety tests."""

import unittest

from .helpers import REPO_ROOT, ModeTestCase, MultiModeTestCase, expand_solver_modes


@expand_solver_modes
class MemoryModelTests(ModeTestCase):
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
        for kind, body in cases.items():
            with self.subTest(kind=kind):
                result = self.main_program(body)
                self.assertEqual(result.status, "UNSAFE")
                self.assertEqual(result.violation.kind, kind)
                self.assertTrue(result.violation.location.startswith("test.c:1:"))

    def test_symbolic_bounds_witness(self):
        result = self.check(
            """int test(int i) {
                int *p = malloc(sizeof(int) * 3);
                if (!p) return 0;
                if (i == 3) p[i] = 9;
                return 0;
            }""",
            entry="test",
        )
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.inputs, {"i": 3})
        self.assertEqual(result.violation.trace[-1].values, {"allocation": 1, "index": 3, "length": 3})

    def test_symbolic_write_is_visible_through_alias(self):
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
        source = (REPO_ROOT / "examples/use_after_free.c").read_text(encoding="utf-8")
        result = self.check(source, entry="verify")
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.inputs, {"read_after_release": 1})
        self.assertIn("call release", [event.action for event in result.violation.trace])
        self.assertIn("free allocation #1", [event.action for event in result.violation.trace])

    def test_branch_heap_isolation(self):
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
        result = self.main_program(
            "int *p = malloc(4); if (!p) return 0; free(p); "
            "int *q = malloc(4); if (!q) return 0; *q = 42; return *p;"
        )
        self.assertEqual(result.status, "UNSAFE")
        self.assertEqual(result.violation.kind, "use-after-free")

    def test_safe_one_past_pointer_can_index_back_into_object(self):
        result = self.main_program(
            "int *p = malloc(8); if (!p) return 0; int *end = &p[2]; "
            "end[-1] = 1; int out = p[1]; free(&p[0]); return out;"
        )
        self.assertEqual(result.status, "SAFE")

    def test_loop_finds_bug_in_later_iteration(self):
        result = self.main_program(
            "int *p = malloc(8); if (!p) return 0; int i = 0; "
            "while (i <= 2) { p[i] = i; i++; } free(p);"
        )
        self.assertEqual(result.status, "UNSAFE")
        self.assertIn("while iteration 3", [event.action for event in result.violation.trace])

    def test_pointer_into_one_row_cannot_cross_into_another(self):
        result = self.main_program("int a[2][3]; int *row = a[0]; row[3] = 7;")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertEqual(result.violation.trace[-1].values["length"], 3)
        result = self.main_program("int a[2][3]; a[2][0] = 7;")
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

    def test_array_alias_expires_on_block_exit_and_loop_jump(self):
        result = self.main_program("int *p; { int a[1] = {2}; p = a; } return *p;")
        self.assertEqual(result.violation.kind, "use-after-scope")
        result = self.main_program("int *p; for (;;) { int a[1] = {2}; p = a; break; } return *p;")
        self.assertEqual(result.violation.kind, "use-after-scope")
        result = self.check("int *f(void) { int a[1]; return a; } int main(void) { int *p = f(); return *p; }")
        self.assertEqual(result.violation.kind, "use-after-scope")

    def test_free_rejects_automatic_array(self):
        result = self.main_program("int a[2]; free(a);")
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
        result = self.main_program("int *p = malloc(5); if (p) p[1] = 1;")
        self.assertEqual(result.violation.kind, "out-of-bounds")
        self.assertEqual(result.violation.trace[-1].values["length"], 1)
        self.assertEqual(self.main_program("char *p = malloc(0); free(p);").status, "SAFE")
        result = self.main_program("char *p = malloc(0); if (p) p[0] = 1;")
        self.assertEqual(result.violation.kind, "out-of-bounds")


class PointerAliasingTests(MultiModeTestCase):
    def test_symbolic_base_offset_and_negative_index_cancel(self):
        self.check_modes("""int entry(int base, int delta) {
            if (base < 0 || base > 4 || delta < -4 || delta > 4) return 0;
            if (base + delta < 0 || base + delta >= 4) return 0;
            int a[4];
            int *p = &a[base];
            int *q = &p[delta];
            *q = 91;
            if (a[base + delta] != 91) a[4] = 1;
            return 0;
        }""")

    def test_symbolic_last_write_wins_and_other_elements_are_unchanged(self):
        self.check_modes("""int entry(int i, int j, int k) {
            if (i < 0 || i >= 3 || j < 0 || j >= 3 || k < 0 || k >= 3) return 0;
            int a[3] = {0};
            int *p = a;
            int *q = p;
            p[i] = 11;
            q[j] = 22;
            int value = a[k];
            if (k == j && value != 22) a[3] = 1;
            if (k != j && k == i && value != 11) a[3] = 1;
            if (k != j && k != i && value != 0) a[3] = 1;
            return 0;
        }""")

    def test_partial_initialization_restricts_reads_before_later_branches(self):
        template = """int entry(int i, int j) {
            if (i < 0 || i >= 3 || j < 0 || j >= 3) return 0;
            int a[3]; int *p = a; int *q = p;
            p[i] = 7;
            int value = q[j];
            if (CONDITION) p[3] = 1;
            return 0;
        }"""
        self.check_modes(template.replace("CONDITION", "value != 7"), "INCOMPLETE",
                         reason="uninitialized array element")
        results = self.check_modes(template.replace("CONDITION", "value == 7"),
                                   "UNSAFE", "out-of-bounds")
        for result in results:
            self.assertEqual(result.violation.inputs["i"], result.violation.inputs["j"])

    def test_branch_specific_pointer_targets_keep_initialization_separate(self):
        source = """int entry(int flag, int i) {
            if (i < 0 || i >= 3) return 0;
            int a[3]; int b[3]; int *p = a;
            if (flag) { p = b; p[i] = 22; }
            else p[i] = 11;
            int value = p[i];
            if (flag && value != 22) p[3] = 1;
            if (!flag && value != 11) p[3] = 1;
            return 0;
        }"""
        self.check_modes(source)
        self.check_modes(source.replace("int value = p[i];", "int value = a[i];"),
                         "INCOMPLETE", reason="uninitialized array element")

    def test_lifetime_follows_object_not_pointer_variable(self):
        source = """int entry(int flag) {
            int *a = malloc(4); if (!a) return 0;
            int *b = malloc(4); if (!b) { free(a); return 0; }
            *a = 11; *b = 22;
            int *p = a;
            if (flag) p = b;
            free(a);
            if (GUARD) { int value = *p; if (value != 22) p[1] = 0; }
            free(b);
            return 0;
        }"""
        self.check_modes(source.replace("GUARD", "flag"))
        self.check_modes(source.replace("GUARD", "!flag"), "UNSAFE", "use-after-free")

    def test_symbolic_byte_sizes_count_only_complete_elements(self):
        for element, width in (("int", 4), ("char", 1), ("unsigned char", 1)):
            with self.subTest(element=element):
                source = f"""int entry(int bytes) {{
                    if (bytes < 0 || bytes > 17) return 0;
                    {element} *p = malloc(bytes);
                    if (!p) return 0;
                    if (bytes < {width}) {{ free(p); return 0; }}
                    int index = bytes / {width} - 1;
                    p[index] = 7;
                    int value = p[index];
                    if (value != 7) p[bytes / {width}] = 0;
                    free(p);
                    return 0;
                }}"""
                self.check_modes(source)
                results = self.check_modes(source.replace(f"bytes / {width} - 1", f"bytes / {width}"),
                                           "UNSAFE", "out-of-bounds")
                for result in results:
                    self.assertEqual(result.violation.trace[-1].values["length"],
                                     result.violation.inputs["bytes"] // width)

    def test_one_past_formation_and_dereference_are_distinct(self):
        setup = "int a[4]; int *end = &a[4];"
        self.check_modes(f"int entry(void) {{ {setup} int *last = &end[-1]; *last = 9; return a[3]; }}")
        for operation in ("return *end;", "*end = 9;", "int *p = &a[5];"):
            with self.subTest(operation=operation):
                self.check_modes(f"int entry(void) {{ {setup} {operation} return 0; }}",
                                 "UNSAFE", "out-of-bounds")

    def test_multidimensional_row_bounds_survive_calls_and_aliases(self):
        source = """int *end_of_row(int *p) { return &p[4]; }
        int entry(int r, int c, int k) {
            if (r < 0 || r >= 2 || c < 0 || c >= 3 || k < 0 || k >= 4) return 0;
            int a[2][3][4]; int *p = a[r][c];
            p[k] = 7;
            if (a[r][c][k] != 7) a[2][0][0] = 0;
            int *end = end_of_row(p);
            end[INDEX] = 9;
            return a[r][c][3];
        }"""
        self.check_modes(source.replace("INDEX", "-1"))
        self.check_modes(source.replace("INDEX", "0"), "UNSAFE", "out-of-bounds")

    def test_scope_expiration_on_return_break_and_continue(self):
        sources = [
            "int *f(void) { int a[2] = {1}; return &a[1]; } int entry(void) { int *p = f(); OP }",
            "int entry(void) { int *p; for (;;) { int a[1] = {1}; p = a; break; } OP }",
            "int entry(void) { int *p; for (int i = 0; i < 1; i++) { int a[1] = {1}; p = a; continue; } OP }",
        ]
        for source in sources:
            for operation in ("return *p;", "*p = 3; return 0;"):
                with self.subTest(source=source, operation=operation):
                    self.check_modes(source.replace("OP", operation), "UNSAFE", "use-after-scope")

    def test_null_and_freed_aliases_reject_both_read_and_write(self):
        setups = [
            ("int *p = NULL;", "null-dereference"),
            ("int *a = malloc(4); if (!a) return 0; int *p = a; free(a); "
             "a = malloc(4); if (!a) return 0; *a = 9;", "use-after-free"),
        ]
        for setup, kind in setups:
            for operation in ("return *p;", "*p = 3; return 0;"):
                with self.subTest(kind=kind, operation=operation):
                    self.check_modes(f"int entry(void) {{ {setup} {operation} }}", "UNSAFE", kind)

    def test_character_conversion_is_visible_through_aliases(self):
        for element, expected in (("int", 511), ("char", -1), ("signed char", -1), ("unsigned char", 255)):
            with self.subTest(element=element):
                self.check_modes(f"""int entry(int i) {{
                    if (i < 0 || i >= 3) return 0;
                    {element} a[3]; {element} *p = a; {element} *q = &p[i];
                    *q = 511;
                    if (a[i] != {expected}) p[3] = 1;
                    return 0;
                }}""")

    def test_repeated_alias_updates_and_exploration_cutoff(self):
        source = """void store(int *p, int index, int value) { p[index] = value; }
        int entry(int index) {
            if (index < 0 || index >= 4) return 0;
            int a[4]; int *p = a; int *q = p;
            for (int i = 0; i < 32; i++) {
                store(q, index, i);
                if (p[index] != i) a[4] = 0;
            }
            if (a[index] != 31) a[4] = 0;
            return 0;
        }"""
        self.check_modes(source, loop_bound=32)
        self.check_modes(source, "INCOMPLETE", reason="loop bound 31 reached", loop_bound=31)

    def test_memory_loaded_index_drives_another_allocation_access(self):
        source = """int entry(int i, int j) {
            if (i < 0 || i >= 3 || j < -1 || j > 3) return 0;
            int indices[3] = {0}; int data[3] = {0};
            int *p = indices;
            p[i] = j;
            int k = indices[i];
            GUARD
            int *q = &data[k];
            *q = 42;
            if (data[j] != 42) data[3] = 0;
            return 0;
        }"""
        self.check_modes(source.replace("GUARD", "if (k < 0 || k >= 3) return 0;"))
        for result in self.check_modes(source.replace("GUARD", ""), "UNSAFE", "out-of-bounds"):
            self.assertIn(result.violation.inputs["j"], (-1, 3))

    def test_memory_loaded_flag_controls_free_and_later_access(self):
        source = """int entry(int x) {
            int flag[1]; int *alias = flag; *alias = x;
            int *p = malloc(4); if (!p) return 0; *p = 7;
            if (flag[0] > 0) free(p);
            if (*alias COMPARISON 0) { int value = *p; free(p); return value; }
            return 0;
        }"""
        self.check_modes(source.replace("COMPARISON", "<="))
        for result in self.check_modes(source.replace("COMPARISON", ">="), "UNSAFE", "use-after-free"):
            self.assertGreater(result.violation.inputs["x"], 0)

    def test_overlapping_forward_copy_reads_prior_writes(self):
        self.check_modes("""int entry(int offset) {
            if (offset < 0 || offset > 2) return 0;
            int a[6] = {0, 1, 2, 3, 4, 5};
            int *src = a; int *dst = &a[offset];
            for (int i = 0; i < 6 - offset; i++) dst[i] = src[i];
            for (int k = 0; k < 6; k++) {
                if (offset == 0 && a[k] != k) a[6] = 0;
                if (offset > 0 && a[k] != k % offset) a[6] = 0;
            }
            return 0;
        }""", loop_bound=6)


if __name__ == "__main__":
    unittest.main()
