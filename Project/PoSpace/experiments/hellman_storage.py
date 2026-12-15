"""Measure Hellman storage for full coverage and timed PoS 2 acceptance."""

import argparse
import csv
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

from experiments.thresholds import BATCH_SIZES, DOMAIN_BITS, PLOTS_DIR, QUERY_BUDGET, sample_batches
from pos import PoSParams, Verifier
from pos.cli import challenges_arg
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH, HellmanProver
from pos.schemes.simple import SimpleScheme
from pos.session import STAGE_2_BATCH_DEADLINE_MS, required_answers, submit_batch

CHAIN_LENGTHS = (2, 4, DEFAULT_CHAIN_LENGTH, 16)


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
class Stage2Measurement(Measurement):
    threshold: int


def measure_seed(n_bits: int, seed: int, chain_length: int, trials: int) -> list[Stage2Measurement]:
    scheme = SimpleScheme(PoSParams(n_bits=n_bits, seed=seed))
    hellman = HellmanProver(scheme, online_query_budget=QUERY_BUDGET, chain_length=chain_length)
    hellman.setup()
    verifier = Verifier(scheme)
    batches = sample_batches(verifier, seed, trials)
    measurements = []
    for count in BATCH_SIZES:
        threshold = required_answers(2, count)
        correct = passed = 0
        for batch in batches:
            challenges = tuple(batch[:count])
            answers, elapsed = submit_batch(hellman, challenges)
            valid = sum(verifier.check_answer(y, answer)
                        for y, answer in zip(challenges, answers, strict=True))
            correct += valid
            passed += valid >= threshold and elapsed * 1000 <= STAGE_2_BATCH_DEADLINE_MS
        measurements.append(Stage2Measurement(
            scheme.params.N, seed, chain_length, count, hellman.storage_bits(),
            hellman.honest_storage_bits, trials, correct, passed, threshold,
        ))
    return measurements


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
        timing.set(title=f"N = {n:,} · Proofs accepted within {STAGE_2_BATCH_DEADLINE_MS:g} ms",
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
    details = f"{seeds} seeds per N, {rule} required"
    if stage == 2:
        details += f", {QUERY_BUDGET} queries per challenge"
    figure.suptitle(f"PoS {stage} Hellman ({details})")
    figure.savefig(path, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=challenges_arg, default=12, help="independent plots per domain size")
    parser.add_argument("--trials", type=challenges_arg, default=25, help="trials per plot and batch size")
    parser.add_argument("--chain-length", type=challenges_arg, nargs="+", default=CHAIN_LENGTHS,
                        help=f"steps per chain to compare (default: {' '.join(map(str, CHAIN_LENGTHS))})")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    results = {}
    for bits in DOMAIN_BITS:
        n = 2**bits
        results[n] = {}
        for length in sorted(set(args.chain_length)):
            rows = [row for seed in range(1, args.seeds + 1)
                    for row in measure_seed(bits, seed, length, args.trials)]
            results[n][length] = rows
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
    draw_summary(results, args.seeds, plot)
    print(f"Plot: {plot}\nCSV: {table}")


if __name__ == "__main__":
    main()
