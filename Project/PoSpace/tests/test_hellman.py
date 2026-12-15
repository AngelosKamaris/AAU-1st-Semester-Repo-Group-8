import unittest

from pos import PoSParams, Verifier
from pos.provers.hellman import HellmanPlot, HellmanProver
from pos.schemes.simple import SimpleScheme


class CollisionFunction:
    def __init__(self):
        self.calls = 0

    def __call__(self, x):
        self.calls += 1
        return (2, 3, 4, 4, 4, 4, 4, 4)[x]


class TestHellman(unittest.TestCase):
    def setUp(self):
        self.scheme = SimpleScheme(PoSParams(n_bits=3))

    def test_replays_all_starts_for_a_shared_endpoint(self):
        prover = HellmanProver(self.scheme, 1, chain_length=2)
        prover.f = CollisionFunction()
        prover.plot = HellmanPlot({4: [0, 1]}, entry_bits=6)

        self.assertEqual(prover.answer(3), 1)
        self.assertEqual(prover.queries, 3)
        self.assertIsNone(prover.answer(5))
        self.assertEqual(prover.answer(4), 2)
        self.assertEqual(prover.storage_bits(), 12)

    def test_budget_counts_endpoint_search_and_chain_replay(self):
        prover = HellmanProver(self.scheme, 1, online_query_budget=2, chain_length=2)
        prover.f = CollisionFunction()
        prover.plot = HellmanPlot({4: [0, 1]}, entry_bits=6)

        self.assertIsNone(prover.answer(3))
        self.assertEqual(prover.queries, 2)

    def test_setup_finds_only_valid_preimages(self):
        prover = HellmanProver(self.scheme, 1, chain_length=2)
        prover.setup()
        verifier = Verifier(self.scheme)
        answers = prover.answer_batch(tuple(range(self.scheme.params.N)))

        self.assertTrue(any(answer is not None for answer in answers))
        for y, answer in enumerate(answers):
            if answer is not None:
                self.assertTrue(verifier.check_answer(y, answer))

    def test_setup_keeps_whole_chains_within_storage_budget(self):
        prover = HellmanProver(self.scheme, .5, chain_length=1)
        prover.f = CollisionFunction()
        prover.setup()

        self.assertEqual(prover.honest_storage_bits, 18)
        self.assertEqual(prover.storage_bits(), 6)

    def test_automatic_storage_covers_all_challenges(self):
        verifier = Verifier(self.scheme)
        challenges = {verifier.f(x) for x in range(self.scheme.params.N)}
        for chain_length in (1, 2, 8):
            with self.subTest(chain_length=chain_length):
                prover = HellmanProver(self.scheme, chain_length=chain_length)
                prover.setup()
                self.assertEqual(prover.honest_storage_bits, len(challenges) * 6)
                if chain_length == 1:
                    self.assertEqual(prover.storage_bits(), prover.honest_storage_bits)
                for y in challenges:
                    self.assertTrue(verifier.check_answer(y, prover.answer(y)))
