"""Check solver restoration, cache identity, and concrete witness validity."""

import unittest
from unittest.mock import patch

import z3

from verc import verify
from verc.smt.solver import QuerySolver, SOLVER_MODES


class SolverTests(unittest.TestCase):
    def assert_model_satisfies(self, result, constraints, condition):
        self.assertIsNotNone(result.model)
        for formula in (*constraints, condition):
            self.assertTrue(z3.is_true(result.model.eval(formula, model_completion=True)))

    def test_branch_restoration_and_models_match_fresh_solver(self):
        x, y = z3.Ints("x y")
        root = (x >= -10, x <= 10)
        paths = [root, (*root, x < 0), (*root, x < 0, y == x),
                 (*root, x >= 0), (), (y == 7,), root]
        conditions = [x == -3, x == 3, y == x + 1, x > 20]
        for mode in SOLVER_MODES[1:]:
            solver = QuerySolver(1000, mode)
            fresh = QuerySolver(1000)
            for path in paths * 2:
                for condition in conditions:
                    with self.subTest(mode=mode, path=path, condition=condition):
                        expected = fresh.check(path, condition, witness=True)
                        actual = solver.check(path, condition, witness=True)
                        self.assertEqual(actual.status, expected.status)
                        if actual.status == z3.sat:
                            self.assert_model_satisfies(actual, path, condition)

    def test_sat_cache_upgrades_feasibility_to_witness(self):
        x = z3.Int("x")
        path, condition = (x >= 0,), x == 3
        solver = QuerySolver(1000, "incremental-cache")
        self.assertIsNone(solver.check(path, condition).model)
        self.assertEqual(solver.check(path, condition).status, z3.sat)
        self.assertEqual((solver.calls, solver.cache_hits), (1, 1))
        result = solver.check(path, condition, witness=True)
        self.assert_model_satisfies(result, path, condition)
        self.assertEqual((solver.calls, solver.cache_hits), (2, 1))
        # The cached model remains valid after the solver visits another path.
        solver.check((x < 0,), x == -2, witness=True)
        result = solver.check(path, condition, witness=True)
        self.assert_model_satisfies(result, path, condition)
        self.assertEqual((solver.calls, solver.cache_hits), (3, 2))

    def test_unsat_cache_and_hit_between_branch_changes(self):
        x = z3.Int("x")
        solver = QuerySolver(1000, "incremental-cache")
        for path in [(x == 1,), (x == 2,), (x == 1,), (x == 3,)]:
            self.assertEqual(solver.check(path, x == 0, witness=True).status, z3.unsat)
        self.assertEqual((solver.calls, solver.cache_hits), (3, 1))
        result = solver.check((x == 1,), x == 1, witness=True)
        self.assert_model_satisfies(result, (x == 1,), x == 1)

    def test_cache_distinguishes_memory_updates(self):
        i, j, value = z3.Ints("i j value")
        array = z3.K(z3.IntSort(), z3.IntVal(0))
        before = z3.Store(array, i, value)
        after = z3.Store(before, j, value + 1)
        path = (i == j,)
        solver = QuerySolver(1000, "incremental-cache")
        self.assertEqual(solver.check(path, z3.Select(before, j) != value).status, z3.unsat)
        condition = z3.Select(after, i) != value
        result = solver.check(path, condition, witness=True)
        self.assertEqual(result.status, z3.sat)
        self.assert_model_satisfies(result, path, condition)
        self.assertEqual(solver.cache_hits, 0)

    def test_cache_distinguishes_same_spelling_with_different_sorts(self):
        solver = QuerySolver(1000, "incremental-cache")
        integer, real = z3.Int("x"), z3.Real("x")
        for symbol, expected in [(integer, z3.unsat), (real, z3.sat)]:
            result = solver.check((symbol > 0,), symbol < 1, witness=True)
            self.assertEqual(result.status, expected)
        self.assertEqual(solver.cache_hits, 0)

    def test_unknown_is_retried_and_query_scope_is_removed(self):
        x = z3.Int("x")
        for mode in SOLVER_MODES:
            with self.subTest(mode=mode), patch("verc.smt.solver.z3.Solver") as factory:
                backend = factory.return_value
                backend.check.side_effect = [z3.unknown, z3.unsat]
                backend.reason_unknown.return_value = "test timeout"
                solver = QuerySolver(1000, mode)
                first = solver.check((x > 0,), x < 0)
                self.assertEqual(first.status, z3.unknown)
                self.assertEqual(first.reason_unknown, "test timeout")
                self.assertEqual(solver.check((x > 0,), x < 0).status, z3.unsat)
                self.assertEqual((solver.calls, solver.cache_hits), (2, 0))
                if mode != "baseline":
                    self.assertEqual(backend.pop.call_count, 2)

    def test_counterexample_inputs_replay_across_modes(self):
        source = """int entry(int i) {
            if (i < 0 || i > 4) return 0;
            int a[4] = {0};
            a[i] = 7;
            return 0;
        }"""
        for mode in SOLVER_MODES:
            result = verify(source, entry="entry", solver_mode=mode)
            self.assertEqual(result.violation.kind, "out-of-bounds")
            self.assertEqual(result.violation.inputs, {"i": 4})
            concrete = source + "\nint main(void) { return entry(4); }"
            self.assertEqual(verify(concrete, solver_mode=mode).violation.kind, "out-of-bounds")

    def test_cache_hits_reduce_actual_solver_calls(self):
        source = """int entry(int i) {
            if (i < 0 || i > 3) return 0;
            int a[4] = {0};
            for (int n = 0; n < 4; n++) a[i] = n;
            return a[i];
        }"""
        incremental = verify(source, entry="entry", solver_mode="incremental")
        cached = verify(source, entry="entry", solver_mode="incremental-cache")
        self.assertEqual(cached.status, "SAFE")
        self.assertGreater(cached.cache_hits, 0)
        self.assertLess(cached.solver_calls, incremental.solver_calls)

    def test_invalid_mode_rejected_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "unknown solver mode"):
            verify("not C", solver_mode="typo")


if __name__ == "__main__":
    unittest.main()
