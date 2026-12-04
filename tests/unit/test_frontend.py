"""Frontend parsing, coordinate preservation, initializer shape, and subset validation tests."""

import unittest

from verc import Unsupported
from .helpers import ModeTestCase, expand_solver_modes


@expand_solver_modes
class FrontendTests(ModeTestCase):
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
                self.main_program(body)
        # The prototype makes f visible. The call graph still has a two-function cycle.
        with self.assertRaisesRegex(Unsupported, "direct recursion"):
            self.check(
                "int f(void); int g(void) { return f(); } int f(void) { return g(); }",
                entry="f",
            )

    def test_array_initializer_forms_outside_subset_are_rejected(self):
        for body in [
            "int n = 2; int a[n] = {1};",
            "int a[2] = {a[1], 1};",
            r'char a[] = "\x01" "a";',
        ]:
            with self.subTest(body=body), self.assertRaises(Unsupported):
                self.main_program(body)

    def test_character_array_string_and_partial_brace_initialization(self):
        result = self.main_program(r"""
            char text[4] = "a\n";
            char filled[2] = "ab";
            int a[][3] = {{1, 2}, {3}};
            if (text[1] != '\n' || text[2] || text[3] || filled[1] != 'b') a[2][0] = 1;
            if (a[0][2] || a[1][0] != 3 || a[1][1]) a[2][0] = 1;
        """)
        self.assertEqual(result.status, "SAFE")


if __name__ == "__main__":
    unittest.main()
