"""Measure the single-table Hellman prover against native PoS 3 challenges."""

import argparse
import csv
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

from experiments.hellman_storage import CHAIN_LENGTHS, Measurement, draw_summary
from experiments.thresholds import BATCH_SIZES, DOMAIN_BITS, PLOTS_DIR, required_answers, sample_batches
from pos import PoSParams, Verifier
from pos.cli import challenges_arg
from pos.provers import HonestProver, Prover
from pos.provers.hellman import PairedHellmanProver
from pos.schemes.paired import PairedScheme
from pos.session import STAGE_2_BATCH_DEADLINE_MS, submit_batch


@dataclass(frozen=True)
class PairedMeasurement(Measurement):
    pair_catalogue_bits: int
    answerable_challenges: int
    threshold: int
    honest_proofs_passed: int


def score_batches(prover: Prover, verifier: Verifier, batches: list[list[int]],
                  count: int, threshold: int) -> tuple[int, int]:
    correct = passed = 0
    for batch in batches:
        challenges = tuple(batch[:count])
        answers, elapsed = submit_batch(prover, challenges)
        valid = sum(verifier.check_answer(y, answer)
                    for y, answer in zip(challenges, answers, strict=True))
        correct += valid
        passed += valid >= threshold and elapsed * 1000 <= STAGE_2_BATCH_DEADLINE_MS
    return correct, passed


def measure_seed(bits: int, seed: int, lengths: list[int], trials: int):
    scheme = PairedScheme(PoSParams(n_bits=bits, seed=seed, seed_g=seed + 1))
    honest = HonestProver(scheme)
    honest.setup()
    verifier = Verifier(scheme)
    batches = sample_batches(verifier, seed, trials)
    thresholds = {count: required_answers(3, count) for count in BATCH_SIZES}
    honest_scores = {
        count: score_batches(honest, verifier, batches, count, threshold)
        for count, threshold in thresholds.items()
    }
    for length in lengths:
        prover = PairedHellmanProver(scheme, chain_length=length)
        prover.setup()
        for count, threshold in thresholds.items():
            correct, passed = score_batches(prover, verifier, batches, count, threshold)
            answerable, honest_passed = honest_scores[count]
            yield PairedMeasurement(
                scheme.params.N, seed, length, count, prover.storage_bits(),
                honest.storage_bits(), trials, correct, passed, prover.catalogue_storage_bits,
                answerable, threshold, honest_passed,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=challenges_arg, default=6)
    parser.add_argument("--trials", type=challenges_arg, default=20, help="trials per seed and batch size")
    parser.add_argument("--chain-length", type=challenges_arg, nargs="+", default=CHAIN_LENGTHS)
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    lengths = sorted(set(args.chain_length))
    results = {}
    honest_rates = {}
    for bits in DOMAIN_BITS:
        by_length = {length: [] for length in lengths}
        for seed in range(1, args.seeds + 1):
            for row in measure_seed(bits, seed, lengths, args.trials):
                by_length[row.chain_length].append(row)
        n = 2**bits
        results[n] = by_length
        baseline = by_length[lengths[0]]
        honest_rates[n] = {}
        for count in BATCH_SIZES:
            batches = [row for row in baseline if row.challenges == count]
            honest_rates[n][count] = sum(row.honest_proofs_passed for row in batches) / sum(
                row.trials for row in batches)
        print(f"N = {n:,}, honest: {honest_rates[n][max(BATCH_SIZES)]:.1%} of "
              f"{max(BATCH_SIZES)}-challenge proofs passed", flush=True)
        for length, rows in by_length.items():
            storage = mean(row.storage_ratio for row in rows)
            longest = [row for row in rows if row.challenges == max(BATCH_SIZES)]
            accepted = sum(row.proofs_passed for row in longest) / sum(row.trials for row in longest)
            recovered = sum(row.correct_answers for row in rows)
            answerable = sum(row.answerable_challenges for row in rows)
            print(f"N = {n:,}, length {length}: {storage:.1%} of honest storage, "
                  f"{recovered:,}/{answerable:,} reachable answers recovered, "
                  f"{accepted:.1%} of {max(BATCH_SIZES)}-challenge proofs passed", flush=True)

    plot = args.output_dir / "plots" / "pos3-hellman-full-coverage.png"
    table = args.output_dir / "csv" / "pos3-hellman-full-coverage.csv"
    plot.parent.mkdir(parents=True, exist_ok=True)
    table.parent.mkdir(parents=True, exist_ok=True)
    rows = [asdict(row) for by_length in results.values() for group in by_length.values() for row in group]
    with table.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    draw_summary(results, args.seeds, plot, stage=3, honest_rates=honest_rates)
    print(f"Plot: {plot}\nCSV: {table}")


if __name__ == "__main__":
    main()
