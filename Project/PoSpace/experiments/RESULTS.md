# Results experiments (Stages 1–4)

These three scripts produce the numbers, tables and plots in the Results parts of the report.

| Script | What it does |
|---|---|
| `sweep.py` | Runs every prover (honest and every cheater setting) on the same batches and saves the raw data: one row per batch with correct answers, time, hash calls and storage. No pass/fail yet. |
| `pick_params.py` | Reads the raw data, picks the batch size `b` and threshold `q` with the rule below, and reports how every attack does at those settings. |
| `plot_results.py` | Draws the result plots (answers vs storage, Figure-1 style trade-off, batch acceptance per stage). |

## How the settings are picked

- Each stage is tuned only against the attacks it was designed to stop (Stage 2: Stage 1 attacks, Stage 3: + Hellman, Stage 4: + nested Hellman). The new attack of each stage is only measured afterwards.
- The honest prover must pass at least 99% of the batches, and the strongest targeted attack should pass as little as possible.
- Attacks that store as much as the honest prover or more are ignored.
- The deadline is fixed at 0.05 ms per challenge (τ = 0.05·b ms). Stage 2 uses b = 100, Stages 3–4 use b = 500.
- Settings are chosen on seeds 1–3 and reported on seeds 4–6.

## How to rerun

From `Project/PoSpace` (CSVs go to `Project/Diagramms/PoSpace/csv/`, which is not committed):

```
python -m experiments.sweep --schemes simple --csv-path ../Diagramms/PoSpace/csv/sweep_stage1_2.csv
python -m experiments.sweep --schemes paired --batch-sizes 25 100 250 500 1000 --csv-path ../Diagramms/PoSpace/csv/sweep_stage3.csv
python -m experiments.sweep --schemes nested --batch-sizes 25 100 250 500 1000 --csv-path ../Diagramms/PoSpace/csv/sweep_stage4.csv
```

Combine the three CSVs into `sweep_all.csv` (same header, rows appended), then:

```
python -m experiments.pick_params --csv-path ../Diagramms/PoSpace/csv/sweep_all.csv --summary-path ../Diagramms/PoSpace/csv/chosen_params.csv
python -m experiments.plot_results
```

The full run takes about 1.5 hours on a laptop (Stage 4 is the slowest). Timing results, and so the deadline, depend on the machine: keep it plugged in with nothing else running.

## What we found

- **Stage 1** (one question, no time limit): every cheat works.
- **Stage 2** (b = 100, 5 ms, all correct): partial storage and time-storage pass 0%, but Hellman passes 100% with only 53–71% of the honest storage.
- **Stage 3** (b = 500, 25 ms, 52–58% correct): every cheat that saves storage passes 0–3%, including nested Hellman, which can only use one partner per input and so answers about 47% of challenges (honest: 63%).
- **Stage 4** (same settings): everything still fails, and nested Hellman drops to about 19% of challenges answered.
