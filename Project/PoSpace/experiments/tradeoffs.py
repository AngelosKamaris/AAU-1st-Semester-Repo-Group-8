"""Compare Figure 1's time–storage guides with measured PoSpace work."""

import argparse
from math import log2
from pathlib import Path
from statistics import mean

from experiments.hellman_storage import CHAIN_LENGTHS
from experiments.thresholds import PLOTS_DIR, sample_batches
from pos import PoSParams, Verifier
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.session import build_prover

N_BITS = 12
PLOT_SEEDS = (1, 2, 3, 4, 5, 6)


def measure(scheme_type: type[SimpleScheme] | type[PairedScheme]) -> dict[int, tuple[float, float]]:
    measurements = {length: [] for length in (0, *CHAIN_LENGTHS)}
    for seed in PLOT_SEEDS:
        scheme = scheme_type(PoSParams(n_bits=N_BITS, seed=seed, seed_g=seed + 1))
        verifier = Verifier(scheme)
        challenges = tuple(sample_batches(verifier, seed, trials=1)[0])
        honest = build_prover(scheme, "honest")
        honest.setup()
        answerable = sum(verifier.check_answer(y, honest.answer(y)) for y in challenges)
        measurements[0].append((honest.storage_bits(), 0))
        for length in CHAIN_LENGTHS:
            prover = build_prover(scheme, "hellman", chain_length=length)
            prover.setup()
            before = prover.queries
            answers = prover.answer_batch(challenges)
            work = prover.queries - before
            correct = sum(verifier.check_answer(y, answer)
                          for y, answer in zip(challenges, answers, strict=True))
            if correct != answerable:
                raise RuntimeError(f"Coverage differs from the honest plot at seed {seed}, chain length {length}")
            measurements[length].append((prover.storage_bits(), work / len(challenges)))
    return {length: (mean(bits for bits, _ in values), mean(calls for _, calls in values))
            for length, values in measurements.items()}


def draw_comparison(path: Path) -> None:
    from matplotlib import pyplot as plt

    figure, (reference, measured) = plt.subplots(1, 2, figsize=(11, 5), layout="constrained")
    reference.set(title="Asymptotic lower-bound guides (Figure 1)", xlim=(-0.03, 1.04), ylim=(-0.03, 1.04))
    reference.plot((0, 1, 1), (1, 1, 0), color="#176539", label=r"Ideal $\max(S,T)\in\Omega(N)$")
    reference.plot((0, 1), (1, 0), color="#c96316", label=r"Simple inversion $ST\in\Omega(N)$")
    reference.plot((1 / 3, 2 / 3, 1), (2 / 3, 2 / 3, 0), color="#428447",
                   label=r"Paired construction $S^2T\in\Omega(N^2)$")
    reference.plot((1 / 4, 5 / 8, 2 / 3), (3 / 4, 3 / 4, 2 / 3), color="#c02d8d",
                   label=r"Three-way collision regime $T\leq N^{3/4}$")
    reference.plot((2 / 3, 7 / 9, 1), (2 / 3, 2 / 3, 0), color="#7130a0",
                   label=r"Nested construction $S^3T\in\Omega(N^3)$")
    reference.set(yticks=(0, 1 / 2, 2 / 3, 3 / 4, 1), yticklabels=("0", "½", "⅔", "¾", "1"))
    reference.legend(fontsize=8, loc="lower left")

    for name, scheme, color in (("PoS 1/2", SimpleScheme, "#c96316"), ("PoS 3", PairedScheme, "#428447")):
        values = measure(scheme)
        x = [log2(values[length][0]) / N_BITS for length in CHAIN_LENGTHS]
        y = [log2(max(1, values[length][1])) / N_BITS for length in CHAIN_LENGTHS]
        measured.plot(x, y, "o-", color=color, label=f"{name} Hellman")
        for length, x_value, y_value in zip(CHAIN_LENGTHS, x, y, strict=True):
            measured.annotate(str(length), (x_value, y_value), xytext=(4, 5),
                              textcoords="offset points", color=color, fontsize=8)
        honest_bits, _ = values[0]
        measured.scatter(log2(honest_bits) / N_BITS, 0, marker="x", s=65,
                         color=color, label=f"{name} honest")
    measured.set(title=f"Measured at N = {2**N_BITS:,} · Point labels show chain length")
    measured.legend(fontsize=8)
    for axis in (reference, measured):
        axis.set(xlabel=r"$\log_N S$ · retained packed bits",
                 ylabel=r"$\log_N T$ · online hash calls per challenge")
        axis.grid(alpha=0.22)
        axis.set_axisbelow(True)
    figure.suptitle("Proof-of-space time and storage")
    figure.supxlabel("Measured T is the mean over six seeds. Work below one hash is displayed at exponent zero.",
                     fontsize=9)
    figure.savefig(path, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR)
    args = parser.parse_args()

    import matplotlib
    matplotlib.use("Agg")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / "pos1-pos2-pos3-tradeoffs.png"
    draw_comparison(path)
    print(f"Plot: {path}")


if __name__ == "__main__":
    main()
