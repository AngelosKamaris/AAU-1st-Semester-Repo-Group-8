"""Draw the result plots from the sweep CSVs in this folder.

    python -m experiments.plot_results               # N = 2^16, writes three PNG files
    python -m experiments.plot_results --n-bits 14

Reads the CSVs from Project/Diagramms/PoSpace/csv/ (where sweep.py and pick_params.py
write them) and saves the PNGs in the same folder.

Plots:
  1. answers_vs_storage.png  How many challenges each cheat answers for the storage it keeps.
  2. tradeoff_figure1.png    Measured attacks on the time-storage plane, styled like
                             Figure 1 of Abusalah et al. (log_N S against log_N T).
  3. batch_acceptance.png    Share of batches accepted per stage at the chosen settings.

Only uses matplotlib (pip install matplotlib).
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from math import log2
from pathlib import Path

FILES = {"simple": "sweep_stage1_2.csv", "paired": "sweep_stage3.csv", "nested": "sweep_stage4.csv"}
STAGES = {2: ("simple", 100), 3: ("paired", 500), 4: ("nested", 500)}     # stage: (scheme, k)
DEADLINE_PER_CHALLENGE_MS = 0.05
EVALUATION_SEEDS = {4, 5, 6}
COLORS = {"partial": "#8c510a", "timestorage": "#b2182b", "hellman": "#1b7837",
          "nestedhellman": "#762a83", "honest": "#333333"}
NAMES = {"partial": "Partial storage", "timestorage": "Time-storage", "hellman": "Hellman",
         "nestedhellman": "Nested Hellman", "honest": "Honest"}
MARKERS = {2: "o", 3: "s", 4: "^"}


def load(folder: Path, n_bits: int) -> dict[str, list[dict]]:
    rows = {}
    for scheme, name in FILES.items():
        path = folder / name
        if not path.exists():
            print(f"skipping {name} (not found)")
            continue
        with path.open(newline="") as handle:
            rows[scheme] = [r for r in csv.DictReader(handle)
                            if r["scheme"] == scheme and int(r["n_bits"]) == n_bits]
    return rows


def settings(rows: list[dict], k: int, evaluation_only: bool = True) -> dict[tuple, dict]:
    """Average each prover setting over its batches of size k."""
    seeds = {int(r["seed"]) for r in rows}
    use = EVALUATION_SEEDS if evaluation_only and EVALUATION_SEEDS <= seeds else seeds
    totals = defaultdict(lambda: defaultdict(float))
    for r in rows:
        if int(r["k"]) != k or int(r["seed"]) not in use:
            continue
        key = (r["prover"], r["fraction"], r["chain_length"], r["query_budget"])
        t = totals[key]
        t["batches"] += 1
        t["correct"] += int(r["correct"])
        t["asked"] += k
        t["calls"] += int(r["online_calls"])
        t["storage"] += int(r["storage_bits"]) / int(r["honest_bits"])
        t["elapsed"] += float(r["elapsed_ms"])
        t["ms"] = DEADLINE_PER_CHALLENGE_MS * k
        t.setdefault("passed", 0.0)
        t.setdefault("_rows", [])
        t["_rows"].append(r)
    result = {}
    for key, t in totals.items():
        result[key] = {
            "answers": t["correct"] / t["asked"],
            "calls": t["calls"] / t["asked"],
            "storage": t["storage"] / t["batches"],
            "rows": t["_rows"],
        }
    return result


def pass_rate(rows: list[dict], k: int, required: int) -> float:
    deadline = DEADLINE_PER_CHALLENGE_MS * k
    return sum(int(r["correct"]) >= required and float(r["elapsed_ms"]) <= deadline for r in rows) / len(rows)


def plot_answers_vs_storage(data, n_bits, path):
    from matplotlib import pyplot as plt
    figure, axes = plt.subplots(1, 3, figsize=(13, 4.4), sharey=True, layout="constrained")
    for axis, stage in zip(axes, (2, 3, 4)):
        scheme, k = STAGES[stage]
        axis.plot((0, 1), (0, 1), color="#999999", linestyle="--", linewidth=1,
                  label="Keeping part of the plot")
        axis.scatter(1, 1, color=COLORS["honest"], marker="*", s=140, zorder=3, label="Honest")
        if scheme in data:
            measured = settings(data[scheme], k)
            honest = measured[("honest", "", "", "")]["answers"]
            shown = set()
            # Uncapped time-storage is left out: it answers everything but far too slowly.
            order = {"timestorage": 0, "hellman": 1, "nestedhellman": 1, "partial": 2}
            for (prover, fraction, length, budget), values in sorted(
                    measured.items(), key=lambda item: order.get(item[0][0], 3)):
                if prover == "honest" or values["storage"] >= 1 or (prover == "timestorage" and not budget):
                    continue
                hollow = prover == "partial"
                axis.scatter(values["storage"], values["answers"] / honest,
                             facecolor="none" if hollow else COLORS[prover], edgecolor=COLORS[prover],
                             s=60 if hollow else 34, linewidth=1.4 if hollow else 0.5, alpha=0.9,
                             zorder=4 if hollow else 2,
                             label=None if prover in shown else NAMES[prover]
                             + (" (128 evaluations)" if prover == "timestorage" else ""))
                shown.add(prover)
        else:
            axis.text(0.5, 0.5, "no data", ha="center", transform=axis.transAxes)
        axis.set(title=f"Stage {stage}", xlim=(0, 1.05), ylim=(0, 1.08),
                 xlabel="Storage kept (share of honest)")
        axis.grid(alpha=0.25)
    axes[0].set_ylabel("Challenges answered (share of honest)")
    # One shared legend under the panels, so it never hides a point.
    handles = {}
    for axis in axes:
        for handle, text in zip(*axis.get_legend_handles_labels()):
            handles.setdefault(text, handle)
    figure.legend(handles.values(), handles.keys(), loc="outside lower center", ncol=6, fontsize=8)
    figure.suptitle(f"Answers against storage, N = 2^{n_bits} (points above the dashed line beat "
                    "simply keeping part of the plot)", fontsize=10)
    figure.savefig(path, dpi=200)
    plt.close(figure)


def plot_tradeoff(data, n_bits, path):
    from matplotlib import pyplot as plt
    figure, axis = plt.subplots(figsize=(6.4, 6), layout="constrained")
    x = [i / 100 for i in range(0, 101)]
    axis.plot((0, 1, 1), (1, 1, 0), color="#555555", linewidth=1.2, label=r"Ideal: $\max(S,T) = N$")
    axis.plot(x, [1 - v for v in x], color="#b2182b", linewidth=1.2,
              label=r"Simple inversion: $ST = N$")
    axis.plot([v for v in x if v >= 0.5], [2 - 2 * v for v in x if v >= 0.5], color="#1b7837",
              linewidth=1.2, label=r"Paired construction: $S^2T = N^2$")
    if "simple" in data:
        # Attacks on Stages 1-2 that answer every challenge the honest prover can, measured
        # on single untimed challenges (k = 1) over all seeds.
        measured = settings(data["simple"], 1, evaluation_only=False)
        for (prover, fraction, length, budget), values in sorted(measured.items(),
                                                                 key=lambda item: item[0][2]):
            if prover == "honest" or values["answers"] < 0.99 or values["storage"] >= 1:
                continue
            xs = 1 + log2(values["storage"]) / n_bits
            ys = log2(max(values["calls"], 1)) / n_bits
            color = COLORS[prover]
            axis.scatter(xs, ys, color=color, s=40, zorder=3, edgecolor="white", linewidth=0.5)
            text = f"L={length}" if prover == "hellman" else f"p={float(fraction):.0%}"
            axis.annotate(text, (xs, ys), xytext=(-30, 4), textcoords="offset points",
                          fontsize=7, color=color)
        axis.scatter([], [], color=COLORS["hellman"], label="Hellman, Stage 1-2 (measured)")
        axis.scatter([], [], color=COLORS["timestorage"], label="Time-storage, Stage 1-2 (measured)")
    axis.scatter(1, 0, color=COLORS["honest"], marker="*", s=140, zorder=3, label="Honest")
    axis.set(xlim=(-0.02, 1.04), ylim=(-0.02, 1.04),
             xlabel=r"$\log_N S$  (storage, relative to honest $=1$)",
             ylabel=r"$\log_N T$  (hash evaluations per challenge)",
             title=f"Measured trade-offs, N = 2^{n_bits}")
    axis.grid(alpha=0.25)
    axis.legend(fontsize=8, loc="lower left")
    figure.savefig(path, dpi=200)
    plt.close(figure)


def plot_batch_acceptance(data, n_bits, required, path):
    from matplotlib import pyplot as plt
    provers = ("honest", "partial", "timestorage", "hellman", "nestedhellman")
    stages = (1, 2, 3, 4)
    values = {p: [] for p in provers}
    for stage in stages:
        if stage == 1:
            scheme, k = "simple", 1
        else:
            scheme, k = STAGES[stage]
        best = {p: None for p in provers}
        excluded = set()
        if scheme in data:
            for (prover, *_), entry in settings(data[scheme], k, evaluation_only=stage != 1).items():
                if prover not in best:
                    continue
                if prover != "honest" and entry["storage"] >= 1:
                    excluded.add(prover)
                    continue
                if stage == 1:
                    rate = entry["answers"]
                else:
                    rate = pass_rate(entry["rows"], k, required[stage])
                best[prover] = rate if best[prover] is None else max(best[prover], rate)
        for p in provers:
            values[p].append("more" if best[p] is None and p in excluded else best[p])
    figure, axis = plt.subplots(figsize=(9, 4.2), layout="constrained")
    width = 0.16
    for i, p in enumerate(provers):
        xs = [s + (i - 2) * width for s in range(len(stages))]
        ys = [v * 100 if isinstance(v, float) else 0 for v in values[p]]
        axis.bar(xs, ys, width, color=COLORS[p], label=NAMES[p])
        for x, v in zip(xs, values[p]):
            if v is None:
                text = "n/a"
            elif v == "more":
                text = "stores more than honest"
            elif v < 0.005:
                text = "0%"
            else:
                continue
            axis.text(x, 1.5, text, ha="center", va="bottom", fontsize=6.5, color=COLORS[p], rotation=90)
    axis.set(xticks=range(len(stages)), xticklabels=[f"Stage {s}" for s in stages],
             ylabel="Accepted (%)", ylim=(0, 105),
             title=f"Best acceptance per attack (only attacks storing less than honest), N = 2^{n_bits}")
    axis.grid(axis="y", alpha=0.25)
    axis.legend(fontsize=8, ncol=5, loc="upper center", bbox_to_anchor=(0.5, -0.1))
    figure.savefig(path, dpi=200)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n-bits", type=int, default=16, choices=(12, 14, 16))
    parser.add_argument("--folder", type=Path,
                        default=Path(__file__).resolve().parents[2] / "Diagramms" / "PoSpace" / "csv")
    args = parser.parse_args()
    data = load(args.folder, args.n_bits)
    # Required correct answers per stage, from chosen_params.csv.
    required = {2: 100, 3: 270, 4: 280}
    chosen = args.folder / "chosen_params.csv"
    if chosen.exists():
        with chosen.open(newline="") as handle:
            for r in csv.DictReader(handle):
                if int(r["n_bits"]) == args.n_bits:
                    required[int(r["stage"])] = int(r["required_correct"])
    suffix = f"_N{args.n_bits}"
    plot_answers_vs_storage(data, args.n_bits, args.folder / f"answers_vs_storage{suffix}.png")
    plot_tradeoff(data, args.n_bits, args.folder / f"tradeoff_figure1{suffix}.png")
    plot_batch_acceptance(data, args.n_bits, required, args.folder / f"batch_acceptance{suffix}.png")
    print("Wrote answers_vs_storage, tradeoff_figure1 and batch_acceptance PNGs"
          f" for N = 2^{args.n_bits}")


if __name__ == "__main__":
    main()
