# Proof of Space — Stages 1–3

A Python demo of three proof-of-space constructions based on truncated BLAKE2b.

**Contents**
1. [Group workflow](#1-group-workflow-mandatory-so-we-dont-mess-up-anything-)
2. [Setup](#2-setup)
3. [Quick start](#3-quick-start)
4. [Plot and verification](#4-plot-and-verification)
5. [Storage experiments](#5-storage-experiments)
6. [Tests](#6-tests)
7. [Timed multiple challenges](#7-timed-multiple-challenges)
8. [Paired-input proofs](#8-paired-input-proofs)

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
| PoS 2 | `python main.py --stage 2 --n-bits 12 --challenges 25 --trials 20` | All answers correct within one 5 ms batch window |
| PoS 3 | `python main.py --stage 3 --n-bits 12 --challenges 100 --trials 20` | Report coverage. Set `--threshold` to score proof acceptance |

`python main.py` runs the honest PoS 3 prover. Use `--seed` (or
`--seed-f`) to set the plot seed, `--seed-g` to set the PoS 3 pair-hash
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

This command generates every stage's plots.

```bash
python -m experiments.run_all
```

This runs the timed experiments sequentially and writes ten PNGs to
`Project/Diagramms/PoSpace/plots/` and four supporting CSVs to the neighboring
`csv/` directory. Git ignores both output folders. For a smaller check that
keeps those outputs separate, use a temporary output directory.

```bash
python -m experiments.run_all --quick --output-dir /tmp/pospace-check
```

| Command | Plots |
| --- | --- |
| `python -m experiments.run_all` | All plots below, plus `pos1-storage.png` |
| `python -m experiments.thresholds --stage 2` | `pos2-partial-storage.png`, `pos2-time-storage.png`, `pos2-hellman-fixed-storage.png` |
| `python -m experiments.hellman_storage` | `pos2-hellman-full-coverage.png` |
| `python -m experiments.thresholds --stage 3` | `pos3-partial-storage.png`, `pos3-time-storage.png`, `pos3-hellman-fixed-storage.png` |
| `python -m experiments.paired_hellman` | `pos3-hellman-full-coverage.png` |
| `python -m experiments.tradeoffs` | `pos1-pos2-pos3-tradeoffs.png` |

The trade-off chart redraws the asymptotic guides from
[Figure 1](https://eprint.iacr.org/2017/893.pdf#page=4) and puts them beside
measured full-coverage Hellman and honest-prover points at N = 4,096.
`S` is retained packed storage in bits, including the PoS 3 pair
catalogue. `T` is mean online hash calls per challenge. Honest lookups
with zero hash calls appear at exponent zero. PoS 1 and 2 share their
measurements because the stages use the same hash inversion and
the chart measures work per challenge.

The PoS 1 storage experiments also print tables in the terminal.

```bash
python -m experiments.partial_storage --n-bits 12 --challenges 300
python -m experiments.time_storage --n-bits 12 --challenges 300
```

The partial-storage prover answers from the entries it retains. On a
miss, the time/storage prover searches for an answer. In PoS 1 and 2 it
skips inputs already in its table. In PoS 3 it rebuilds candidate pairs.
[Time/storage diagram](../Diagramms/TimeStorageAttack.svg)

## 6. Tests

```bash
python -m unittest discover tests
```

## 7. Timed multiple challenges

PoS 2 samples distinct reachable outputs uniformly, sends the challenges
together, and times the prover's complete submission. Use `--verbose` to
print every answer. Use `--threshold` to relax the default all-correct rule,
`--time-limit-ms` to change the batch window, and `--online-query-budget`
to cap the number of online hash evaluations per challenge.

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

The full-coverage experiment sweeps chain lengths 1, 4, 8, and 16. It
measures packed storage and timed proof acceptance at N = 256, 4,096,
and 65,536, with batches of 10, 25, 50, and 100 challenges. Use
`--chain-length 2 4 8` to supply a different sweep.

## 8. Paired-input proofs

PoS 3 groups inputs by `f(x)` and hashes ordered pairs from complementary
buckets with `g`. The honest plot keeps one pair per distinct `g` output.
The verifier samples uniformly from the full output domain, so some
challenges have no valid pair even with an honest plot.

```bash
python main.py --stage 3 --n-bits 12 --challenges 100 --trials 10 --challenge-seed 42
python main.py --stage 3 --prover hellman --n-bits 12 --chain-length 8 --trials 10
```

PoS 3 sends all challenges for a trial in one batch. Use
`--threshold 5 --challenges 10` to require five valid answers. The demo
is untimed by default. If you supply `--time-limit-ms`, it applies to the
complete batch submission. In the PoS 3 plotting experiments, a batch
passes if at least half of its answers are correct and the whole
submission arrives within 0.05 ms.

### Hellman on paired inputs

PoS 3 reuses the single-table Hellman search. A chain state indexes a
catalogue of valid ordered pairs. Each step computes `g(pair)` and reduces
the result modulo the catalogue size. The prover checks the original hash
output before returning a pair.

The reported packed storage includes both the pair catalogue and the
chain table. Full coverage means recovering every challenge that has a
valid pair. A fixed budget must fit the catalogue before it can store any
chains.

### Reading the plots

The fixed-storage plots show proof acceptance and mean answer accuracy at
25%, 50%, and 75% of honest packed storage. The timed plots use one
0.05 ms deadline for the complete batch. Time/storage and Hellman have
a 128-evaluation budget per challenge. Correct answers still count
toward answer accuracy if a batch arrives late.

The full-coverage Hellman plots show storage relative to the honest plot
and the fraction of complete trials that pass the deadline and answer
threshold. Both charts include the honest prover timed on the same
random batches as the Hellman prover.
