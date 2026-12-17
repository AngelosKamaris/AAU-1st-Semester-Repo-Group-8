"""Pick the deadline tau, batch size k and threshold q from the sweep CSV.

Rule (decided before looking at the numbers):
  1. The honest prover must pass at least HONEST_MIN of the batches (completeness).
  2. Each stage is tuned only against the attacks it was DESIGNED to stop (TARGETS):
     Stage 2 against the Stage 1 attacks, Stage 3 against those and Hellman,
     Stage 4 against all of those and nested Hellman. Among the
     settings from step 1, pick the one where the strongest TARGET attack passes least.
     The strongest attack is the cheater setting (p, L, budget) with the highest pass rate,
     because a real cheater would choose it. Attacks that store as much as the honest
     prover or more are left out: they offer no storage advantage.
  3. The deadline is per challenge (DEADLINE_PER_CHALLENGE_MS), so every batch size gets the
     same time per answer. Ties: prefer the smallest k (cheaper for the verifier).
  4. Every attack, including the new one each stage introduces, is then reported at the
     chosen setting (the per-attack breakdown, for Table 7).

The choice is made on the CALIBRATION seeds only, and the result is then reported on the
remaining EVALUATION seeds, so the reported numbers are not the ones we tuned on.

    python -m experiments.pick_params                      # reads csv/sweep.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from math import ceil
from pathlib import Path

from experiments.thresholds import PLOTS_DIR

# Deadline per challenge: a batch of k challenges gets k * this many ms, so a bigger batch
# gets proportionally more time. 0.05 ms per challenge = 5 ms for a batch of 100.
DEADLINE_PER_CHALLENGE_MS = (0.05,)
PAIRED_THRESHOLDS = (0.4, 0.45, 0.5, 0.52, 0.54, 0.56, 0.58, 0.6)
THRESHOLDS = {"simple": (1.0,), "paired": PAIRED_THRESHOLDS, "nested": PAIRED_THRESHOLDS}  # q as a share of k
CALIBRATION_SEEDS = {1, 2, 3}
HONEST_MIN = 0.99
# Batch sizes each stage may choose from (None = every k in the CSV). Stage 2 is fixed at 100.
STAGE_BATCH_SIZES = {2: (100,), 3: (500,), 4: (500,)}
TARGETS = {2: {"partial", "timestorage"}, 3: {"partial", "timestorage", "hellman"},
           4: {"partial", "timestorage", "hellman", "nestedhellman"}}


def load(path: Path) -> dict[tuple, list[dict]]:
    """Group batch rows by (scheme, n_bits, k, prover setting)."""
    groups = defaultdict(list)
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            key = (row["scheme"], int(row["n_bits"]), int(row["k"]),
                   row["prover"], row["fraction"], row["chain_length"], row["query_budget"])
            groups[key].append(row)
    return groups


def pass_rate(rows: list[dict], seeds: set[int] | None, tau: float | None, required: int) -> float | None:
    chosen = [r for r in rows if seeds is None or int(r["seed"]) in seeds]
    if not chosen:
        return None
    passed = sum(int(r["correct"]) >= required and (tau is None or float(r["elapsed_ms"]) <= tau) for r in chosen)
    return passed / len(chosen)


def label(key: tuple) -> str:
    _, _, _, prover, fraction, length, budget = key
    parts = [prover] + [f"p={fraction}"] * bool(fraction) + [f"L={length}"] * bool(length)
    return " ".join(parts + [f"budget={budget or 'none'}"] * (prover in ("timestorage",)))


def score(groups, scheme, n_bits, k, tau, q, seeds, targets=None) -> tuple[float, float, str] | None:
    required = ceil(q * k)
    honest = honest_rate = None
    best_attack, best_name = 0.0, "no attack passed"
    for key, rows in groups.items():
        if key[:3] != (scheme, n_bits, k):
            continue
        rate = pass_rate(rows, seeds, tau, required)
        if rate is None:
            continue
        if key[3] == "honest":
            honest_rate = rate
        elif (targets is None or key[3] in targets) \
                and int(rows[0]["storage_bits"]) < int(rows[0]["honest_bits"]) and rate > best_attack:
            best_attack, best_name = rate, label(key)
    if honest_rate is None:
        return None
    return honest_rate, best_attack, best_name


def answer_rate(rows: list[dict], seeds: set[int] | None) -> float:
    """Share of single challenges answered correctly (ignores the deadline and threshold)."""
    chosen = [r for r in rows if seeds is None or int(r["seed"]) in seeds]
    return sum(int(r["correct"]) for r in chosen) / sum(int(r["k"]) for r in chosen)


def breakdown(groups, scheme, n_bits, k, tau, q, seeds) -> list[tuple]:
    """For each attack type: its best batch pass rate, and its best answer rate among the
    settings that store less than the honest prover (how close it gets to the honest prover)."""
    best, accurate = {}, {}
    for key, rows in groups.items():
        if key[:3] != (scheme, n_bits, k) or key[3] == "honest":
            continue
        rate = pass_rate(rows, seeds, tau, ceil(q * k))
        if rate is None:
            continue
        storage = int(rows[0]["storage_bits"]) / int(rows[0]["honest_bits"])
        if key[3] not in best or rate > best[key[3]][0]:
            best[key[3]] = (rate, label(key), storage)
        answers = answer_rate(rows, seeds)
        if storage < 1 and (key[3] not in accurate or answers > accurate[key[3]][0]):
            accurate[key[3]] = (answers, label(key), storage)
    result = []
    for name, (rate, setting, storage) in sorted(best.items()):
        answers, answer_setting, answer_storage = accurate.get(name, (None, "-", None))
        result.append((name, rate, setting if rate > 0 else "none passed", storage,
                       answers, answer_setting, answer_storage))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--csv-path", type=Path, default=PLOTS_DIR.parent / "csv" / "sweep.csv")
    parser.add_argument("--summary-path", type=Path, default=PLOTS_DIR.parent / "csv" / "chosen_params.csv")
    args = parser.parse_args()
    groups = load(args.csv_path)
    evaluation = {int(r["seed"]) for rows in groups.values() for r in rows} - CALIBRATION_SEEDS
    summary, attacks = [], []

    # Stage 1: nothing to tune (k = 1, untimed). Just report each prover.
    print("Stage 1 (k = 1, untimed): pass rate on all seeds")
    for key, rows in sorted(groups.items()):
        if key[0] == "simple" and key[2] == 1:
            print(f"  N = 2^{key[1]:<2} {label(key):38} {pass_rate(rows, None, None, 1):6.1%}")

    for stage, scheme in ((2, "simple"), (3, "paired"), (4, "nested")):
        print(f"\nStage {stage}: chosen on seeds {sorted(CALIBRATION_SEEDS)}, reported on seeds {sorted(evaluation)}")
        for n_bits in sorted({key[1] for key in groups if key[0] == scheme}):
            candidates = []
            allowed = STAGE_BATCH_SIZES[stage]
            for k in sorted({key[2] for key in groups if key[0] == scheme and key[2] > 1
                             and (allowed is None or key[2] in allowed)}):
                for per_challenge in DEADLINE_PER_CHALLENGE_MS:
                    tau = round(per_challenge * k, 6)
                    for q in THRESHOLDS[scheme]:
                        result = score(groups, scheme, n_bits, k, tau, q, CALIBRATION_SEEDS, TARGETS[stage])
                        if result and result[0] >= HONEST_MIN:
                            candidates.append((result[1], k, -tau, tau, q))
            if not candidates:
                print(f"  N = 2^{n_bits}: no setting lets the honest prover pass {HONEST_MIN:.0%}")
                continue
            _, k, _, tau, q = min(candidates)
            honest, attack, name = score(groups, scheme, n_bits, k, tau, q, evaluation or None, TARGETS[stage])
            print(f"  N = 2^{n_bits:<2} k = {k:<3} tau = {tau:g} ms  q = {ceil(q * k)}/{k}  ->  "
                  f"honest {honest:.1%}, strongest target attack {attack:.1%} ({name})")
            summary.append((stage, n_bits, k, tau, ceil(q * k), honest, attack, name))
            honest_answers = answer_rate(groups[(scheme, n_bits, k, "honest", "", "", "")], evaluation or None)
            print(f"      honest answers {honest_answers:.1%} of single challenges")
            for (attack_name, rate, setting, storage, answers, answer_setting,
                 answer_storage) in breakdown(groups, scheme, n_bits, k, tau, q, evaluation or None):
                note = "  (stores more than honest)" if storage >= 1 else ""
                print(f"      {attack_name:14} {rate:6.1%}  best: {setting} ({storage:.0%} storage){note}")
                if answers is not None:
                    print(f"      {'':14} answers {answers:.1%} at best ({answer_setting}, {answer_storage:.0%} storage)")
                attacks.append((stage, n_bits, attack_name, rate, setting, round(storage, 3),
                                None if answers is None else round(answers, 4), answer_setting,
                                None if answer_storage is None else round(answer_storage, 3)))

    args.summary_path.parent.mkdir(parents=True, exist_ok=True)
    with args.summary_path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("stage", "n_bits", "k", "deadline_ms", "required_correct",
                         "honest_pass", "strongest_attack_pass", "strongest_attack"))
        writer.writerows(summary)
    attacks_path = args.summary_path.with_name(args.summary_path.stem + "_attacks.csv")
    with attacks_path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("stage", "n_bits", "attack", "pass_rate", "best_setting", "storage_vs_honest",
                         "best_answer_rate", "answer_rate_setting", "answer_rate_storage"))
        writer.writerows(attacks)
    print(f"\nSummary CSV: {args.summary_path}\nPer-attack CSV: {attacks_path}")


if __name__ == "__main__":
    main()
