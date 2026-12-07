"""The verifier: issues challenges and checks answers and optional deadlines."""

from __future__ import annotations

import math
import random
from typing import Any, Optional

from pos.schemes.base import Scheme


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class Verifier:
    """Uses OS-backed challenge randomness unless a test seed is explicitly given."""

    def __init__(
        self,
        scheme: Scheme,
        rng_seed: Optional[int] = None,
        max_response_time_ms: Optional[float] = None,
    ) -> None:
        if max_response_time_ms is not None and (
            not _is_finite_number(max_response_time_ms) or max_response_time_ms <= 0
        ):
            raise ValueError("max_response_time_ms must be a finite number greater than 0")
        self.scheme = scheme
        self.f = scheme.new_function()  # the verifier's own copy of f
        self.rng = (random.Random(rng_seed) if rng_seed is not None else random.SystemRandom())
        self.max_response_time_ms = max_response_time_ms
        self._outputs: Optional[list[int]] = None  # outputs with a preimage, built on first batch

    def new_challenge(self) -> int:
        """Pick a challenge y to send to the prover."""
        return self.scheme.sample_challenge(self.f, self.rng)

    def _output_pool(self) -> list[int]:
        """Outputs with a preimage, built once with a separate (uncounted) function copy."""
        if self._outputs is None:
            # A separate function copy, so building the pool does not count as verifier calls.
            pool_f = self.scheme.new_function()
            self._outputs = sorted({pool_f(x) for x in range(self.scheme.params.N)})
        return self._outputs

    @property
    def output_count(self) -> int:
        """Number of distinct outputs M: the largest possible batch size."""
        return len(self._output_pool())

    def new_batch(self, k: int) -> tuple[int, ...]:
        """Pick k distinct challenges, uniform over the outputs that have a preimage (PoS 2)."""
        pool = self._output_pool()
        if not 1 <= k <= len(pool):
            raise ValueError(f"batch size must be between 1 and {len(pool)}")
        return tuple(self.rng.sample(pool, k))

    def check(self, y: int, answer: Any, response_time_ms: Optional[float] = None) -> bool:
        """Accept a valid answer returned within the configured deadline."""
        deadline = self.max_response_time_ms
        if deadline is not None and (
            response_time_ms is None
            or not _is_finite_number(response_time_ms)
            or not 0 <= response_time_ms <= deadline
        ):
            return False
        return self.check_answer(y, answer)

    def check_answer(self, y: int, answer: Any) -> bool:
        """Check answer validity independently of submission timing."""
        return self.scheme.is_valid(self.f, y, answer)
