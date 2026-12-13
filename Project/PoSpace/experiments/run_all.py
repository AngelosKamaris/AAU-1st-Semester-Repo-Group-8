"""Generate every PoS 1, 2, and 3 experiment plot."""

import argparse
import subprocess
import sys
from pathlib import Path

from experiments.thresholds import PLOTS_DIR, STORAGE_FRACTIONS
from experiments.time_storage import run as measure_single_challenges
from pos import PoSParams, Verifier
from pos.provers import HonestProver, PartialStorageProver, TimeStorageProver
from pos.schemes import SimpleScheme


def draw_pos1(path: Path, challenges: int) -> None:
    from matplotlib import pyplot as plt
    from matplotlib.ticker import PercentFormatter

    scheme = SimpleScheme(PoSParams(n_bits=12, seed=1))
    honest = measure_single_challenges(HonestProver(scheme), Verifier(scheme, rng_seed=1), challenges)
    figure, (coverage, work) = plt.subplots(1, 2, figsize=(9, 4), layout="constrained")
    for label, prover_type in (("Partial storage", PartialStorageProver), ("Time/storage", TimeStorageProver)):
        rows = [
            measure_single_challenges(prover_type(scheme, share, rng_seed=1),
                                      Verifier(scheme, rng_seed=1), challenges)
            for share in STORAGE_FRACTIONS
        ] + [honest]
        storage = [row["storage"] / honest["storage"] for row in rows]
        coverage.plot(storage, [row["passed"] for row in rows], "o-", label=label)
        work.plot(storage, [row["calls"] for row in rows], "o-", label=label)
    for axis in (coverage, work):
        axis.set_xlabel("Storage retained (% of honest plot)")
        axis.xaxis.set_major_formatter(PercentFormatter(1))
        axis.grid(alpha=0.2)
    coverage.set_ylabel("Challenges answered correctly (%)")
    coverage.yaxis.set_major_formatter(PercentFormatter(1))
    coverage.legend()
    work.set_ylabel("Mean online hash calls per challenge")
    figure.suptitle(f"PoS 1 · N = {scheme.params.N:,} · {challenges} untimed challenges per prover")
    figure.savefig(path, dpi=160)
    plt.close(figure)
    print(f"Plot: {path}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent,
                        help="parent directory for plots/ and csv/")
    parser.add_argument("--quick", action="store_true", help="use smaller samples to verify the plots")
    args = parser.parse_args()

    try:
        import matplotlib
    except ModuleNotFoundError:
        parser.exit(1, "Install Matplotlib in the active environment with python -m pip install matplotlib.\n")
    matplotlib.use("Agg")

    output = args.output_dir.resolve()
    plots = output / "plots"
    csv = output / "csv"
    plots.mkdir(parents=True, exist_ok=True)
    draw_pos1(plots / "pos1-storage.png", 30 if args.quick else 300)

    quick_trials = ("--trials", "1") if args.quick else ()
    quick_chains = ("--seeds", "1", "--trials", "1", "--chain-length", "1", "4") if args.quick else ()
    experiments = (
        ("experiments.thresholds", "--stage", "2", "--output-dir", str(plots),
         "--csv-path", str(csv / "pos2-fixed-storage.csv"), *quick_trials),
        ("experiments.hellman_storage", "--output-dir", str(output), *quick_chains),
        ("experiments.thresholds", "--stage", "3", "--output-dir", str(plots),
         "--csv-path", str(csv / "pos3-fixed-storage.csv"), *quick_trials),
        ("experiments.paired_hellman", "--output-dir", str(output), *quick_chains),
        ("experiments.tradeoffs", "--output-dir", str(plots)),
    )
    for module, *options in experiments:
        print(f"\nRunning {module} {' '.join(options)}", flush=True)
        subprocess.run([sys.executable, "-m", module, *options], check=True)
    print(f"\nPlots: {plots}\nCSVs: {output / 'csv'}")


if __name__ == "__main__":
    main()
