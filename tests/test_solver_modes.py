"""Run the semantic regressions unchanged against both optimized backends."""

import test_extended_subset as extended
import test_verifier as baseline


class IncrementalVerifierTests(baseline.VerifierTests):
    solver_mode = "incremental"


class CachedVerifierTests(baseline.VerifierTests):
    solver_mode = "incremental-cache"


class IncrementalSubsetTests(extended.ExtendedSubsetTests):
    solver_mode = "incremental"


class CachedSubsetTests(extended.ExtendedSubsetTests):
    solver_mode = "incremental-cache"
