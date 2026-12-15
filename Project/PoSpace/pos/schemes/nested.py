"""Stage 4: nest the complementary-pair construction."""

from __future__ import annotations

import random
from typing import Iterator, TypeAlias

from pos.functions import HashFunction, pi
from pos.params import PoSParams
from pos.plot import Plot
from pos.schemes.base import Scheme
from pos.schemes.paired import PairedScheme, PairFunctions
from pos.schemes.simple import SimpleScheme

Witness: TypeAlias = "int | tuple[Witness, Witness]"
Record: TypeAlias = tuple[int, int, Witness]


class NestedFunctions(PairFunctions):
    def __init__(self, params: PoSParams) -> None:
        super().__init__(params)
        self.params = params
        self.outer_hashes: dict[int, HashFunction] = {}

    @property
    def calls(self) -> int:
        return super().calls + sum(function.calls for function in self.outer_hashes.values())

    def hash_pair(self, level: int, left: int, right: int) -> int:
        if level == 2:
            return self.g(left, right)
        if level not in self.outer_hashes:
            tag = f"nested:{level}:".encode("ascii")
            self.outer_hashes[level] = HashFunction(
                self.params.seed_g, self.params.n_bits, tag, arity=2
            )
        return self.outer_hashes[level](left, right)


class NestedScheme(Scheme):
    name = "nested"

    def __init__(self, params: PoSParams, k: int = 3) -> None:
        super().__init__(params)
        if type(k) is not int or k < 1:
            raise ValueError("k must be a positive integer")
        self.k = k
        self.paired = PairedScheme(params)

    def new_function(self) -> NestedFunctions:
        return NestedFunctions(self.params)

    def _joins(
        self, function: NestedFunctions, level: int, groups: dict[int, dict[int, Witness]],
        stop_at: int | None,
    ) -> Iterator[Record]:
        for label, left_group in groups.items():
            right_group = groups.get(pi(label, self.params.n_bits))
            if right_group is None:
                continue
            for left, left_witness in left_group.items():
                for right, right_witness in right_group.items():
                    if left != right:
                        if stop_at is not None and function.calls >= stop_at:
                            return
                        yield function.hash_pair(level, left, right), left, (left_witness, right_witness)

    @property
    def witness_bits(self) -> int:
        return (1 << (self.k - 1)) * self.params.n_bits

    def witness_outputs(
        self, function: NestedFunctions, stop_at: int | None = None
    ) -> Iterator[tuple[int, Witness]]:
        if self.k == 1:
            for x in range(self.params.N):
                if stop_at is not None and function.calls >= stop_at:
                    return
                yield function.f(x), x
            return

        records: Iterator[Record] = (
            (output, pair[0], pair) for output, pair in self.paired.pair_outputs(function, stop_at)
        )
        for level in range(3, self.k + 1):
            groups: dict[int, dict[int, Witness]] = {}
            for output, anchor, witness in records:
                groups.setdefault(output, {}).setdefault(anchor, witness)
            if not groups:
                return
            records = self._joins(function, level, groups, stop_at)

        for output, _, witness in records:
            yield output, witness

    def build_plot(self, function: NestedFunctions) -> Plot:
        if self.k == 1:
            return SimpleScheme(self.params).build_plot(function.f)
        if self.k == 2:
            return self.paired.build_plot(function)
        table: dict[int, Witness] = {}
        for output, witness in self.witness_outputs(function):
            table.setdefault(output, witness)
        entry_bits = self.witness_bits + self.params.n_bits if table else 0
        return Plot(table, entry_bits=entry_bits)

    def recover(self, function: NestedFunctions, y: int, budget: int | None) -> Witness | None:
        stop_at = None if budget is None else function.calls + budget
        for output, witness in self.witness_outputs(function, stop_at):
            if output == y:
                return witness
        return None

    def hash_witness(self, function: NestedFunctions, witness: Witness) -> int:
        """Evaluate the root of a witness already known to satisfy the joins."""
        if isinstance(witness, int):
            return function.f(witness)
        left, right = witness
        while isinstance(left, tuple):
            left = left[0]
        while isinstance(right, tuple):
            right = right[0]
        return function.hash_pair(self.k, left, right)

    def sample_challenge(self, function: NestedFunctions, rng: random.Random) -> int:
        return rng.randrange(self.params.N)

    def is_valid(self, function: NestedFunctions, y: int, answer: object) -> bool:
        if not self.is_domain_element(y):
            return False

        # A marker with no witness combines two already checked children.
        pending: list[tuple[int, object, bool]] = [(self.k, answer, False)]
        results: list[tuple[int, int]] = []
        while pending:
            level, witness, combine = pending.pop()
            if combine:
                right, right_label = results.pop()
                left, left_label = results.pop()
                if left == right or right_label != pi(left_label, self.params.n_bits):
                    return False
                results.append((left, function.hash_pair(level, left, right)))
            elif level == 1:
                if not self.is_domain_element(witness):
                    return False
                results.append((witness, function.f(witness)))
            else:
                if type(witness) is not tuple or len(witness) != 2:
                    return False
                left_witness, right_witness = witness
                pending.extend(((level, None, True), (level - 1, right_witness, False),
                                (level - 1, left_witness, False)))
        return results[0][1] == y
