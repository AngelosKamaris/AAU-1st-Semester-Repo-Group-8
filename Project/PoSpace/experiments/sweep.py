"""Run every prover once on fixed challenges and save the raw results to one CSV.

The deadline tau and the threshold q are NOT applied here. Each row stores how many
answers were correct and how long the batch took, so `experiments.pick_params` can
score any tau and q afterwards without rerunning anything.

One row = one prover setting x one batch x one batch size k.

Stages 1 and 2 use the same plot (the simple scheme), so they share these rows:
Stage 1 is the k = 1, untimed case, and Stage 2 is k >= 10 with a deadline.
Stage 3 uses the paired scheme, and Stage 4 the nested scheme (depth 3 by default).

    python -m experiments.sweep --quick                                   # small check run
    python -m experiments.sweep --schemes simple --csv-path ../Diagramms/PoSpace/csv/sweep_stage1_2.csv
    python -m experiments.sweep --schemes paired --batch-sizes 25 100 250 500 1000 --csv-path ../Diagramms/PoSpace/csv/sweep_stage3.csv
    python -m experiments.sweep --schemes nested --batch-sizes 25 100 250 500 1000 --csv-path ../Diagramms/PoSpace/csv/sweep_stage4.csv
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import random

from experiments.thresholds import PLOTS_DIR
from pos import PoSParams, Verifier
from pos.cli import challenges_arg, int_in_range
from pos.schemes import SimpleScheme
from pos.schemes.nested import NestedScheme
from pos.schemes.paired import PairedScheme
from pos.session import build_prover

BATCH_SIZES = (1, 10, 25, 50, 100)         # k values scored later (1 = Stage 1)
FRACTIONS = (0.25, 0.5, 0.75)              # storage fraction p for every attack
CHAIN_LENGTHS = (2, 4, 8, 16)              # Hellman chain length L
QUERY_BUDGETS = (128, None)                # None = no cap (pure Stage 1 time-storage, simple scheme only)
NESTING_DEPTH = 3                          # Stage 4 nesting depth (Angelos's default)
COLUMNS = (
    "scheme", "n_bits", "seed", "batch", "prover", "fraction", "chain_length", "query_budget",
    "k", "correct", "elapsed_ms", "online_calls", "storage_bits", "honest_bits",
)


def prover_settings(paired: bool) -> list[tuple[str, float | None, int | None, int | None]]:
    """paired = True for Stages 3 and 4 (the paired and nested schemes)."""
    """Every (prover, fraction p, chain length L, query budget) we try: the cheater's options."""
    settings = [("honest", None, None, None)]
    settings += [("partial", p, None, None) for p in FRACTIONS]
    # Without a cap, Stage 3 time-storage rebuilds every pair on a miss, which is far too slow.
    budgets = (128,) if paired else QUERY_BUDGETS
    settings += [("timestorage", p, None, budget) for p in FRACTIONS for budget in budgets]
    if paired:
        settings += [("hellman", None, length, 128) for length in CHAIN_LENGTHS]          # with catalogue
        settings += [("nestedhellman", p, length, 128) for p in (None, *FRACTIONS) for length in CHAIN_LENGTHS]
    else:
        settings += [("hellman", p, length, 128) for p in (None, *FRACTIONS) for length in CHAIN_LENGTHS]
    return settings


def sample_batches(verifier: Verifier, seed: int, batches: int, size: int) -> list[list[int]]:
    """Distinct challenges per batch: answerable outputs (Stages 1-2) or all of [N] (Stage 3)."""
    domain = range(verifier.scheme.params.N)
    if isinstance(verifier.scheme, SimpleScheme):
        population = sorted({verifier.f(x) for x in domain})
    else:
        population = domain
    rng = random.Random(seed + 100)
    return [rng.sample(population, min(size, len(population))) for _ in range(batches)]


def run(scheme_name: str, n_bits: int, seed: int, batches: int, sizes: tuple[int, ...],
        writer: csv.writer) -> None:
    params = PoSParams(n_bits=n_bits, seed=seed, seed_g=seed + 1)
    paired = scheme_name in ("paired", "nested")
    if scheme_name == "nested":
        scheme = NestedScheme(params, k=NESTING_DEPTH)
    else:
        scheme = PairedScheme(params) if paired else SimpleScheme(params)
    verifier = Verifier(scheme)
    # The same batches for every prover. Stage 1-2 sample answerable outputs, Stage 3 all of [N].
    challenge_batches = sample_batches(verifier, seed, batches, max(sizes))
    honest = build_prover(scheme, "honest")
    honest.setup()
    honest_bits = honest.storage_bits()

    for name, fraction, length, budget in prover_settings(paired):
        kwargs = {} if length is None else {"chain_length": length}
        prover = honest if name == "honest" else build_prover(scheme, name, fraction, budget, **kwargs)
        if prover is not honest:
            prover.setup()
        storage = prover.storage_bits()
        for index, batch in enumerate(challenge_batches):
            # Answer one challenge at a time and time each one. A batch of size k is the
            # first k challenges, so its time is the sum of their times (the prover is sequential).
            correct, elapsed, calls = [], [], []
            for y in batch:
                before = prover.queries
                start = time.perf_counter()
                answer = prover.answer(y)
                elapsed.append((time.perf_counter() - start) * 1000)
                calls.append(prover.queries - before)
                correct.append(verifier.check_answer(y, answer))
            for k in sizes:
                if k > len(batch):
                    continue
                writer.writerow((
                    scheme_name, n_bits, seed, index, name, fraction, length, budget, k,
                    sum(correct[:k]), round(sum(elapsed[:k]), 6), sum(calls[:k]), storage, honest_bits,
                ))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n-bits", nargs="+", type=int_in_range(4, 20), default=(12, 14, 16))
    parser.add_argument("--seeds", type=challenges_arg, default=6, help="plot seeds 1..S (1-3 calibrate, rest evaluate)")
    parser.add_argument("--batches", type=challenges_arg, default=20, help="batches per seed")
    parser.add_argument("--schemes", nargs="+", choices=("simple", "paired", "nested"),
                        default=("simple", "paired"))
    parser.add_argument("--csv-path", type=Path, default=PLOTS_DIR.parent / "csv" / "sweep.csv")
    parser.add_argument("--batch-sizes", nargs="+", type=challenges_arg, default=BATCH_SIZES,
                        help="batch sizes k to record (1 = Stage 1)")
    parser.add_argument("--quick", action="store_true", help="N = 2^10 only, 2 seeds, 3 batches")
    args = parser.parse_args()
    if args.quick:
        args.n_bits, args.seeds, args.batches = (10,), 2, 3

    args.csv_path.parent.mkdir(parents=True, exist_ok=True)
    with args.csv_path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for scheme_name in args.schemes:
            for n_bits in args.n_bits:
                for seed in range(1, args.seeds + 1):
                    start = time.perf_counter()
                    run(scheme_name, n_bits, seed, args.batches, tuple(args.batch_sizes), writer)
                    print(f"{scheme_name:6} N = 2^{n_bits:<2} seed {seed}: {time.perf_counter() - start:.1f} s",
                          flush=True)
    print(f"CSV: {args.csv_path}")


if __name__ == "__main__":
    main()
