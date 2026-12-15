"""Generate the experiment plots for PoS 1 through PoS 4."""

import argparse
import subprocess
import sys
from pathlib import Path

from experiments.hellman_storage import CHAIN_LENGTHS
from experiments.thresholds import DOMAIN_BITS, PLOTS_DIR, STORAGE_FRACTIONS
from experiments.time_storage import run as measure_single_challenges
from pos import PoSParams, Verifier
from pos.cli import positive_milliseconds
from pos.provers import HonestProver, PartialStorageProver, TimeStorageProver
from pos.schemes import SimpleScheme


def draw_pos1(path: Path, challenges: int) -> None:
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    figure, axes = plt.subplots(len(DOMAIN_BITS), 2, figsize=(9, 3 * len(DOMAIN_BITS)),
                                layout="constrained")
    for (coverage, work), n_bits in zip(axes, DOMAIN_BITS, strict=True):
        scheme = SimpleScheme(PoSParams(n_bits=n_bits, seed=1))

        def measure(prover):
            passed, calls, _, _ = measure_single_challenges(prover, Verifier(scheme, rng_seed=1), challenges)
            return prover.storage_bits(), passed / challenges, calls

        honest = measure(HonestProver(scheme))
        for label, prover_type in (("Partial storage", PartialStorageProver), ("Time/storage", TimeStorageProver)):
            rows = [
                measure(prover_type(scheme, share, rng_seed=1))
                for share in STORAGE_FRACTIONS
            ] + [honest]
            storage, accuracy, calls = zip(*rows, strict=True)
            retained = [bits / honest[0] for bits in storage]
            coverage.plot(retained, accuracy, "o-", label=label)
            work.plot(retained, calls, "o-", label=label)
        for axis in (coverage, work):
            axis.set_title(f"N = {scheme.params.N:,}")
            axis.set_xticks((*STORAGE_FRACTIONS, 1))
            axis.xaxis.set_major_formatter(PercentFormatter(1))
            axis.grid(alpha=0.2)
        coverage.set_ylabel("Challenges answered correctly")
        coverage.set_ylim(0, 1.05)
        coverage.yaxis.set_major_formatter(PercentFormatter(1))
        work.set_ylabel("Mean online hash calls per challenge")
    for axis in axes[-1]:
        axis.set_xlabel("Storage retained (% of honest plot)")
    figure.legend(*axes[0, 0].get_legend_handles_labels(), loc="outside lower center", ncols=2)
    figure.suptitle(f"PoS 1 · {challenges} untimed challenges per prover and domain")
    figure.savefig(path, dpi=160)
    plt.close(figure)
    print(f"Plot: {path}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent,
                        help="parent directory for plots/ and csv/")
    parser.add_argument("--quick", action="store_true", help="use smaller samples to verify the plots")
    parser.add_argument("--nested-time-limit-ms", type=positive_milliseconds,
                        help="use one fixed batch deadline for the PoS 3 and PoS 4 Nested Hellman comparisons")
    args = parser.parse_args()

    try:
        import matplotlib
    except ModuleNotFoundError:
        parser.exit(1, "Install Matplotlib in the active environment with python -m pip install matplotlib.\n")
    matplotlib.use("Agg")

    output = args.output_dir.resolve()
    plots = output / "plots"
    plots.mkdir(parents=True, exist_ok=True)
    draw_pos1(plots / "pos1-storage.png", 30 if args.quick else 300)

    quick_trials = ("--trials", "1") if args.quick else ()
    quick_chains = ("--seeds", "1", "--trials", "1", "--chain-length", *map(str, CHAIN_LENGTHS[:2])) if args.quick else ()
    quick_nested = ("--seeds", "1", "--trials", "2") if args.quick else ()
    nested_deadline = (() if args.nested_time_limit_ms is None else
                       ("--time-limit-ms", str(args.nested_time_limit_ms)))
    experiments = (
        ("experiments.thresholds", "--stage", "2", "--output-dir", str(plots), *quick_trials),
        ("experiments.hellman_storage", "--output-dir", str(output), *quick_chains),
        ("experiments.thresholds", "--stage", "3", "--output-dir", str(plots), *quick_trials),
        ("experiments.paired_hellman", "--output-dir", str(output), *quick_chains),
        ("experiments.tradeoffs", "--output-dir", str(plots), *(("--quick",) if args.quick else ())),
        ("experiments.nested_hellman", "--output-dir", str(output), *quick_nested, *nested_deadline),
    )
    for module, *options in experiments:
        print(f"\nRunning {module} {' '.join(options)}", flush=True)
        subprocess.run([sys.executable, "-m", module, *options], check=True)
    print(f"\nPlots: {plots}\nCSVs: {output / 'csv'}")


if __name__ == "__main__":
    main()
