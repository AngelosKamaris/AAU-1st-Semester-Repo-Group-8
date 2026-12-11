"""Compare PoS 2 or PoS 3 answer accuracy and proof acceptance across trials."""

import argparse
import random
from dataclasses import dataclass
from pathlib import Path

from pos import PoSParams, Verifier
from pos.cli import challenges_arg
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.session import STAGE_2_BATCH_DEADLINE_MS, build_prover, submit_batch

DOMAIN_BITS = (8, 12, 16)
BATCH_SIZES = (10, 25, 50, 100)
PLOT_SEEDS = (1, 2, 3)
STORAGE_FRACTIONS = (0.25, 0.5, 0.75)
QUERY_BUDGET = 128
HONEST = ("honest", 1.0)
ATTACKS = {"partial": "Partial storage", "timestorage": "Time/storage", "hellman": "Hellman"}
PROVER_SETTINGS = (HONEST, *((name, fraction) for name in ATTACKS for fraction in STORAGE_FRACTIONS))
PLOTS_DIR = Path(__file__).resolve().parents[2] / "Diagramms" / "PoSpace" / "plots"


@dataclass(frozen=True)
class TrialResult:
    correct_fraction: float
    passed: bool


ResultsByBatch = dict[int, dict[tuple[str, float], list[TrialResult]]]


def sample_batches(verifier: Verifier, seed: int, trials: int) -> list[list[int]]:
    domain = range(verifier.scheme.params.N)
    if isinstance(verifier.scheme, PairedScheme):
        population = domain
    else:
        population = sorted({verifier.f(x) for x in domain})
    rng = random.Random(seed + 100)
    return [rng.sample(population, max(BATCH_SIZES)) for _ in range(trials)]


def required_answers(stage: int, count: int) -> int:
    return count if stage == 2 else (count + 1) // 2


def measure_trials(n_bits: int, trials: int, stage: int = 2) -> ResultsByBatch:
    results = {count: {setting: [] for setting in PROVER_SETTINGS} for count in BATCH_SIZES}
    for seed in PLOT_SEEDS:
        params = PoSParams(n_bits=n_bits, seed=seed, seed_g=seed + 1)
        scheme = SimpleScheme(params) if stage == 2 else PairedScheme(params)
        verifier = Verifier(scheme)
        batches = sample_batches(verifier, seed, trials)
        for name, fraction in PROVER_SETTINGS:
            prover = build_prover(scheme, name, fraction, QUERY_BUDGET)
            prover.setup()
            for count in BATCH_SIZES:
                threshold = required_answers(stage, count)
                for batch in batches:
                    challenges = tuple(batch[:count])
                    answers, elapsed = submit_batch(prover, challenges)
                    valid = sum(verifier.check_answer(y, answer)
                                for y, answer in zip(challenges, answers, strict=True))
                    passed = valid >= threshold and elapsed * 1000 <= STAGE_2_BATCH_DEADLINE_MS
                    results[count][name, fraction].append(TrialResult(valid / count, passed))
    return results


def pass_rate(trials: list[TrialResult]) -> float:
    return sum(trial.passed for trial in trials) / len(trials)


def recommend(results: dict[int, ResultsByBatch]) -> tuple[int, int]:
    def rank(setting: tuple[int, int]) -> tuple[float, int, int]:
        n, count = setting
        by_prover = results[n][count]
        strongest_attack = max(pass_rate(trials) for prover, trials in by_prover.items() if prover != HONEST)
        return pass_rate(by_prover[HONEST]) - strongest_attack, -count, -n

    return max(((n, count) for n, batches in results.items() for count in batches), key=rank)


def draw_comparison(results: dict[int, ResultsByBatch], attack: str,
                    trials_per_setting: int, path: Path, *, stage: int = 2) -> None:
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    provers = [(attack, retained) for retained in STORAGE_FRACTIONS] + [HONEST]
    labels = [f"{retained:.0%}" for retained in STORAGE_FRACTIONS] + ["100%\n(honest)"]
    figure, axes = plt.subplots(len(results), len(BATCH_SIZES), figsize=(13, 8),
                                sharex=True, sharey=True, layout="constrained")
    figure.get_layout_engine().set(rect=(0.03, 0.08, 0.97, 0.87))
    for row, (n, batches) in zip(axes, results.items(), strict=True):
        row[0].set_ylabel(f"N = {n:,}")
        for ax, by_prover in zip(row, batches.values(), strict=True):
            averages = [sum(trial.correct_fraction for trial in by_prover[prover]) / trials_per_setting
                        for prover in provers]
            bars = ax.bar(labels, averages, color=("tab:orange", "tab:green", "tab:red", "tab:blue"))
            ax.bar_label(bars, labels=[f"{average:.0%}" for average in averages], padding=3, fontsize=8)
            ax.grid(axis="y", alpha=0.2)
            ax.set_axisbelow(True)
    for ax, count in zip(axes[0], BATCH_SIZES, strict=True):
        ax.set_title(f"{count} challenges")
    axes[0, 0].set(ylim=(0, 1.10), yticks=(0, 0.25, 0.5, 0.75, 1))
    axes[0, 0].yaxis.set_major_formatter(PercentFormatter(1))
    figure.supxlabel("Packed storage budget (% of honest plot)", y=0.025)
    figure.supylabel("Mean correct answers (%)", x=0.012)
    title = f"PoS {stage} answer accuracy — {ATTACKS[attack]}"
    if attack == "timestorage":
        title += f" ({QUERY_BUDGET} queries per miss)"
    elif attack == "hellman":
        title += f" ({DEFAULT_CHAIN_LENGTH} steps, {QUERY_BUDGET} queries per challenge)"
    figure.suptitle(title, y=0.99)
    rule = "all answers correct" if stage == 2 else "at least half correct"
    figure.text(
        0.5, 0.95,
        f"Each bar averages {trials_per_setting:,} trials. A proof passes with {rule} within "
        f"{STAGE_2_BATCH_DEADLINE_MS:g} ms.",
        ha="center",
    )
    figure.savefig(path, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=int, choices=(2, 3), default=2)
    parser.add_argument("--trials", type=challenges_arg, default=100, help="trials per plot seed")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR)
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    results = {2**bits: measure_trials(bits, args.trials, args.stage) for bits in DOMAIN_BITS}
    best_n, best_count = recommend(results)
    threshold = required_answers(args.stage, best_count)
    print(f"Recommended: N = {best_n:,}, {best_count} challenges, threshold {threshold}/{best_count}")
    for (name, fraction), trials in results[best_n][best_count].items():
        label = "Honest" if name == "honest" else f"{ATTACKS[name]}, {fraction:.0%} retained"
        print(f"{label}: {pass_rate(trials):.1%} passed")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for attack, slug in (("partial", "partial-storage"), ("timestorage", "time-storage"),
                         ("hellman", "hellman-fixed-storage")):
        path = args.output_dir / f"pos{args.stage}-{slug}.png"
        draw_comparison(results, attack, args.trials * len(PLOT_SEEDS), path, stage=args.stage)
        print(f"Plot: {path}")


if __name__ == "__main__":
    main()
