"""Stage 3: index ordered inputs whose f-outputs are complements."""

from __future__ import annotations

import random
from typing import Any, Iterator, Optional

from pos.functions import HashFunction, pi
from pos.params import PoSParams
from pos.plot import Plot
from pos.schemes.base import Scheme


class PairFunctions:
    def __init__(self, params: PoSParams) -> None:
        self.f = HashFunction(params.seed, params.n_bits)
        self.g = HashFunction(params.seed_g, params.n_bits, b"g", arity=2)

    @property
    def calls(self) -> int:
        return self.f.calls + self.g.calls


class PairedScheme(Scheme):
    name = "paired"

    def new_function(self) -> PairFunctions:
        return PairFunctions(self.params)

    def pair_outputs(
        self, function: PairFunctions, stop_at: Optional[int] = None
    ) -> Iterator[tuple[int, tuple[int, int]]]:
        """Hash both orders of each pair when the later input is visited."""
        groups: dict[int, list[int]] = {}
        n_bits = self.params.n_bits
        for value in range(self.params.N):
            if stop_at is not None and function.calls >= stop_at:
                return
            output = function.f(value)
            for partner in groups.get(pi(output, n_bits), ()):
                for pair in ((value, partner), (partner, value)):
                    if stop_at is not None and function.calls >= stop_at:
                        return
                    yield function.g(*pair), pair
            groups.setdefault(output, []).append(value)

    def build_plot(self, function: PairFunctions) -> Plot:
        table = {}
        for output, pair in self.pair_outputs(function):
            table.setdefault(output, pair)
        return Plot(table, entry_bits=3 * self.params.n_bits)

    def sample_challenge(self, function: PairFunctions, rng: random.Random) -> int:
        return rng.randrange(self.params.N)

    def is_valid(self, function: PairFunctions, y: int, answer: Any) -> bool:
        if type(answer) is not tuple or len(answer) != 2:
            return False
        first, second = answer
        if not self.is_domain_element(first) or not self.is_domain_element(second):
            return False
        second_output = function.f(second)
        complement = pi(function.f(first), self.params.n_bits)
        return second_output == complement and function.g(first, second) == y

    def recover(
        self, function: PairFunctions, y: int, budget: Optional[int]
    ) -> Optional[tuple[int, int]]:
        stop_at = None if budget is None else function.calls + budget
        for output, pair in self.pair_outputs(function, stop_at):
            if output == y:
                return pair
        return None
