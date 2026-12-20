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
from pos.schemes.nested import NestedScheme, Witness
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
        self.name = (f"nested-hellman(inner L={inner_chain_length} t={self.inner_tables} m={self.inner_chains}, "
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
        self.reach_count = len({self._g(x, buckets[pi(outputs[x], n_bits)][0]) for x in range(N) if pi(outputs[x], n_bits) in buckets})
        self.answerable_set, self.answerable_count = answerable, len(answerable)
        self.honest_storage_bits = len(answerable) * 3 * n_bits

        rng = random.Random(params.seed ^ 0x7AB1E) # pseudorandom salts for the tables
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
        # exact set of labels this prover's F can produce (inner failures included)
        self.reachable_set = set()
        for x in range(N):
            partner = self._partner(x)
            if partner is not None: self.reachable_set.add(self.f.g(x, partner))
        self.reachable_count = len(self.reachable_set)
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


class RecursivePairedNestedHellmanProver(HellmanProver):
    """Multi-table Hellman applied at every Stage 4 level.

    Level 1 inverts f. Level l >= 2 inverts F_l(x) = hash_pair(l, x, anchor), where anchor comes from inverting level l-1 at pi(label_{l-1}(x)). 
    Every level has its own t_l salted tables of m_l chains of length L_l. The top level answers the challenge.
    """

    scheme: NestedScheme

    def __init__(self, scheme: NestedScheme, online_query_budget: Optional[int] = None,
                 chain_length: int = DEFAULT_CHAIN_LENGTH, inner_chain_length: int = DEFAULT_INNER_CHAIN_LENGTH,
                 lengths: Optional[list[int]] = None, tables: Optional[list[int]] = None,
                 chains: Optional[list[int]] = None) -> None:
        super().__init__(scheme, None, online_query_budget, chain_length)
        k, N = scheme.k, scheme.params.N
        # per-level parameters, index 0 = level 1; default: inner length below the top level
        self.lengths = lengths or [inner_chain_length] * (k - 1) + [chain_length]
        self.tables_per_level = tables or [default_tables(L) for L in self.lengths]
        self.chains_per_level = chains or [default_chains(N, L) for L in self.lengths]
        if not (len(self.lengths) == len(self.tables_per_level) == len(self.chains_per_level) == k):
            raise ValueError("per-level lists must have length k")
        if min(self.lengths + self.tables_per_level + self.chains_per_level) < 1:
            raise ValueError("lengths, tables and chains must be positive")
        self._limit: float = inf
        self.plots: list[list[HellmanPlot]] = []   # plots[l-1][i] = i-th salted table of level l
        self.salts: list[list[int]] = []
        self.covered: list[set[int]] = []
        self._cache: list[dict] = [{} for _ in range(k)]   # level-1 -> {x: (value, witness)}
        self._memo: dict[tuple[int, int], Optional[tuple[int, Witness]]] = {}
        self.name = "nested-hellman(" + ", ".join(f"L{l+1}: L={L} t={t} m={m}" for l, (L, t, m) in
            enumerate(zip(self.lengths, self.tables_per_level, self.chains_per_level))) + ")"

    # counted oracle access
    def _check_budget(self) -> None:
        if self.queries >= self._limit: raise _OutOfBudget

    def _hash_pair(self, level: int, x: int, partner: int) -> int:
        self._check_budget()
        return self.f.hash_pair(level, x, partner)

    # Hellman inversion: used by every level
    def _search(self, plot: HellmanPlot, length: int, step: Step, y: int) -> Optional[tuple[int, Witness]]:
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

    # unsalted level function: (value, witness). Deterministic once tables below 'level' are fixed.
    def _step(self, level: int, x: int) -> tuple[int, Optional[Witness]]:
        cache = self._cache[level - 1]
        if x in cache: return cache[x]
        if level == 1:
            self._check_budget()
            result = (self.f.f(x), x)
        else:
            label, left = self._step(level - 1, x)
            result = None
            if left is not None:
                found = self._invert(level - 1, pi(label, self.scheme.params.n_bits))
                if found is not None:
                    anchor, right = found
                    result = (self._hash_pair(level, x, anchor), (left, right))
            if result is None:  # keep chains traversable through anchors that lack a witness
                result = (self._hash_pair(level, x, x), None)
        cache[x] = result
        return result

    def _salted(self, level: int, x: int, salt: int) -> tuple[int, Optional[Witness]]:
        value, witness = self._step(level, x)
        return value ^ salt, witness

    # inversion of one level: try each salted table in turn
    def _invert(self, level: int, y: int) -> Optional[tuple[int, Witness]]:
        key = (level, y)
        if key in self._memo: return self._memo[key]
        found = None
        for salt, plot in zip(self.salts[level - 1], self.plots[level - 1]):
            found = self._search(plot, self.lengths[level - 1], lambda x, s=salt: self._salted(level, x, s), y ^ salt)
            if found is not None: break
        self._memo[key] = found
        return found

    def setup(self) -> None:
        params = self.scheme.params
        N, entry_bits = params.N, 2 * params.n_bits
        self._limit = inf
        self._memo = {}
        self._cache = [{} for _ in range(self.scheme.k)]
        honest_plot = self.scheme.build_plot(self.f)
        self.answerable_count = len(honest_plot)
        self.honest_storage_bits = honest_plot.storage_bits()
        del honest_plot

        rng = random.Random(params.seed ^ 0x7AB1E)
        self.plots, self.salts, self.covered = [], [], []
        for level in range(1, self.scheme.k + 1):   # lower levels must be final before level l is built
            salts = make_salts(rng, N, self.tables_per_level[level - 1])
            covered: set[int] = set()

            def forward(x: int, salt: int, level=level) -> tuple[int, Optional[int]]:
                value, witness = self._step(level, x)
                return value ^ salt, (value if witness is not None else None)

            plots = [build_plot(rng, N, self.chains_per_level[level - 1], self.lengths[level - 1], entry_bits, forward, s, covered) for s in salts]
            self.salts.append(salts); self.plots.append(plots); self.covered.append(covered)

        self.plot = self.plots[-1][0]
        self.coverage = len(self.covered[-1]) / self.answerable_count if self.answerable_count else 1.0
        self._memo = {}
        self._cache = [{} for _ in range(self.scheme.k)]   # online queries must be paid for

    def answer(self, y: int) -> Optional[Witness]:
        if not self.scheme.is_domain_element(y): return None
        self._limit = inf if self.online_query_budget is None else self.queries + self.online_query_budget
        self._memo = {}
        self._cache = [{} for _ in range(self.scheme.k)]
        try:
            found = self._invert(self.scheme.k, y)
            return None if found is None else found[1]
        except _OutOfBudget: return None
        finally:
            self._limit, self._memo = inf, {}
            self._cache = [{} for _ in range(self.scheme.k)]

    def storage_bits(self) -> int:
        return sum(p.storage_bits() for level in self.plots for p in level)

    def level_storage_bits(self, level: int) -> int:
        return sum(p.storage_bits() for p in self.plots[level - 1])