"""A single-table Hellman prover for the simple proof of space."""

import random
from math import inf

from pos.plot import Plot
from pos.provers.base import Prover
from pos.schemes.simple import SimpleScheme

DEFAULT_CHAIN_LENGTH = 8


class HellmanPlot(Plot):
    """Index chains by endpoint and account for every stored start/end pair."""

    def __init__(self, endpoints: dict[int, list[int]], entry_bits: int) -> None:
        super().__init__(endpoints, entry_bits)
        self.chain_count = sum(len(starts) for starts in endpoints.values())

    def __len__(self) -> int:
        return self.chain_count

    def storage_bits(self) -> int:
        return len(self) * self.entry_bits


class HellmanProver(Prover):
    def __init__(
        self, scheme: SimpleScheme, fraction: float | None = None, online_query_budget: int | None = None,
        chain_length: int = DEFAULT_CHAIN_LENGTH,
    ) -> None:
        super().__init__(scheme)
        if fraction is not None and not 0 <= fraction <= 1:
            raise ValueError("fraction must be between 0 and 1")
        if type(chain_length) is not int or chain_length < 1:
            raise ValueError("chain_length must be a positive integer")
        if online_query_budget is not None and (
            type(online_query_budget) is not int or online_query_budget < 0
        ):
            raise ValueError("online_query_budget must be a non-negative integer")
        self.fraction = fraction
        self.chain_length = chain_length
        self.online_query_budget = online_query_budget
        storage = "full coverage" if fraction is None else f"{fraction:.0%} storage"
        self.name = f"hellman({storage}, chain length {chain_length})"

    def setup(self) -> None:
        params = self.scheme.params
        outputs = {self.f(x) for x in range(params.N)} if self.fraction != 0 else set()
        self.honest_storage_bits = len(outputs) * 2 * params.n_bits
        if self.fraction is None:
            uncovered = outputs
            start_count = params.N
        else:
            uncovered = None
            start_count = round(self.fraction * len(outputs))
        starts = random.Random(params.seed).sample(range(params.N), start_count)
        endpoints: dict[int, list[int]] = {}
        for start in starts:
            before = len(uncovered) if uncovered is not None else 0
            endpoint = start
            for _ in range(self.chain_length):
                endpoint = self.f(endpoint)
                if uncovered is not None:
                    uncovered.discard(endpoint)
            if uncovered is not None and len(uncovered) == before:
                continue
            endpoints.setdefault(endpoint, []).append(start)
            if uncovered is not None and not uncovered:
                break
        self.plot = HellmanPlot(endpoints, entry_bits=2 * params.n_bits)

    def answer(self, y: int) -> int | None:
        if not self.scheme.is_domain_element(y) or not self.plot:
            return None
        limit = inf if self.online_query_budget is None else self.queries + self.online_query_budget
        endpoint = y
        for replay_steps in range(self.chain_length, 0, -1):
            for start in self.plot.lookup(endpoint) or ():
                x = start
                for _ in range(replay_steps):
                    if self.queries >= limit:
                        return None
                    output = self.f(x)
                    if output == y:
                        return x
                    x = output
            if replay_steps == 1 or self.queries >= limit:
                break
            endpoint = self.f(endpoint)
        return None

    def storage_bits(self) -> int:
        return self.plot.storage_bits()
