"""Measure Nested Hellman on PoS 3 and PoS 4 and draw grouped comparisons."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

from experiments.thresholds import BATCH_SIZES, DOMAIN_BITS, PLOTS_DIR, sample_batches
from pos import PoSParams, Verifier
from pos.cli import challenges_arg, int_in_range, positive_milliseconds
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH
from pos.provers.nested_hellman import DEFAULT_INNER_CHAIN_LENGTH
from pos.schemes.nested import NestedScheme
from pos.schemes.paired import PairedScheme
from pos.session import (
    HONEST_DEADLINE_MULTIPLIER, batch_deadline_ms, build_prover, calibrate_honest_tau_ms,
    required_answers, submit_batch,
)

SETTINGS = (
    ("Honest", "honest", None, "tab:blue"),
    ("Hellman", "hellman", None, "tab:orange"),
    ("Nested Hellman", "nestedhellman", None, "tab:green"),
    ("Nested Hellman (50%)", "nestedhellman", 0.5, "tab:red"),
)


@dataclass(frozen=True)
class Measurement:
    n_bits: int
    k: int | None
    seed: int
    prover: str
    storage_bits: int
    honest_bits: int
    reachable_coverage: float | None
    challenges: int
    trials: int
    required_answers: int
    correct_answers: int
    accepted: int
    on_time: int
    setup_calls: int
    online_calls: int
    mean_submission_ms: float
    deadline_ms: float
    chain_length: int
    inner_chain_length: int

    @property
    def accuracy(self) -> float:
        return self.correct_answers / (self.challenges * self.trials)


def collect(
    n_bits: int, k: int | None, seeds: int, trials: int, chain_length: int, inner_chain_length: int,
    time_limit_ms: float | None,
) -> list[Measurement]:
    rows = []
    stage = 3 if k is None else 4
    for seed in range(1, seeds + 1):
        params = PoSParams(n_bits=n_bits, seed=seed, seed_g=seed + 1)
        scheme = PairedScheme(params) if k is None else NestedScheme(params, k)
        verifier = Verifier(scheme)
        samples = sample_batches(verifier, seed, trials)
        honest = build_prover(scheme, "honest")
        honest.setup()
        honest_bits = honest.storage_bits()
        tau_ms = calibrate_honest_tau_ms(honest)
        for label, name, fraction, _ in SETTINGS:
            prover = honest
            if name != "honest":
                prover = build_prover(
                    scheme, name, fraction, chain_length=chain_length, inner_chain_length=inner_chain_length,
                )
                prover.setup()
            setup_calls = prover.queries
            for count in BATCH_SIZES:
                threshold = required_answers(stage, count)
                deadline = time_limit_ms if time_limit_ms is not None else batch_deadline_ms(
                    count, tau_ms, multiplier=HONEST_DEADLINE_MULTIPLIER,
                )
                before = prover.queries
                correct_answers = accepted = on_time = 0
                total_ms = 0.0
                for sample in samples:
                    challenges = tuple(sample[:count])
                    answers, seconds = submit_batch(prover, challenges)
                    valid = [verifier.check_answer(y, answer) if answer is not None else False
                             for y, answer in zip(challenges, answers, strict=True)]
                    if any(answer is not None and not passed for answer, passed in zip(answers, valid, strict=True)):
                        raise ValueError(f"{label} supplied an invalid PoS {stage} witness")
                    correct = sum(valid)
                    elapsed_ms = seconds * 1000
                    correct_answers += correct
                    on_time += elapsed_ms <= deadline
                    accepted += correct >= threshold and elapsed_ms <= deadline
                    total_ms += elapsed_ms
                rows.append(Measurement(
                    n_bits, k, seed, label, prover.storage_bits(), honest_bits,
                    prover.coverage if name == "nestedhellman" and honest_bits else None,
                    count, trials, threshold, correct_answers, accepted, on_time,
                    setup_calls, prover.queries - before, total_ms / trials, deadline,
                    chain_length, inner_chain_length,
                ))
    return rows


def draw_comparison(rows: list[Measurement], path: Path, *, time_limit_ms: float | None) -> None:
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    by_setting = defaultdict(list)
    for row in rows:
        by_setting[row.n_bits, row.challenges, row.prover].append(row)
    domains = sorted({row.n_bits for row in rows})
    figure, axes = plt.subplots(3, len(domains), squeeze=False,
                                figsize=(max(7, 4.5 * len(domains)), 8), layout="constrained")
    largest_ratio = max((row.storage_bits / row.honest_bits for row in rows if row.honest_bits), default=1)
    labels = [f"{count}\n({required_answers(3, count)} needed)" for count in BATCH_SIZES]
    bar_width = .19
    for (storage, accuracy, acceptance), n_bits in zip(axes.T, domains, strict=True):
        storage.set_title(f"N = {1 << n_bits:,}")
        for index, (label, _, _, color) in enumerate(SETTINGS):
            samples = by_setting[n_bits, BATCH_SIZES[0], label]
            ratios = [row.storage_bits / row.honest_bits for row in samples if row.honest_bits]
            if ratios:
                bars = storage.bar(index, mean(ratios), color=color)
                storage.bar_label(bars, labels=[f"{mean(ratios):.0%}"], padding=3, fontsize=8)
            elif index == 0:
                storage.text(.5, .5, "No reachable outputs", transform=storage.transAxes, ha="center")
            batches = [by_setting[n_bits, count, label] for count in BATCH_SIZES]
            centers = [position + (index - (len(SETTINGS) - 1) / 2) * bar_width
                       for position in range(len(BATCH_SIZES))]
            for axis, values in (
                (accuracy, [mean(row.accuracy for row in batch) for batch in batches]),
                (acceptance, [mean(row.accepted / row.trials for row in batch) for batch in batches]),
            ):
                bars = axis.bar(centers, values, width=bar_width, color=color, label=label)
                axis.bar_label(bars, labels=[f"{value:.0%}" for value in values],
                               padding=2 + 5 * (index % 2), fontsize=6)
        storage.axhline(1, color="0.35", linestyle="--", linewidth=1)
        storage.set(xticks=[], ylim=(0, max(1.0, largest_ratio) * 1.12))
        accuracy.set(xticks=range(len(labels)), xticklabels=labels, ylim=(0, 1.12))
        acceptance.set(xticks=range(len(labels)), xticklabels=labels, ylim=(0, 1.12),
                       xlabel="Challenges per batch")
        for axis in (storage, accuracy, acceptance):
            axis.yaxis.set_major_formatter(PercentFormatter(1))
            axis.grid(axis="y", alpha=.2)
            axis.set_axisbelow(True)

    axes[0, 0].set_ylabel("Packed storage (% of honest)")
    axes[1, 0].set_ylabel("Valid answers")
    axes[2, 0].set_ylabel("Batches accepted")
    figure.legend(*axes[1, 0].get_legend_handles_labels(), loc="outside lower center", ncols=4)
    first = rows[0]
    deadline = (f"{time_limit_ms:g} ms per batch" if time_limit_ms is not None else
                f"{HONEST_DEADLINE_MULTIPLIER} × honest median lookup time per challenge")
    construction = "PoS 3" if first.k is None else f"PoS 4 · k = {first.k}"
    figure.suptitle(f"{construction} · Nested Hellman · Chains {first.inner_chain_length}/{first.chain_length}\n"
                    f"At least half correct · Deadline {deadline}")
    figure.savefig(path, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", nargs="+", type=int, choices=(3, 4), default=(3, 4))
    parser.add_argument("--n-bits", nargs="+", type=int_in_range(7, 16), default=DOMAIN_BITS,
                        help="domain widths (default: 12 14 16)")
    parser.add_argument("--k", nargs="+", type=challenges_arg, default=(3, 4))
    parser.add_argument("--trials", type=challenges_arg, default=5, help="trials per seed and batch size")
    parser.add_argument("--seeds", type=challenges_arg, default=3)
    parser.add_argument("--chain-length", type=challenges_arg, default=DEFAULT_CHAIN_LENGTH)
    parser.add_argument("--inner-chain-length", type=challenges_arg, default=DEFAULT_INNER_CHAIN_LENGTH)
    parser.add_argument("--time-limit-ms", type=positive_milliseconds, help="override the calibrated batch deadline")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    args = parser.parse_args()
    import matplotlib

    matplotlib.use("Agg")
    plots, csv_dir = args.output_dir / "plots", args.output_dir / "csv"
    plots.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)
    for stage in sorted(set(args.stage)):
        all_rows = []
        for k in (None,) if stage == 3 else sorted(set(args.k)):
            rows = []
            description = "PoS 3" if k is None else f"PoS 4, k = {k}"
            for n_bits in sorted(set(args.n_bits)):
                rows.extend(collect(n_bits, k, args.seeds, args.trials,
                                    args.chain_length, args.inner_chain_length, args.time_limit_ms))
                print(f"{description}, N = {1 << n_bits:,} complete", flush=True)
            suffix = "" if k is None else f"-k{k}"
            path = plots / f"pos{stage}-nested-hellman{suffix}.png"
            draw_comparison(rows, path, time_limit_ms=args.time_limit_ms)
            print(f"Plot: {path}", flush=True)
            all_rows.extend(rows)
        table = csv_dir / f"pos{stage}-nested-hellman.csv"
        with table.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=asdict(all_rows[0]).keys())
            writer.writeheader()
            writer.writerows(asdict(row) for row in all_rows)
        print(f"CSV: {table}")


if __name__ == "__main__":
    main()
