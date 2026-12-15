"""Single-table Hellman provers for the simple and paired schemes."""

import random
from math import inf
from typing import Any

from pos.plot import Plot
from pos.provers.base import Prover
from pos.schemes.base import Scheme
from pos.schemes.nested import NestedScheme, Witness
from pos.schemes.paired import PairedScheme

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
        self, scheme: Scheme, fraction: float | None = None, online_query_budget: int | None = None,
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
        states, outputs, honest_entry_bits = self._chain_domain()
        self.honest_storage_bits = len(outputs) * honest_entry_bits
        entry_bits = 2 * max(1, (len(states) - 1).bit_length())
        if self.fraction is None:
            uncovered = outputs
            start_count = len(states)
        else:
            uncovered = None
            available = int(self.fraction * self.honest_storage_bits) - self.catalogue_storage_bits
            start_count = max(0, available // entry_bits)
        starts = random.Random(self.scheme.params.seed).sample(states, min(start_count, len(states)))
        endpoints: dict[int, list[int]] = {}
        for start in starts:
            before = len(uncovered) if uncovered is not None else 0
            endpoint = start
            for _ in range(self.chain_length):
                output = self._hash_state(endpoint)
                endpoint = self._reduce(output)
                if uncovered is not None:
                    uncovered.discard(output)
            if uncovered is not None and len(uncovered) == before:
                continue
            endpoints.setdefault(endpoint, []).append(start)
            if uncovered is not None and not uncovered:
                break
        self.plot = HellmanPlot(endpoints, entry_bits=entry_bits)

    def _chain_domain(self) -> tuple[range, set[int], int]:
        params = self.scheme.params
        states = range(params.N)
        outputs = {self.f(x) for x in states} if self.fraction != 0 else set()
        return states, outputs, 2 * params.n_bits

    @property
    def catalogue_storage_bits(self) -> int:
        return 0

    def _hash_state(self, state: int) -> int:
        return self.f(state)

    def _reduce(self, output: int) -> int:
        return output

    def _preimage(self, state: int) -> Any:
        return state

    def answer(self, y: int) -> Any:
        if not self.scheme.is_domain_element(y) or not self.plot:
            return None
        limit = inf if self.online_query_budget is None else self.queries + self.online_query_budget
        endpoint = self._reduce(y)
        for replay_steps in range(self.chain_length, 0, -1):
            for start in self.plot.lookup(endpoint) or ():
                x = start
                for _ in range(replay_steps):
                    if self.queries >= limit:
                        return None
                    output = self._hash_state(x)
                    if output == y:
                        return self._preimage(x)
                    x = self._reduce(output)
            if replay_steps == 1 or self.queries >= limit:
                break
            endpoint = self._reduce(self._hash_state(endpoint))
        return None

    def storage_bits(self) -> int:
        return self.plot.storage_bits() + self.catalogue_storage_bits


class PairedHellmanProver(HellmanProver):
    """Reduce g outputs to indices in a retained catalogue of valid pairs."""

    scheme: PairedScheme

    def setup(self) -> None:
        super().setup()
        if not self.plot:
            self.pairs = []

    def _chain_domain(self) -> tuple[range, set[int], int]:
        self.pairs: list[tuple[int, int]] = []
        outputs = set()
        if self.fraction != 0:
            for output, pair in self.scheme.pair_outputs(self.f):
                self.pairs.append(pair)
                outputs.add(output)
        return range(len(self.pairs)), outputs, 3 * self.scheme.params.n_bits

    @property
    def catalogue_storage_bits(self) -> int:
        return len(self.pairs) * 2 * self.scheme.params.n_bits

    def _hash_state(self, state: int) -> int:
        return self.f.g(*self.pairs[state])

    def _reduce(self, output: int) -> int:
        return output % len(self.pairs)

    def _preimage(self, state: int) -> tuple[int, int]:
        return self.pairs[state]


class NestedHellmanProver(HellmanProver):
    """Reduce outputs to indices in a retained catalogue of complete witnesses."""

    scheme: NestedScheme

    def setup(self) -> None:
        super().setup()
        if not self.plot:
            self.witnesses.clear()

    def _chain_domain(self) -> tuple[range, set[int], int]:
        self.witnesses: list[Witness] = []
        outputs = set()
        if self.fraction != 0:
            for output, witness in self.scheme.witness_outputs(self.f):
                outputs.add(output)
                self.witnesses.append(witness)
        entry_bits = self.scheme.witness_bits + self.scheme.params.n_bits
        return range(len(self.witnesses)), outputs, entry_bits

    @property
    def catalogue_storage_bits(self) -> int:
        return len(self.witnesses) * self.scheme.witness_bits if self.witnesses else 0

    def _hash_state(self, state: int) -> int:
        return self.scheme.hash_witness(self.f, self.witnesses[state])

    def _reduce(self, output: int) -> int:
        return output % len(self.witnesses)

    def _preimage(self, state: int) -> Witness:
        return self.witnesses[state]
