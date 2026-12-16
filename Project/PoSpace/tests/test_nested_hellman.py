"""Tests for the multi-table nested Hellman attack on the paired construction."""

import subprocess
import sys, os
import unittest

from pos import PoSParams, Verifier
from pos.functions import pi
from pos.provers.nested_hellman import PairedNestedHellmanProver
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.session import build_prover


def paired_scheme(n_bits: int = 7, seed: int = 1) -> PairedScheme:
    return PairedScheme(PoSParams(n_bits=n_bits, seed=seed, seed_g=seed + 1))


class TestNestedHellmanProver(unittest.TestCase):
    def setUp(self):
        self.scheme = paired_scheme()
        self.params = self.scheme.params
        self.verifier = Verifier(self.scheme)

    def test_requires_paired_scheme_and_valid_lengths(self):
        with self.assertRaises(ValueError):
            PairedNestedHellmanProver(SimpleScheme(self.params))
        for bad in (0, -1, True, 2.0):
            with self.assertRaises(ValueError):
                PairedNestedHellmanProver(self.scheme, inner_chain_length=bad)
            with self.assertRaises(ValueError):
                PairedNestedHellmanProver(self.scheme, chain_length=bad)

    def test_requires_positive_table_and_chain_counts(self):
        for kwargs in (dict(tables=0), dict(chains=0), dict(inner_tables=0), dict(inner_chains=0)):
            with self.assertRaises(ValueError):
                PairedNestedHellmanProver(self.scheme, **kwargs)

    def test_inner_table_partner_is_sound_but_not_always_complete(self):
        # Unlike the single-table construction, partial coverage means a partner may
        # exist without being found; but whatever IS found must be correct.
        prover = PairedNestedHellmanProver(self.scheme, inner_chain_length=3)
        prover.setup()
        reference = self.scheme.new_function()
        outputs = [reference.f(x) for x in range(self.params.N)]
        found_any = False
        for x in range(self.params.N):
            partner = prover._partner(x)
            if partner is not None:
                found_any = True
                self.assertIn(pi(outputs[x], self.params.n_bits), outputs)
                self.assertEqual(outputs[partner], pi(outputs[x], self.params.n_bits))
        self.assertTrue(found_any)

    def test_answers_are_always_valid_and_match_reported_coverage(self):
        for inner, outer in ((1, 1), (2, 4), (4, 8), (8, 2)):
            with self.subTest(inner=inner, outer=outer):
                prover = PairedNestedHellmanProver(
                    self.scheme, chain_length=outer, inner_chain_length=inner)
                prover.setup()
                answered = 0
                for y in range(self.params.N):
                    answer = prover.answer(y)
                    if answer is not None:
                        answered += 1
                        self.assertTrue(self.verifier.check_answer(y, answer))
                self.assertEqual(answered, round(prover.coverage * prover.answerable_count))
                self.assertLessEqual(prover.coverage, 1.0)

    def test_storage_is_inner_plus_outer_without_a_pair_catalogue(self):
        prover = PairedNestedHellmanProver(self.scheme, chain_length=4)
        prover.setup()
        self.assertEqual(prover.catalogue_storage_bits, 0)
        self.assertEqual(prover.storage_bits(), prover.inner_storage_bits + prover.outer_storage_bits)
        honest = build_prover(self.scheme, "honest")
        honest.setup()
        self.assertEqual(prover.honest_storage_bits, honest.storage_bits())

    def test_storage_grows_with_tables_and_chains(self):
        small = PairedNestedHellmanProver(self.scheme, chain_length=4, tables=1, chains=1,
                                          inner_tables=1, inner_chains=1)
        small.setup()
        large = PairedNestedHellmanProver(self.scheme, chain_length=4, tables=4, chains=4,
                                          inner_tables=4, inner_chains=4)
        large.setup()
        self.assertLess(small.storage_bits(), large.storage_bits())

    def test_beats_honest_storage_at_moderate_size(self):
        for seed in (1, 2, 3):
            scheme = paired_scheme(n_bits=10, seed=seed)
            prover = PairedNestedHellmanProver(scheme, chain_length=8, inner_chain_length=4)
            prover.setup()
            self.assertLess(prover.storage_bits(), prover.honest_storage_bits)

    def test_online_budget_is_respected_and_answers_stay_valid(self):
        prover = PairedNestedHellmanProver(self.scheme, chain_length=4)
        prover.setup()
        targets = [y for y in range(self.params.N) if prover.answer(y) is not None]
        self.assertTrue(targets)
        for budget in (0, 5, 40):
            capped = PairedNestedHellmanProver(self.scheme, online_query_budget=budget, chain_length=4)
            capped.setup()
            for y in targets[:15]:
                before = capped.queries
                answer = capped.answer(y)
                self.assertLessEqual(capped.queries - before, budget)
                if answer is not None:
                    self.assertTrue(self.verifier.check_answer(y, answer))
            if budget == 0:
                self.assertTrue(all(capped.answer(y) is None for y in targets))

    def test_answering_is_stateless(self):
        prover = PairedNestedHellmanProver(self.scheme, chain_length=4)
        prover.setup()
        y = next(y for y in range(self.params.N) if prover.answer(y) is not None)
        bits = prover.storage_bits()
        work = []
        for _ in range(2):
            before = prover.queries
            self.assertTrue(self.verifier.check_answer(y, prover.answer(y)))
            work.append(prover.queries - before)
        self.assertEqual(work[0], work[1])
        self.assertEqual(prover.storage_bits(), bits)

    def test_cli_runs_stage_3_and_rejects_other_stages(self):
        args = [sys.executable, "main.py", "--prover", "nestedhellman", "--n-bits", "6",
                "--challenges", "5", "--challenge-seed", "1"]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        run = subprocess.run([*args, "--stage", "3"], capture_output=True, text=True, env=env)
        self.assertIn(run.returncode, (0, 1), run.stdout + run.stderr)  # 0 = accepted, 1 = rejected; both are valid runs
        self.assertIn("inner chains:", run.stdout)
        self.assertIn("outer chains:", run.stdout)
        rejected = subprocess.run([*args, "--stage", "2"], capture_output=True, text=True, env=env)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("needs --stage 3", rejected.stderr)
        

if __name__ == "__main__":
    unittest.main()