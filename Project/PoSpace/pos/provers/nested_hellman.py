"""Multi-table nested paired Hellman attack construction.

Nested version:
    - Two layers: inner and outer tables, each with their own salts, chains, and lengths.
    - The inner tables invert f, the outer tables invert F(x) = g(x, partner(x)) where the partner comes from an inner inversion.
    - Inner cost per outer step ~ L_in^2 and outer ~ L_out^2, so S^4 T ~ N^4 with L_in = L_out.
"""

import random
from math import ceil, inf
from typing import Callable, Optional

from pos.functions import pi
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH, HellmanPlot, HellmanProver
from pos.schemes.paired import PairedScheme

Step = Callable[[int], tuple[int, Optional[int]]]

DEFAULT_INNER_CHAIN_LENGTH = 4


class _OutOfBudget(Exception):
    """Raised inside an online search when the query budget is used up."""


def default_tables(length: int) -> int:
    """t ~ L tables, the classical choice."""
    return max(1, length)


def default_chains(N: int, length: int) -> int:
    """m ~ N / L^2 chains per table (m L^2 ~ N: a table covers ~ 1/L of the space before merges dominate)."""
    return max(1, ceil(N / (length * length)))


def make_salts(rng: random.Random, N: int, count: int) -> list[int]:
    """Distinct salts s_0 = 0, s_1, ...: table i iterates h(x) xor s_i."""
    return [0] + rng.sample(range(1, N), min(count - 1, N - 1)) if count > 1 else [0]


def build_plot(rng: random.Random, N: int, chains: int, length: int, entry_bits: int,
               forward: Callable[[int, int], tuple[int, Optional[int]]], salt: int,
               covered: set[int]) -> HellmanPlot:
    """m chains from distinct random starts. forward(x, salt) = (next state, covered value or None).
    The value covered by a step is added to 'covered' (it is exactly what the online search can invert)."""
    endpoints: dict[int, list[int]] = {}
    for start in rng.sample(range(N), min(chains, N)):
        x = start
        for _ in range(length):
            x, value = forward(x, salt)
            if value is not None: covered.add(value)
        endpoints.setdefault(x, []).append(start)
    return HellmanPlot(endpoints, entry_bits)


class PairedNestedHellmanProver(HellmanProver):
    """Classical nested Hellman on the paired construction (answer: (x, x') with f(x') = pi(f(x)), g(x, x') = y)."""

    scheme: PairedScheme

    def __init__(self, scheme: PairedScheme, online_query_budget: Optional[int] = None,
                 chain_length: int = DEFAULT_CHAIN_LENGTH, inner_chain_length: int = DEFAULT_INNER_CHAIN_LENGTH,
                 tables: Optional[int] = None, chains: Optional[int] = None,
                 inner_tables: Optional[int] = None, inner_chains: Optional[int] = None) -> None:
        if not isinstance(scheme, PairedScheme): raise ValueError("the nested Hellman prover requires the paired scheme")
        super().__init__(scheme, None, online_query_budget, chain_length)
        if type(inner_chain_length) is not int or inner_chain_length < 1: raise ValueError("inner_chain_length must be a positive integer")
        self.inner_chain_length = inner_chain_length
        self._limit: float = inf  # value of self.queries at which an online search stops

        N = scheme.params.N
        self.tables = default_tables(chain_length) if tables is None else tables
        self.chains = default_chains(N, chain_length) if chains is None else chains
        self.inner_tables = default_tables(inner_chain_length) if inner_tables is None else inner_tables
        self.inner_chains = default_chains(N, inner_chain_length) if inner_chains is None else inner_chains
        if min(self.tables, self.chains, self.inner_tables, self.inner_chains) < 1:
            raise ValueError("tables and chains must be positive")
        self.inner_plots: list[HellmanPlot] = []
        self.plots: list[HellmanPlot] = []
        self.inner_salts: list[int] = []
        self.salts: list[int] = []
        self.covered: set[int] = set()
        self._memo: dict[int, Optional[int]] = {}  # target -> partner (or None); per challenge online
        self.name = (f"nested-hellman-tables(inner L={inner_chain_length} t={self.inner_tables} m={self.inner_chains}, "
                     f"outer L={chain_length} t={self.tables} m={self.chains})")

    # counted oracle access
    def _f(self, x: int) -> int:
        if self.queries >= self._limit: raise _OutOfBudget
        return self.f.f(x)

    def _g(self, x: int, partner: int) -> int:
        if self.queries >= self._limit: raise _OutOfBudget
        return self.f.g(x, partner)

    # Hellman inversion: used by both layers
    def _search(self, plot: HellmanPlot, length: int, step: Step, y: int) -> Optional[tuple[int, int]]:
        """(x, witness) with step(x) = (y, witness), or None.
        Walk y forward until it reaches a stored endpoint, then replay the chains that end there."""
        endpoint = y
        for replay_steps in range(length, 0, -1):
            for start in plot.lookup(endpoint) or ():
                x = start
                for _ in range(replay_steps):
                    value, witness = step(x)
                    if value == y and witness is not None: return x, witness
                    x = value
            if replay_steps > 1: endpoint = step(endpoint)[0]
        return None

    # inner layer: partner by salted Hellman inversion of f
    def _partner(self, x: int) -> Optional[int]:
        """Some x' with f(x') = pi(f(x)), or None if no inner table finds one (deterministic given the tables)."""
        target = pi(self._f(x), self.scheme.params.n_bits)
        if target in self._memo: return self._memo[target]
        partner = None
        for salt, plot in zip(self.inner_salts, self.inner_plots):
            found = self._search(plot, self.inner_chain_length, lambda w, s=salt: (self._f(w) ^ s, w), target ^ salt)
            if found is not None:
                partner = found[0]
                break
        self._memo[target] = partner
        return partner

    def _setup_step(self, x: int, salt: int, cache: dict) -> tuple[int, Optional[int]]:
        """Outer chain step during setup: (F(x) xor salt, F(x) if x has a found partner else None)."""
        if x not in cache:
            partner = self._partner(x)
            cache[x] = (self._g(x, x if partner is None else partner), partner)
        value, partner = cache[x]
        return value ^ salt, (value if partner is not None else None)

    def setup(self) -> None:
        params = self.scheme.params
        n_bits, N = params.n_bits, params.N
        self._limit = inf
        self._memo = {}
        entry_bits = 2 * n_bits
        outputs = [self._f(x) for x in range(N)]
        buckets: dict[int, list[int]] = {}
        for x, output in enumerate(outputs): buckets.setdefault(output, []).append(x)
        answerable = {self._g(x, partner) for x in range(N) for partner in buckets.get(pi(outputs[x], n_bits), ())}
        self.answerable_set, self.answerable_count = answerable, len(answerable)
        self.honest_storage_bits = len(answerable) * 3 * n_bits

        rng = random.Random(params.seed ^ 0x7AB1E)
        self.inner_salts = make_salts(rng, N, self.inner_tables)
        scratch: set[int] = set()
        inner_forward = lambda x, salt: (outputs[x] ^ salt, None)
        self.inner_plots = [build_plot(rng, N, self.inner_chains, self.inner_chain_length, entry_bits, inner_forward, s, scratch) for s in self.inner_salts]
        self.salts = make_salts(rng, N, self.tables)
        self.covered, cache = set(), {}
        outer_forward = lambda x, salt: self._setup_step(x, salt, cache)
        self.plots = [build_plot(rng, N, self.chains, self.chain_length, entry_bits, outer_forward, s, self.covered) for s in self.salts]
        self.plot = self.plots[0]
        self.coverage = len(self.covered) / len(answerable) if answerable else 1.0
        self._memo = {}

    def answer(self, y: int) -> Optional[tuple[int, int]]:
        if not self.scheme.is_domain_element(y): return None
        self._limit = inf if self.online_query_budget is None else self.queries + self.online_query_budget
        self._memo = {}
        try:
            for salt, plot in zip(self.salts, self.plots):
                step = lambda x, s=salt: self._outer(x, s)
                found = self._search(plot, self.chain_length, step, y ^ salt)
                if found is not None: return found
            return None
        except _OutOfBudget: return None
        finally: self._limit, self._memo = inf, {}

    def _outer(self, x: int, salt: int) -> tuple[int, Optional[int]]:
        partner = self._partner(x)
        return self._g(x, x if partner is None else partner) ^ salt, partner

    def storage_bits(self) -> int:
        return self.inner_storage_bits + self.outer_storage_bits

    @property
    def inner_storage_bits(self) -> int:
        return sum(plot.storage_bits() for plot in self.inner_plots)

    @property
    def outer_storage_bits(self) -> int:
        return sum(plot.storage_bits() for plot in self.plots)