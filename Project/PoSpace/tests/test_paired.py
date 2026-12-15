"""Correctness tests for the paired construction."""

import hashlib
import random
import subprocess
import sys
import unittest

from pos import PoSParams, Verifier
from pos.functions import pi
from pos.provers.hellman import PairedHellmanProver
from pos.provers.time_storage import PairedTimeStorageProver
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.session import build_prover


class TestPaired(unittest.TestCase):
    def setUp(self):
        self.params = PoSParams(n_bits=5, seed=3, seed_g=7)
        self.scheme = PairedScheme(self.params)
        self.function = self.scheme.new_function()

    def test_involution_and_unchanged_f(self):
        simple = SimpleScheme(self.params).new_function()
        for value in range(self.params.N):
            complement = pi(value, self.params.n_bits)
            self.assertNotEqual(value, complement)
            self.assertEqual(pi(complement, self.params.n_bits), value)
            self.assertEqual(self.function.f(value), simple(value))

    def test_g_uses_ordered_fixed_width_inputs_and_its_own_key(self):
        function = PairedScheme(PoSParams(n_bits=9, seed_g=7)).new_function()
        for first, second in ((1, 258), (258, 1)):
            encoded = first.to_bytes(2, "big") + second.to_bytes(2, "big")
            digest = hashlib.blake2b(encoded, key=b"g" + (7).to_bytes(16, "big")).digest()
            self.assertEqual(function.g(first, second), int.from_bytes(digest[:2], "big") >> 7)

    def test_plot_matches_exhaustive_ordered_pair_reference(self):
        domain = range(self.params.N)
        forward = [self.function.f(value) for value in domain]
        mask = self.params.N - 1
        pairs = {(first, second) for first in domain for second in domain
                 if forward[first] ^ forward[second] == mask}
        outputs = {self.function.g(*pair) for pair in pairs}
        plot_function = self.scheme.new_function()
        plot = self.scheme.build_plot(plot_function)
        self.assertEqual(plot_function.f.calls, self.params.N)
        self.assertEqual(plot_function.g.calls, len(pairs))
        self.assertEqual(len(plot), len(outputs))
        verifier = Verifier(self.scheme)
        for challenge in domain:
            answer = plot.lookup(challenge)
            self.assertEqual(verifier.check(challenge, answer), challenge in outputs)
            if challenge not in outputs:
                self.assertIsNone(answer)

    def test_verifier_checks_both_conditions_and_samples_without_the_plot(self):
        rng = random.Random(42)
        verifier = Verifier(self.scheme, rng_seed=42)
        for _ in range(self.params.N):
            self.assertEqual(verifier.new_challenge(), rng.randrange(self.params.N))
        self.assertEqual(verifier.f.calls, 0)
        plot = self.scheme.build_plot(self.function)
        challenge = next(value for value in range(self.params.N) if plot.lookup(value) is not None)
        answer = plot.lookup(challenge)
        first, second = answer
        self.assertTrue(verifier.check(challenge, answer))
        self.assertFalse(verifier.check((challenge + 1) % self.params.N, answer))
        self.assertFalse(verifier.check(self.function.g(first, first), (first, first)))
        for invalid in ((True, second), (first, self.params.N), (first,), None):
            self.assertFalse(verifier.check(challenge, invalid))

    def test_recovery_obeys_combined_budget_and_does_not_cache(self):
        plot = self.scheme.build_plot(self.function)
        present = next(value for value in range(self.params.N) if plot.lookup(value) is not None)
        absent = next(value for value in range(self.params.N) if plot.lookup(value) is None)
        for fraction, budget, challenge, expected_work in ((1, 0, present, 0), (0, 0, present, 0),
                                                            (0, 10, absent, 10), (0, 40, absent, 40)):
            prover = PairedTimeStorageProver(self.scheme, fraction, online_query_budget=budget)
            prover.setup()
            before = prover.queries
            answer = prover.answer(challenge)
            self.assertEqual(prover.queries - before, expected_work)
            self.assertEqual(answer, plot.lookup(challenge) if fraction else None)

        prover = PairedTimeStorageProver(self.scheme, 0)
        prover.setup()
        verifier = Verifier(self.scheme)
        work = []
        for _ in range(2):
            before = prover.queries
            self.assertTrue(verifier.check(present, prover.answer(present)))
            work.append(prover.queries - before)
        self.assertEqual(len(prover.plot), 0)
        self.assertEqual(work[0], work[1])
        self.assertGreater(work[0], 0)

    def test_cli_requires_half_of_each_batch_rounded_up(self):
        args = [sys.executable, "main.py", "--stage", "3", "--n-bits", "5", "--seed-f", "3",
                "--seed-g", "7", "--challenges", "9", "--challenge-seed", "42",
                "--time-limit-ms", "1000"]
        pilot = subprocess.run(args, capture_output=True, text=True)
        plot = self.scheme.build_plot(self.function)
        rng = random.Random(42)
        valid = sum(plot.lookup(rng.randrange(self.params.N)) is not None for _ in range(9))
        self.assertEqual(pilot.returncode, int(valid < 5), pilot.stderr)
        self.assertIn("plot coverage:", pilot.stdout)
        self.assertIn("Response limit: 1000 ms per batch", pilot.stdout)
        self.assertEqual(pilot.stdout.count("Submission on time"), 1)
        self.assertIn(f"Valid answers: {valid}/9", pilot.stdout)
        self.assertIn("requires 5/9 correct", pilot.stdout)
        self.assertIn(f"Trials accepted: {int(valid >= 5)}/1", pilot.stdout)
        override = subprocess.run([*args, "--threshold", "4"], capture_output=True, text=True)
        self.assertEqual(override.returncode, 2, override.stderr)

    def test_nested_hellman_counts_both_tables_inside_the_storage_budget(self):
        prover = build_prover(self.scheme, "nestedhellman", 0.1, inner_chain_length=1)
        prover.setup()
        self.assertLessEqual(prover.storage_bits(), int(0.1 * prover.honest_storage_bits))

    def test_hellman_recovers_paired_outputs_and_counts_catalogue_storage(self):
        plot = self.scheme.build_plot(self.function)
        prover = PairedHellmanProver(self.scheme, chain_length=4)
        prover.setup()
        verifier = Verifier(self.scheme)
        for y in range(self.params.N):
            answer = prover.answer(y)
            self.assertEqual(answer is not None, plot.lookup(y) is not None)
            if answer is not None:
                self.assertTrue(verifier.check_answer(y, answer))
        self.assertEqual(prover.honest_storage_bits, plot.storage_bits())
        self.assertEqual(prover.catalogue_storage_bits, self.function.g.calls * 2 * self.params.n_bits)
        self.assertEqual(prover.storage_bits(), prover.plot.storage_bits() + prover.catalogue_storage_bits)

    def test_hellman_discards_catalogue_when_it_exceeds_budget(self):
        prover = PairedHellmanProver(self.scheme, fraction=0.25)
        prover.setup()
        self.assertGreater(prover.honest_storage_bits, 0)
        before = prover.queries
        self.assertEqual(prover.storage_bits(), 0)
        self.assertIsNone(prover.answer(0))
        self.assertEqual(prover.queries, before)

    def test_hellman_checks_original_output_when_reduction_collides(self):
        scheme = None
        for seed in range(10):
            candidate = PairedScheme(PoSParams(n_bits=3, seed=seed, seed_g=7))
            pairs = list(candidate.pair_outputs(candidate.new_function()))
            if 0 < len(pairs) < candidate.params.N:
                scheme = candidate
                break
        self.assertIsNotNone(scheme)
        prover = PairedHellmanProver(scheme, chain_length=2)
        prover.setup()
        self.assertEqual(prover._reduce(0), prover._reduce(len(pairs)))
        reachable = {y for y, _ in pairs}
        verifier = Verifier(scheme)
        for y in range(scheme.params.N):
            answer = prover.answer(y)
            self.assertEqual(answer is not None, y in reachable)
            if answer is not None:
                self.assertTrue(verifier.check_answer(y, answer))
