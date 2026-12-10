"""Experiment: the simple time-storage attack.

Cheaters brute-force whenever the answer is not stored, so they always pass but pay in hash calls and time. 
Every prover is measured over several indep. seeds and domain sizes N, and the results are summarised in one figure and a CSV.

Run from the PoSpace folder:
    python -m experiments.time_storage
    python -m experiments.time_storage --seeds 12 --challenges 100
    python -m experiments.time_storage --replot
"""

import csv, time, argparse
from pathlib import Path
from statistics import mean
from typing import get_type_hints
from dataclasses import asdict, dataclass

from pos.cli import challenges_arg
from pos import PoSParams, Verifier
from pos.schemes import SimpleScheme
from pos.provers import HonestProver, Prover, TimeStorageProver
from experiments.thresholds import DOMAIN_BITS, PLOTS_DIR


FRACTIONS = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9)   # share of the table each cheater keeps
HONEST = "honest"


@dataclass(frozen=True)
class Measurement:
    domain_size: int
    seed: int
    prover: str            # "honest" or the stored share, e.g. "0.25"
    stored_share: float    # configured share (1.0 for honest)
    challenges: int
    storage_bits: int
    honest_bits: int
    entries: int
    passed: int
    avg_calls: float
    max_calls: int
    avg_ms: float

    @property
    def storage_ratio(self) -> float:
        return self.storage_bits / self.honest_bits


def run(prover: Prover, verifier: Verifier, challenges: int) -> tuple[int, float, int, float]:
    """Send `challenges` challenges; return (passed, avg calls, max calls, avg ms)."""
    prover.setup()
    setup_calls = prover.queries
    passed = max_calls = 0
    seconds = 0.0
    for _ in range(challenges):
        y = verifier.new_challenge()
        before = prover.queries
        start = time.perf_counter()
        answer = prover.answer(y)              # only the prover's work is timed
        seconds += time.perf_counter() - start
        max_calls = max(max_calls, prover.queries - before)
        passed += bool(verifier.check(y, answer))
    return passed, (prover.queries - setup_calls) / challenges, max_calls, seconds / challenges * 1000


def measure_seed(n_bits: int, seed: int, challenges: int) -> list[Measurement]:
    scheme = SimpleScheme(PoSParams(n_bits=n_bits, seed=seed))
    provers = [(HONEST, 1.0, HonestProver(scheme))]
    provers += [(f"{p:g}", p, TimeStorageProver(scheme, p, rng_seed=seed)) for p in FRACTIONS]
    rows = []
    honest_bits = 0
    for label, share, prover in provers:
        verifier = Verifier(scheme, rng_seed=seed) # same challenge sequence for every prover
        passed, avg_calls, max_calls, avg_ms = run(prover, verifier, challenges)
        if label == HONEST: honest_bits = prover.storage_bits() # reference for the storage ratio
        rows.append(Measurement(
            scheme.params.N, seed, label, share, challenges, prover.storage_bits(), honest_bits,
            len(prover.plot), passed, avg_calls, max_calls, avg_ms,
        ))
    return rows


def draw_summary(results: dict[int, list[Measurement]], seeds: int, challenges: int, path: Path) -> None:
    """One column per domain size: hash calls vs. storage (top) and time vs. storage (bottom)."""
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    labels = [HONEST, *(f"{p:g}" for p in FRACTIONS)]
    figure, axes = plt.subplots(2, len(results), figsize=(5 * len(results), 8), squeeze=False, layout="constrained")

    def band(ax, x, rows, labs, getter, color, marker, mkrsize, label, shade=True):
        """Plot the mean over seeds as a line, with the min-max range as a band."""
        values = [[getter(r) for r in rows if r.prover == lab] for lab in labs]
        means = [mean(v) for v in values]
        ax.plot(x, means, marker=marker, markersize=mkrsize, color=color, label=label)
        if shade: ax.fill_between(x, [min(v) for v in values], [max(v) for v in values], color=color, alpha=0.18, linewidth=0)
        return means

    for col, (n, rows) in enumerate(results.items()):
        # x position of each prover: mean storage relative to the honest prover
        x = [mean(r.storage_ratio for r in rows if r.prover == lab) for lab in labels]
        order = sorted(range(len(x)), key=x.__getitem__) # draw left to right
        x = [x[i] for i in order]
        labs = [labels[i] for i in order]

        calls, time_ax = axes[0, col], axes[1, col]
        # Bound N - S: the most hash calls a single challenge can need (collisions may stop earlier).
        band(calls, x, rows, labs, lambda r: r.domain_size - r.entries, "gray", "o", 4, "Call bound  N - S", shade=False)
        calls.lines[-1].set(linestyle="--")
        band(calls, x, rows, labs, lambda r: r.max_calls, "tab:red", "o", 4, "Max calls")
        band(calls, x, rows, labs, lambda r: r.avg_calls, "tab:blue", "o", 4, "Avg calls")
        calls.set(title=f"N = {n:,}", ylabel="Hash calls per challenge")

        band(time_ax, x, rows, labs, lambda r: r.avg_ms, "tab:green", "o", 4, "Avg time")
        time_ax.set(ylabel="Avg time per challenge (ms)")

        for ax in (calls, time_ax):
            ax.set_xlabel("Storage (% of honest prover)")
            ax.xaxis.set_major_formatter(PercentFormatter(1))
            ax.set_xlim(-0.03, 1.03)
            ax.grid(alpha=0.3)
        calls.legend()

    figure.suptitle(f"Time/storage attack: mean over {seeds} plot seeds (band = min-max), {challenges} challenges per prover", fontweight='bold', fontsize=14)
    figure.savefig(path, dpi=160)
    plt.close(figure)


def print_results(results: list[Measurement], N: int, n_bits: int, challenges: int) -> None:
    """Print a table of aggregated results for several provers."""

    print(f"\nTime/storage attack (N = 2^{n_bits} = {N:,}, {challenges} challenges each)\n")
    print(f"{'Prover':<26} {'Storage':>8} {'Passed':>7} {'Avg calls':>10} {'Max calls':>10} {'Avg time':>10}")
    print("-" * 80)

    for label in [HONEST, *(f"{p:g}" for p in FRACTIONS)]:
        sel = [r for r in results if r.prover == label]
        if not sel: continue

        total_challenges = sum(r.challenges for r in sel)
        passed = sum(r.passed for r in sel) / total_challenges

        print(f"{label:<26} {mean(r.storage_ratio for r in sel):>7.1%} "
            f"{passed:>7.0%} {mean(r.avg_calls for r in sel):>10.1f} "
            f"{max(r.max_calls for r in sel):>10} {mean(r.avg_ms for r in sel):>7.2f} ms"
        )


def load_results(path: Path) -> dict[int, list[Measurement]]:
    """Rebuild the results from a CSV written by a previous run."""
    types = get_type_hints(Measurement) # converts each CSV string back to its field type
    results: dict[int, list[Measurement]] = {}
    with path.open(newline="", encoding="utf-8") as file:
        for record in csv.DictReader(file):
            row = Measurement(**{key: types[key](value) for key, value in record.items()})
            results.setdefault(row.domain_size, []).append(row)
    return dict(sorted(results.items())) # columns ordered by increasing N


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=challenges_arg, default=12, help="independent plots per domain size")
    parser.add_argument("--challenges", type=challenges_arg, default=100, help="challenges per prover")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    parser.add_argument("--replot", action="store_true",
                        help="redraw the plot from the existing CSV, without rerunning the experiment")
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    plot = args.output_dir / "plots" / "time_storage.png"
    table = args.output_dir / "csv" / "time_storage.csv"
    plot.parent.mkdir(parents=True, exist_ok=True)
    table.parent.mkdir(parents=True, exist_ok=True)

    if args.replot:
        results = load_results(table)
        seeds = len({row.seed for rows in results.values() for row in rows})
        challenges = next(iter(results.values()))[0].challenges
    else:
        results: dict[int, list[Measurement]] = {}
        for bits in DOMAIN_BITS:
            n = 2**bits
            rows = [row for seed in range(1, args.seeds + 1) for row in measure_seed(bits, seed, args.challenges)]
            results[n] = rows
            print_results(rows, n, bits, args.challenges)

        flat = [asdict(row) for rows in results.values() for row in rows]
        with table.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(flat[0]))
            writer.writeheader()
            writer.writerows(flat)

    draw_summary(results, args.seeds, args.challenges, plot)
    print(f"\nPlot: {plot}\nCSV: {table}")


if __name__ == "__main__":
    main()