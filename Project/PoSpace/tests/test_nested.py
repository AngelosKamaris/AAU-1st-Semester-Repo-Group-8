"""Verify the nested plot against exhaustive enumeration on tiny domains."""

import random
import unittest

from pos import PoSParams, Verifier
from pos.schemes.nested import NestedScheme
from pos.schemes.paired import PairedScheme
from pos.session import build_prover


class TestNested(unittest.TestCase):
    def test_plot_matches_exhaustive_joins(self):
        reached_level_four = False
        for seed in range(1, 5):
            params = PoSParams(n_bits=3, seed=seed, seed_g=seed + 1)
            scheme = NestedScheme(params)
            hashes = scheme.new_function()
            records = {(hashes.f(x), x) for x in range(params.N)}
            for k in range(1, 5):
                if k > 1:
                    records = {
                        (hashes.hash_pair(k, left, right), left)
                        for label, left in records
                        for partner_label, right in records
                        if left != right and label ^ partner_label == params.N - 1
                    }
                with self.subTest(seed=seed, k=k):
                    scheme = NestedScheme(params, k)
                    verifier = Verifier(scheme)
                    plot = scheme.build_plot(scheme.new_function())
                    reachable = {label for label, _ in records}
                    self.assertEqual(len(plot), len(reachable))
                    self.assertEqual(plot.storage_bits(), len(reachable) * (1 + 2 ** (k - 1)) * params.n_bits)
                    for y in range(params.N):
                        answer = plot.lookup(y)
                        self.assertEqual(verifier.check_answer(y, answer), y in reachable)
                    reached_level_four |= k == 4 and bool(reachable)
        self.assertTrue(reached_level_four)

    def test_level_two_reuses_stage_three_outputs(self):
        params = PoSParams(n_bits=5, seed=3, seed_g=7)
        existing, nested = PairedScheme(params), NestedScheme(params, k=2)
        existing_plot = existing.build_plot(existing.new_function())
        nested_plot = nested.build_plot(nested.new_function())
        for y in range(params.N):
            self.assertEqual(nested_plot.lookup(y), existing_plot.lookup(y))

    def test_witness_shape_join_and_challenge(self):
        scheme = NestedScheme(PoSParams(n_bits=5), k=3)
        verifier = Verifier(scheme)
        plot = scheme.build_plot(scheme.new_function())
        challenge = next(y for y in range(scheme.params.N) if plot.lookup(y) is not None)
        left, right = plot.lookup(challenge)
        self.assertTrue(verifier.check_answer(challenge, (left, right)))
        self.assertEqual(verifier.f.calls, 7)
        self.assertFalse(verifier.check_answer((challenge + 1) % scheme.params.N, (left, right)))
        for answer in ((left, left), ((left[0], left[0]), right), ((True, left[1]), right),
                       ((scheme.params.N, left[1]), right), (left,), [left, right], None):
            self.assertFalse(verifier.check_answer(challenge, answer))

    def test_sampling_and_partial_storage(self):
        scheme = NestedScheme(PoSParams(n_bits=5), k=4)
        verifier = Verifier(scheme, rng_seed=42)
        rng = random.Random(42)
        for _ in range(10):
            self.assertEqual(verifier.new_challenge(), rng.randrange(scheme.params.N))
        self.assertEqual(verifier.f.calls, 0)
        honest = build_prover(scheme, "honest")
        partial = build_prover(scheme, "partial", fraction=0.5)
        honest.setup()
        partial.setup()
        self.assertEqual(len(partial.plot), round(len(honest.plot) / 2))
        for y in range(scheme.params.N):
            if partial.answer(y) is not None:
                self.assertEqual(partial.answer(y), honest.answer(y))

    def test_time_storage_rebuilds_on_a_miss_within_budget(self):
        scheme = NestedScheme(PoSParams(n_bits=5), k=4)
        plot = scheme.build_plot(scheme.new_function())
        y = next(y for y in range(scheme.params.N) if plot.lookup(y) is not None)
        pair_functions = scheme.new_function()
        list(scheme.paired.pair_outputs(pair_functions))
        for budget in (0, 1, pair_functions.calls + 1, None):
            prover = build_prover(scheme, "timestorage", 0, budget)
            prover.setup()
            before = prover.queries
            answer = prover.answer(y)
            if budget is None:
                self.assertEqual(answer, plot.lookup(y))
            else:
                self.assertIsNone(answer)
                self.assertLessEqual(prover.queries - before, budget)
            self.assertEqual(prover.storage_bits(), 0)

    def test_hellman_matches_honest_coverage_and_counts_retained_witnesses(self):
        for k in (1, 2, 3, 4):
            with self.subTest(k=k):
                scheme = NestedScheme(PoSParams(n_bits=5), k)
                plot = scheme.build_plot(scheme.new_function())
                verifier = Verifier(scheme)
                prover = build_prover(scheme, "hellman", chain_length=4)
                prover.setup()
                for y in range(scheme.params.N):
                    self.assertEqual(verifier.check_answer(y, prover.answer(y)), plot.lookup(y) is not None)
                self.assertEqual(prover.catalogue_storage_bits, len(prover.witnesses) * scheme.witness_bits)
                self.assertEqual(prover.storage_bits(), prover.catalogue_storage_bits + prover.plot.storage_bits())

                limited = build_prover(scheme, "hellman", 0.25, chain_length=4)
                limited.setup()
                self.assertLessEqual(limited.storage_bits(), int(0.25 * plot.storage_bits()))

    def test_recursive_nested_hellman_returns_valid_witnesses_at_each_depth(self):
        for k in (1, 2, 3, 4):
            with self.subTest(k=k):
                scheme = NestedScheme(PoSParams(n_bits=6), k)
                verifier = Verifier(scheme)
                honest = scheme.build_plot(scheme.new_function())
                prover = build_prover(scheme, "nestedhellman", chain_length=4, inner_chain_length=2)
                prover.setup()
                answers = {y: prover.answer(y) for y in range(scheme.params.N)}
                recovered = {y for y, answer in answers.items() if answer is not None}
                self.assertTrue(recovered)
                for y in recovered:
                    self.assertTrue(verifier.check_answer(y, answers[y]))
                self.assertEqual(prover.coverage, len(recovered) / len(honest))
                self.assertEqual(prover.honest_storage_bits, honest.storage_bits())
                self.assertEqual(prover.storage_bits(), sum(table.storage_bits() for table in prover.tables))
                self.assertIsNone(prover.answer(-1))

    def test_recursive_nested_hellman_respects_storage_and_per_challenge_query_caps(self):
        scheme = NestedScheme(PoSParams(n_bits=5), k=4)
        for share in (0, 0.25, 0.5):
            prover = build_prover(scheme, "nestedhellman", share)
            prover.setup()
            self.assertLessEqual(prover.storage_bits(), int(share * prover.honest_storage_bits))

        for budget in (0, 7):
            prover = build_prover(scheme, "nestedhellman", online_query_budget=budget)
            prover.setup()
            self.assertTrue(prover.plot)
            for y in (0, 1, 2):
                calls = prover.queries
                answer = prover.answer(y)
                self.assertLessEqual(prover.queries - calls, budget)
                if budget == 0:
                    self.assertIsNone(answer)
