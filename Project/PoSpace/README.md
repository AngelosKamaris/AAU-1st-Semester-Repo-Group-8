# Proof of Space — Stages 1–4

A Python demo of proof-of-space constructions based on truncated BLAKE2b.

**Contents**
1. [Group workflow](#1-group-workflow-mandatory-so-we-dont-mess-up-anything-)
2. [Setup](#2-setup)
3. [Quick start](#3-quick-start)
4. [Plot and verification](#4-plot-and-verification)
5. [Storage experiments](#5-storage-experiments)
6. [Tests](#6-tests)
7. [Timed multiple challenges](#7-timed-multiple-challenges)
8. [Paired-input proofs](#8-paired-input-proofs)
9. [Nested proofs](#9-nested-proofs)

---

## 1. Group workflow (mandatory so we don't mess up anything :)

> **Rule: never commit directly to `main`.**
> Every change goes on its own branch and reaches `main` through a pull request that at least one other group member has looked at.

This keeps `main` working at all times, lets the group see every change before it lands, and stops people overwriting each other's work.

First time here? Do the [Setup](#2-setup) first, then come back.

These commands are run from the **repo's top folder** (`AAU-1st-Semester-Repo-Group-8`), not from `Project/PoSpace`.

### Step 1: Start from an up-to-date `main`
```bash
git checkout main
git pull
```
Always do this before creating a new branch, so you start from everyone's latest work.

### Step 2: Create your own branch
```bash
git checkout -b your-name/short-description
```

One branch per task. Keep tasks small so they're quick to review.

### Step 3: Make your changes and test them
Edit the code, then check nothing broke:
```bash
cd Project/PoSpace
python main.py
python -m unittest discover tests
cd ../..
```

### Step 4: Commit
```bash
git status                     # see what changed
git add Project/PoSpace        # add your changes
git commit -m "Add partial storage attack"
```
Write commit messages that say **what** you did, in a few words.
Commit as often as you like. Small commits are easier to follow.

### Step 5: Push your branch to GitHub
First time pushing this branch:
```bash
git push -u origin your-name/short-description
```
After that, just:
```bash
git push
```

### Step 6: Open a pull request
1. Go to the repo on GitHub.
2. Click **Compare & pull request** (yellow banner), or go to
   **Pull requests → New pull request** and choose
   `base: main` ← `compare: your-name/short-description`.
3. Write a short description: what you changed, why, and how to test it.
4. Click **Create pull request** and tell the group in the chat.

### Step 7: Review
- **At least one other group member** reads the changes and runs the code.
- They leave comments, or approve.
- If changes are needed, fix them on the **same branch**, then commit and push again.
  The pull request updates automatically.

### Step 8: Merge into `main`
Once approved, click **Merge pull request → Confirm merge** on GitHub.
Then click **Delete branch** on GitHub (the work is safe in `main` now).

### Step 9: Update your laptop
```bash
git checkout main
git pull
git branch -d your-name/short-description    # delete your local copy of the branch
```

### Keeping your branch up to date
If `main` changed while you were working (someone else merged first), bring
their changes into your branch before opening or merging your pull request:
```bash
git checkout main
git pull
git checkout your-name/short-description
git merge main
```
If Git reports a **conflict**, open the listed files in VS Code. It highlights
the clashing parts and lets you choose **Accept Current**, **Accept Incoming**
or **Accept Both**. Save, then:
```bash
git add .
git commit -m "Merge main into my branch"
git push
```
Not sure how to resolve a conflict? Ask in the group chat before guessing.

### Quick reference

| I want to… | Command |
|---|---|
| See which branch I'm on | `git branch` |
| See what I changed | `git status` |
| Get the latest `main` | `git checkout main` then `git pull` |
| Start a new task | `git checkout -b your-name/task` |
| Save my work | `git add .` then `git commit -m "message"` |
| Upload my branch | `git push` (first time: `git push -u origin your-name/task`) |
| Switch branches | `git checkout branch-name` |
| Undo changes to a file I haven't committed | `git restore path/to/file` |

**Golden rules**
1. Never commit directly to `main`.
2. `git pull` on `main` before starting new work.
3. One task per branch.
4. Run the tests before pushing.
5. Someone else reviews before merging.

---

## 2. Setup

Use Python 3.10 or later. On Linux or macOS, create and activate a virtual
environment from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
cd Project/PoSpace
```

If `.venv` already exists, activate it and enter `Project/PoSpace`. The demo
and unit tests use the standard library. Install Matplotlib before generating
plots.

```bash
python -m pip install matplotlib
```

Run the commands in the remaining sections from `Project/PoSpace`.

## 3. Quick start

| Stage | Example | Default proof check |
| --- | --- | --- |
| PoS 1 | `python main.py --stage 1 --n-bits 12 --trials 20` | One untimed challenge per trial |
| PoS 2 | `python main.py --stage 2 --n-bits 12 --challenges 25 --trials 20` | All answers correct within the calibrated batch deadline |
| PoS 3 | `python main.py --stage 3 --n-bits 12 --challenges 100 --trials 20` | At least half the answers correct within the calibrated batch deadline |
| PoS 4 | `python main.py --stage 4 --k 3 --n-bits 8 --trials 20` | At least half the answers correct within the calibrated batch deadline |

`python main.py` runs the honest PoS 3 prover. Use `--seed` (or
`--seed-f`) to set the plot seed, `--seed-g` to set the PoS 3 and 4 pair-hash
seed, and `--challenge-seed` to reproduce a challenge sequence. Without
a challenge seed, the verifier uses OS-backed randomness.

## 4. Plot and verification

The input domain has `N = 2**n_bits` values. In PoS 1 and 2, the honest
prover evaluates the truncated hash `f` on all inputs and stores one
preimage per distinct output. In PoS 1, the verifier chooses a random input and
challenges the prover with its hash. It verifies the returned preimage by
hashing it.

Storage measurements report the packed table payload in bits or bytes
and exclude Python object overhead. Online evaluation counts exclude
plot construction.

## 5. Storage experiments

Generate the Stage 1 through Stage 4 figures from `Project/PoSpace`. The quick
run uses fewer trials and keeps all three domain sizes (`2^12`, `2^14`, and
`2^16`). Omit `--quick` for the default sample sizes.

```bash
python -m experiments.run_all --quick --nested-time-limit-ms 5
```

The PoS 2 and PoS 3 storage panels show the fraction of complete batches
accepted. PoS 2 requires every answer to be correct. PoS 3 and PoS 4
require at least half, rounded up. Changing the batch size updates the
required count. For batches of 10, 25, 50, and 100 the cutoff is
10, 25, 50, and 100 in PoS 2 and 5, 13, 25, and 50 in PoS 3 and 4.

Compare the PoS 2 plots `pos2-hellman-full-coverage.png` and
`pos2-time-storage.png` for the two provers' batch acceptance. Both use a
5 ms batch deadline and a 128-hash online budget per challenge. The
full-coverage Hellman sweep starts at two steps per chain. The default
lengths are 2, 4, 8, and 16, and the quick run uses 2 and 4.

The PoS 3 and PoS 4 Nested Hellman comparisons include the honest prover,
single-table Hellman, and Nested Hellman with unrestricted and 50% storage
budgets. They use `N = 2^12`, `2^14`, and `2^16`, with depths 3 and 4
for PoS 4. Run this command to regenerate those figures and CSVs with
three seeds and five trials per setting.

```bash
python -m experiments.nested_hellman --stage 3 4 --n-bits 12 14 16 --k 3 4 --seeds 3 --trials 5 --time-limit-ms 5
```

All provers in the Nested Hellman comparison get the same batches of 10, 25, 50, and 100 distinct
challenges drawn from the full output domain. A proof passes when at least
half the answers verify and the batch arrives within the deadline. The
calibrated deadline is 10 × τ × challenge count. The runner estimates τ from
the median of successful honest single-challenge submissions across 101
calibration samples and uses miss timings if none succeed. The commands
above use the same fixed 5 ms allowance for both PoS 3 and PoS 4, so
the comparison uses one timing rule as well as one correctness rule.

The `pos3-nested-hellman.png` and `pos4-nested-hellman-k*.png` figures
show packed storage, valid answers, and accepted batches. The CSVs also record the share of reachable challenges covered by Nested
Hellman, setup and online hash counts, batch timings, and the deadline.
The figures and CSV go to the `plots/` and `csv/` directories under
`Project/Diagramms/PoSpace/`. Use `--output-dir` to choose another location.

## 6. Tests

```bash
python -m unittest discover tests
```

## 7. Timed multiple challenges

PoS 2 samples distinct reachable outputs uniformly, sends the challenges
together, and times the prover's complete submission. Use `--verbose` to
print every answer. PoS 2 requires every answer to verify, including when
you change the batch size with `--challenges`.
Stages 2–4 default to 10 × τ × challenge count using the honest calibration
described above. Use `--time-limit-ms` to supply a total batch deadline or
`--ms-per-challenge` to set the allowance directly per challenge. Use `--online-query-budget` to
cap the number of online hash evaluations per challenge.

### Hellman chains

The Hellman prover stores each chain's starting input and endpoint.
Several chains can share an endpoint, so it keeps every start for that
endpoint. It replays candidate chains until it finds an input that hashes
to the original challenge.

Without `--fraction`, it keeps chains that add new answers until every
reachable challenge is covered. It reports the packed storage used
relative to the honest plot. Use `--fraction` to test a fixed budget and
`--chain-length` to choose the number of steps. A covered challenge can
still miss an online query cap or a batch deadline.

```bash
python main.py --stage 2 --prover hellman --n-bits 12 --challenges 50 \
  --chain-length 8 --trials 10 --challenge-seed 1
```

## 8. Paired-input proofs

PoS 3 groups inputs by `f(x)` and hashes ordered pairs from complementary
buckets with `g`. The honest plot keeps one pair per distinct `g` output.
The verifier samples uniformly from the full output domain, so some
challenges have no valid pair even with an honest plot.

```bash
python main.py --stage 3 --n-bits 12 --challenges 100 --trials 10 --challenge-seed 42
python main.py --stage 3 --prover hellman --n-bits 12 --chain-length 8 --trials 10
```

PoS 3 sends all challenges for a trial in one batch. For example,
`--challenges 25` requires at least 13 valid answers within the deadline.

### Hellman on paired inputs

PoS 3 reuses the single-table Hellman search. A chain state indexes a
catalogue of valid ordered pairs. Each step computes `g(pair)` and reduces
the result modulo the catalogue size. The prover checks the original hash
output before returning a pair.

The reported packed storage includes both the pair catalogue and the
chain table. Full coverage means recovering every challenge that has a
valid pair. A fixed budget must fit the catalogue before it can store any
chains.

The figures measure finite batch acceptance under a wall-clock deadline.
The paper's paired construction instead bounds the trade-off between advice
bits and online oracle queries for a given inversion success probability.
In this experiment the full-coverage Hellman prover can retain a catalogue
that uses more packed storage than the honest plot.
[Theorem 2](https://eprint.iacr.org/2017/893.pdf#page=14)

## 9. Nested proofs

Stage 4 uses a configurable nesting parameter `k` (default 3). At each
level it joins child witnesses with complementary outputs and distinct
anchors, then hashes the ordered anchors with a separate hash tag for that
level. An anchor is the first input in a witness. Stage 4 with `k=2` uses
the same plot as Stage 3, and `k=1` uses the base inversion plot.

```bash
python main.py --stage 4 --k 3 --n-bits 8 --challenge-seed 42
python main.py --stage 4 --k 4 --n-bits 8 --prover partial --fraction 0.5
python main.py --stage 4 --k 3 --n-bits 12 --prover nestedhellman --challenge-seed 42
```

Stage 4 supports the honest, partial-storage, time/storage, Hellman, and
Nested Hellman provers. The single-table Hellman prover stores a witness
catalogue and counts it against its storage budget. Nested Hellman stores
a chain table at each level and reconstructs witnesses during the online
search. It follows one witness per anchor at each level, so even an
unrestricted plot can recover only a subset of the honest plot's
reachable challenges. Use `--inner-chain-length` for the lower levels
and `--chain-length` for the outermost level.

The verifier samples uniformly over the output domain. At least half the
answers in each batch must be valid, rounded up. Use `--time-limit-ms` to
override the calibrated deadline. Each expanded witness has
`2^(k-1)` input positions.

The demo follows the nesting idea in
[Section 1.1](https://eprint.iacr.org/2017/893.pdf#page=4), using the
same seeded hashes and multiple possible partners as Stage 3. The paper
outlines the general trade-off in its oracle model.
