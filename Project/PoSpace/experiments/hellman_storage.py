"""Measure Hellman storage for full coverage and timed PoS 2 acceptance."""

import argparse
import csv
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

from experiments.thresholds import BATCH_DEADLINE_MS, BATCH_SIZES, DOMAIN_BITS, PLOTS_DIR, sample_batches
from pos import PoSParams, Verifier
from pos.cli import challenges_arg
from pos.provers import HonestProver, Prover
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH, HellmanProver
from pos.schemes.simple import SimpleScheme
from pos.session import submit_batch

CHAIN_LENGTHS = (1, 4, DEFAULT_CHAIN_LENGTH, 16)


@dataclass(frozen=True)
class Measurement:
    domain_size: int
    seed: int
    chain_length: int
    challenges: int
    hellman_bits: int
    honest_bits: int
    trials: int
    correct_answers: int
    proofs_passed: int

    @property
    def storage_ratio(self) -> float:
        return self.hellman_bits / self.honest_bits


@dataclass(frozen=True)
class SingleInputMeasurement(Measurement):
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
        passed += valid >= threshold and elapsed * 1000 <= BATCH_DEADLINE_MS
    return correct, passed


def measure_seed(n_bits: int, seed: int, lengths: list[int], trials: int) -> Iterator[SingleInputMeasurement]:
    scheme = SimpleScheme(PoSParams(n_bits=n_bits, seed=seed))
    honest = HonestProver(scheme)
    honest.setup()
    verifier = Verifier(scheme)
    batches = sample_batches(verifier, seed, trials)
    honest_passes = {
        count: score_batches(honest, verifier, batches, count, count)[1]
        for count in BATCH_SIZES
    }
    honest_bits = honest.storage_bits()
    for length in lengths:
        prover = HellmanProver(scheme, chain_length=length)
        prover.setup()
        for count in BATCH_SIZES:
            correct, passed = score_batches(prover, verifier, batches, count, count)
            yield SingleInputMeasurement(
                scheme.params.N, seed, length, count, prover.storage_bits(),
                honest_bits, trials, correct, passed, honest_passes[count],
            )


def draw_summary(results: dict[int, dict[int, list[Measurement]]], seeds: int, path: Path,
                 *, stage: int = 2, honest_rates: dict[int, dict[int, float]] | None = None) -> None:
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    figure, axes = plt.subplots(2, 2, figsize=(12, 8), layout="constrained")
    storage, *timing_axes = axes.flat
    lengths = list(next(iter(results.values())))
    positions = range(len(lengths))
    for index, (n, by_length) in enumerate(results.items()):
        ratios = [[row.storage_ratio for row in rows if row.challenges == BATCH_SIZES[0]]
                  for rows in by_length.values()]
        means = [mean(values) for values in ratios]
        bounds = [[avg - min(values) for avg, values in zip(means, ratios, strict=True)],
                  [max(values) - avg for avg, values in zip(means, ratios, strict=True)]]
        centers = [position + (index - (len(results) - 1) / 2) * 0.24 for position in positions]
        bars = storage.bar(centers, means, width=0.24, yerr=bounds, capsize=4, label=f"N = {n:,}")
        storage.bar_label(bars, labels=["100%" if avg == 1 else f"{avg:.1%}" for avg in means],
                          padding=4, fontsize=6)
    max_ratio = max(row.storage_ratio for by_length in results.values()
                    for rows in by_length.values() for row in rows)
    storage.set(title="Storage for full coverage (mean and range)",
                ylabel="Packed storage (% of honest plot)", ylim=(0, max(1, max_ratio) * 1.15))
    if honest_rates is not None:
        storage.axhline(1, color="0.3", linestyle="--", label="Honest (100%)")
    storage.legend(loc="upper right")

    colors = ("tab:purple", "tab:green", "tab:orange", "tab:red")
    timing_labels = [*lengths, "Honest"] if honest_rates is not None else lengths
    for timing, (n, by_length) in zip(timing_axes, results.items(), strict=True):
        for index, (count, color) in enumerate(zip(BATCH_SIZES, colors, strict=True)):
            batches = [[row for row in rows if row.challenges == count] for rows in by_length.values()]
            rates = [sum(row.proofs_passed for row in rows) / sum(row.trials for row in rows)
                     for rows in batches]
            if honest_rates is not None:
                rates.append(honest_rates[n][count])
            centers = [position + (index - (len(BATCH_SIZES) - 1) / 2) * 0.19
                       for position in range(len(rates))]
            bars = timing.bar(centers, rates, width=0.19, label=f"{count} challenges", color=color)
            timing.bar_label(bars, labels=["100%" if rate == 1 else f"{rate:.1%}" for rate in rates],
                             fontsize=6, padding=2 + 6 * (index % 2))
        timing.set(title=f"N = {n:,} · Batch deadline {BATCH_DEADLINE_MS:g} ms",
                   ylabel="Pass rate (% of trials)", ylim=(0, 1.12),
                   xlabel="Hellman steps per chain", xticks=range(len(timing_labels)),
                   xticklabels=timing_labels)
        if honest_rates is not None:
            timing.axvline(len(lengths) - 0.5, color="0.55", linestyle="--", linewidth=1)

    figure.legend(*timing_axes[0].get_legend_handles_labels(), loc="outside lower center", ncols=4)
    storage.set(xlabel="Steps per chain", xticks=positions, xticklabels=lengths)
    for ax in axes.flat:
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(axis="y", alpha=0.2)
        ax.set_axisbelow(True)
    rule = "all answers" if stage == 2 else "at least half correct"
    figure.suptitle(f"PoS {stage} Hellman ({seeds} seeds per N, {rule} required)")
    figure.savefig(path, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=challenges_arg, default=12, help="independent plots per domain size")
    parser.add_argument("--trials", type=challenges_arg, default=25, help="trials per plot and batch size")
    parser.add_argument("--chain-length", type=challenges_arg, nargs="+", default=CHAIN_LENGTHS,
                        help="steps per chain to compare (default: 1 4 8 16)")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    lengths = sorted(set(args.chain_length))
    results = {}
    honest_rates = {}
    for bits in DOMAIN_BITS:
        n = 2**bits
        by_length = {length: [] for length in lengths}
        for seed in range(1, args.seeds + 1):
            for row in measure_seed(bits, seed, lengths, args.trials):
                by_length[row.chain_length].append(row)
        results[n] = by_length
        baseline = by_length[lengths[0]]
        honest_rates[n] = {
            count: sum(row.honest_proofs_passed for row in baseline if row.challenges == count)
            / (args.seeds * args.trials)
            for count in BATCH_SIZES
        }
        print(f"N = {n:,}, honest: {honest_rates[n][max(BATCH_SIZES)]:.1%} of "
              f"{max(BATCH_SIZES)}-challenge proofs passed", flush=True)
        for length, rows in by_length.items():
            plots = [row for row in rows if row.challenges == BATCH_SIZES[0]]
            ratios = [row.storage_ratio for row in plots]
            print(f"N = {n:,}, chain length {length}: "
                  f"{mean(row.hellman_bits for row in plots) / 8:,.1f} mean packed bytes "
                  f"({mean(ratios):.1%} of honest, range {min(ratios):.1%}–{max(ratios):.1%})", flush=True)
            for count in BATCH_SIZES:
                batches = [row for row in rows if row.challenges == count]
                passed = sum(row.proofs_passed for row in batches)
                total = sum(row.trials for row in batches)
                correct = sum(row.correct_answers for row in batches)
                print(f"  {count:>3} challenges: {correct}/{count * total} answers correct; "
                      f"{passed}/{total} proofs passed ({passed / total:.1%})", flush=True)

    plot = args.output_dir / "plots" / "pos2-hellman-full-coverage.png"
    table = args.output_dir / "csv" / "pos2-hellman-full-coverage.csv"
    plot.parent.mkdir(parents=True, exist_ok=True)
    table.parent.mkdir(parents=True, exist_ok=True)
    rows = [asdict(row) for by_length in results.values() for measurements in by_length.values()
            for row in measurements]
    with table.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    draw_summary(results, args.seeds, plot, honest_rates=honest_rates)
    print(f"Plot: {plot}\nCSV: {table}")


if __name__ == "__main__":
    main()
