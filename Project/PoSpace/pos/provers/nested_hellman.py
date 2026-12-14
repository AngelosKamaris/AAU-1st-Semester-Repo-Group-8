"""Nested Hellman attack on the paired construction (stage 3).

PoSpace 3 asks for a pair (x, x') with f(x') = pi(f(x)) and g(x, x') = y, where pi flips every bit.  

The nested attack uses two Hellman tables:

  inner table: chains x -> f(x) -> f(f(x)) ... that invert f. 
        Given x it returns a partner x' with f(x') = pi(f(x)), so the prover can evaluate F(x) = g(x, x') without storing any list of pairs.
  outer table: chains x -> F(x) -> F(F(x)) ... that invert F, i.e. answer the challenge. 
        Every outer step costs one inner inversion and one g query.
"""


import random
from math import inf
from typing import Callable, Optional

from pos.functions import pi
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH, HellmanPlot, HellmanProver
from pos.schemes.paired import PairedScheme

DEFAULT_INNER_CHAIN_LENGTH = 4


class _OutOfBudget(Exception):
    """Raised inside an online search when the query budget is used up."""

# A step maps a state to (next state, witness). The witness is None when x has no partner
#   Inner: step(w) = (f(w), w).  --> The witness is w, which is the preimage we want.
#   Outer: step(x) = (F(x), x'). --> The witness is the partner x'.
Step = Callable[[int], tuple[int, Optional[int]]]


class PairedNestedHellmanProver(HellmanProver):
    scheme: PairedScheme

    def __init__(self, scheme: PairedScheme, fraction: Optional[float] = None, online_query_budget: Optional[int] = None, 
                 chain_length: int = DEFAULT_CHAIN_LENGTH, inner_chain_length: int = DEFAULT_INNER_CHAIN_LENGTH) -> None:
        
        if not isinstance(scheme, PairedScheme): raise ValueError("the nested Hellman prover requires the paired scheme")
        super().__init__(scheme, fraction, online_query_budget, chain_length)
        if type(inner_chain_length) is not int or inner_chain_length < 1: raise ValueError("inner_chain_length must be a positive integer")
        self.inner_chain_length = inner_chain_length
        self._limit: float = inf  # value of self.queries at which an online search stops
        storage = "unrestricted" if fraction is None else f"{fraction:.0%} storage"
        self.name = f"nested-hellman({storage}, chains {inner_chain_length}/{chain_length})"

    # counted oracle access
    def _f(self, x: int) -> int:
        if self.queries >= self._limit: raise _OutOfBudget
        return self.f.f(x)

    def _g(self, x: int, partner: int) -> int:
        if self.queries >= self._limit: raise _OutOfBudget
        return self.f.g(x, partner)

    # Hellman inversion: used by two layers
    def _search(self, plot: HellmanPlot, length: int, step: Step, y: int) -> Optional[tuple[int, int]]:
        """Hellman inversion of 'step': (x, witness) with step(x) = (y, witness), or None.
        Walk y forward until it reaches a stored endpoint, then replay the chains that end there.
        """
        endpoint = y
        for replay_steps in range(length, 0, -1):
            for start in plot.lookup(endpoint) or (): # check every chain that ends at this endpoint
                x = start
                for _ in range(replay_steps): # replay_steps = length - steps already taken to reach this endpoint
                    value, witness = step(x)
                    if value == y and witness is not None: return x, witness
                    x = value
            if replay_steps > 1: endpoint = step(endpoint)[0] # advance the walk one step
        return None

    def _inner_step(self, x: int) -> tuple[int, Optional[int]]:
        """Inner layer's function: (f(x), x). The witness is the preimage we want."""
        return self._f(x), x

    def _partner(self, x: int) -> Optional[int]:
        """Inner layer: some x' with f(x') = pi(f(x)), or None if there is none."""
        target = pi(self._f(x), self.scheme.params.n_bits) # t = pi(f(x))
        found = self._search(self.inner, self.inner_chain_length, self._inner_step, target)
        # found[0] is the preimage w with f(w) = t, so partner(x) = w
        return None if found is None else found[0]

    def _step(self, x: int) -> tuple[int, Optional[int]]:
        """Outer layer's function F: (g(x, partner), partner), or (g(x, x), None)."""
        partner = self._partner(x)
        return self._g(x, x if partner is None else partner), partner

    # initialization
    def setup(self) -> None:
        params = self.scheme.params
        n_bits, N = params.n_bits, params.N
        self._limit = inf
        entry_bits = 2 * n_bits

        # One pass over f: outputs[x] = f(x); buckets[v] = all x with f(x) = v
        outputs = [self._f(x) for x in range(N)]
        buckets: dict[int, list[int]] = {}
        for x, output in enumerate(outputs): buckets.setdefault(output, []).append(x)
        # The inner table: invert pi(f(x)) for every x that has a partner.
        # The set of t values the inner table must be able to invert
        targets = {output for output in buckets if pi(output, n_bits) in buckets}

        # The outer table should answer every y in 'answerable':
        # set of challenges y with a valid answer (x, x') with f(x') = pi(f(x)) and g(x, x') = y
        answerable = {self._g(x, partner) for x in range(N) for partner in buckets.get(pi(outputs[x], n_bits), ())}
        self.honest_storage_bits = len(answerable) * 3 * n_bits
        self.answerable_count = len(answerable)

        if self.fraction == 0:
            self.inner = self.plot = HellmanPlot({}, entry_bits)
            self.coverage = 0.0 if answerable else 1.0
            return

        rng = random.Random(params.seed)
        # inner chains: every step counts as coverage, but only values in 'targets' reduce the uncovered set
        self.inner, _ = self._build_table(
            targets, lambda x: (outputs[x], True), rng.sample(range(N), N),
            self.inner_chain_length, max_chains=N,
        )

        # max_chains: storage budget left for the outer table
        if self.fraction is None: max_chains = N
        else:
            left = int(self.fraction * self.honest_storage_bits) - self.inner.storage_bits()
            max_chains = max(0, left // entry_bits)
        if max_chains:
            # Evaluating F once per input lets the build walk chains without repeating inner inversions. 
            # The values are the ones the online search computes, because the inner table is already fixed.
            steps = [self._step(x) for x in range(N)]
            # build the outer chains: a value counts only if it came from a real partner
            self.plot, uncovered = self._build_table(
                answerable, lambda x: (steps[x][0], steps[x][1] is not None),
                rng.sample(range(N), N), self.chain_length, max_chains,
            )
        else: self.plot, uncovered = HellmanPlot({}, entry_bits), set(answerable)
        # coverage = share of answerable challenges that lie on a stored outer chain
        self.coverage = 1 - len(uncovered) / len(answerable) if answerable else 1.0

    def _build_table(self, targets: set[int], forward: Callable[[int], tuple[int, bool]], starts: list[int], length: int, max_chains: int) -> tuple[HellmanPlot, set[int]]:
        """Store chains that add coverage until 'targets' is fully covered or 'max_chains' is reached.
        forward(x) returns (next state, whether that value counts as coverage).
        """
        uncovered = set(targets)
        endpoints: dict[int, list[int]] = {}
        stored = 0
        for start in starts: # starts: shuffled list of N arbitrary values
            if stored >= max_chains or not uncovered: break
            before = len(uncovered)
            x = start
            for _ in range(length):
                x, counts = forward(x)
                if counts: uncovered.discard(x)
            if len(uncovered) == before: continue  # adds nothing new (not worth storing)
            endpoints.setdefault(x, []).append(start) # stores (x_0, x_{length}), keyed by x_{length}
            stored += 1
        return HellmanPlot(endpoints, entry_bits=2 * self.scheme.params.n_bits), uncovered

    # online: one challenge at a time
    def answer(self, y: int) -> Optional[tuple[int, int]]:
        """Return (x, x') with f(x') = pi(f(x)) and g(x, x') = y, or None if not found."""
        if not self.scheme.is_domain_element(y) or not self.plot: return None
        self._limit = inf if self.online_query_budget is None else self.queries + self.online_query_budget
        # invert F at y using the outer table
        # every evaluation of F (each _step call) runs an inner search over the inner table
        try: return self._search(self.plot, self.chain_length, self._step, y)
        except _OutOfBudget: return None
        finally: self._limit = inf

    # reporting
    def storage_bits(self) -> int: # each chain costs 2n bits
        return self.inner.storage_bits() + self.plot.storage_bits()

    @property
    def inner_storage_bits(self) -> int:
        return self.inner.storage_bits()

    @property
    def outer_storage_bits(self) -> int:
        return self.plot.storage_bits()