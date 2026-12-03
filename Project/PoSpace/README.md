# Proof of Space — Stages 1–2

Stage 2 adds timed repetitions to the single-challenge BLAKE2b scheme.

**Contents**
1. [Group workflow](#1-group-workflow-mandatory-so-we-dont-mess-up-anything-)
2. [Setup](#2-setup)
3. [Quick start](#3-quick-start)
4. [Plot and verification](#4-plot-and-verification)
5. [Storage experiments](#5-storage-experiments)
6. [Tests](#6-tests)
7. [Timed multiple challenges](#7-timed-multiple-challenges)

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

You need:
- **Python 3.9 or newer**: [python.org](https://www.python.org). On Windows, tick **"Add Python to PATH"** during install.
- **Git**: [git-scm.com](https://git-scm.com).
- **VS Code** (recommended) with the **Python** extension by Microsoft.

No packages to install. The code only uses Python's standard library.

**Get the repo (first time only):**
```bash
git clone https://github.com/AngelosKamaris/AAU-1st-Semester-Repo-Group-8
```
If the download keeps failing on a slow connection, use
`git clone --depth 1 <url>` to download only the latest version.

---

## 3. Quick start

Run from `Project/PoSpace` with Python 3:

```bash
python main.py
python main.py --stage 1 --n-bits 12 --trials 20 --seed 1 --challenge-seed 42
```

Stage 1 verifies one untimed challenge per trial. `--trials` controls the
number of trials. `--seed` (also `--seed-f`) sets the public plot seed.
Omit `--challenge-seed` for OS-backed randomness.

## 4. Plot and verification

The prover evaluates all `N = 2**n_bits` inputs. For each fixed-width input it
takes the first `n_bits` of the BLAKE2b digest, keyed by the `f` tag and public
seed. The plot keeps one preimage per distinct hash output.

The verifier hashes a random input and sends the output. It checks the
returned preimage without accessing the plot. Storage figures are packed table
sizes, not Python object overhead. Online evaluation counts exclude setup.

## 5. Storage experiments

The partial-storage prover keeps a random subset of the plot and fails on a
miss. The time/storage prover searches the inputs it did not retain. Without a
deadline or query limit it can answer every Stage 1 challenge. With `S` retained
entries, a miss takes at most `N - S` hash evaluations; collisions can yield
an earlier match.

```bash
python main.py --stage 1 --prover partial --fraction 0.5 --trials 20
python -m experiments.partial_storage --n-bits 12 --challenges 300
python -m experiments.time_storage --n-bits 12 --challenges 300
```

The experiment modules measure individual untimed challenges. See the
[time/storage diagram](../Diagramms/TimeStorageAttack.svg) for the search process.

## 6. Tests

```bash
python -m unittest discover tests
```

## 7. Timed multiple challenges

Stage 2 is the default on this branch. The verifier publishes all 100 challenges
together by default. The prover submits one batch of answers within 5 ms
of publication. By default, every answer must be valid and the batch must
arrive on time. Use `--threshold` to set the minimum valid answers and
`--time-limit-ms` to set the window for the whole batch.

```bash
python main.py --stage 1
python main.py --stage 2 --challenges 10 --time-limit-ms 5 --trials 300
python main.py --stage 2 --challenges 20 --prover timestorage --fraction 0.5 --trials 300
```

Each trial samples a fresh batch on the same plot. The demo reports answer
coverage, on-time submissions, accepted trials, and aggregate timing and work.
It measures elapsed time until the local prover returns its batch. The supplied
provers compute the answers sequentially inside that submission. An optional
`--online-query-budget` caps the time/storage prover's search evaluations per miss.

### Hellman chains

The Hellman prover iterates the public hash for a fixed number of steps and
retains each chain's starting input and endpoint. Because the hash can map
different inputs to the same output, chains can merge. The endpoint index
keeps all starts for a shared endpoint. When a challenge reaches a stored
endpoint, the prover replays candidate chains and returns an input only if
its hash equals the original challenge.

The prover uses one Hellman table and the identity reduction because the
hash outputs and inputs use the same domain. By default, it keeps chains
that add coverage until every possible challenge appears in a stored chain.
It reports the resulting packed storage relative to the honest plot.
The result depends on the plot seed, chain length, and order of candidate
starts. `--fraction` selects a fixed storage budget for comparison runs.
An optional online query budget covers both endpoint search and chain replay.

```bash
python main.py --stage 2 --prover hellman --n-bits 12 --challenges 50 \
  --chain-length 8 --trials 10 --challenge-seed 1
```

Full chain coverage means every challenge has a recoverable answer. The
timed run also reports whether each batch met the deadline. A query cap
can prevent recovery even when the answer is covered.

### Measuring Hellman storage across plots

Run `python -m experiments.hellman_storage` from `Project/PoSpace` with
Matplotlib installed. It compares chains of 1, 4, 8, and 16 steps at
N = 256, 4,096, and 65,536. It uses the same 12 plot seeds and the same
25 random trials per batch size (10, 25, 50, and 100 challenges) for
each chain length at a given N. It reports the mean and range of packed
storage relative to the honest plot, plus proof acceptance within 5 ms.
There is no online query cap.

The chart is saved as `plots/hellman-full-coverage.png` and the per-seed
measurements as `csv/hellman-full-coverage.csv` under
`Project/Diagramms/PoSpace/`. Use `--seeds` or `--trials` to change
the sample size. Use `--chain-length 2 4 8` to choose other lengths.

### Comparing Stage 2 settings

From `Project/PoSpace`, run `python -m experiments.thresholds` with Matplotlib
installed. The experiment compares 10, 25, 50, and 100 challenges at
N = 256, 4,096, and 65,536. It uses 100 trials per plot seed and three plot
seeds per size. Each trial samples distinct numbers uniformly from the
public hash outputs that have answers. All provers face the same sets.

Each submission has the default 5 ms deadline. The attacks use 25%, 50%,
and 75% of the honest plot's packed storage. Time/storage and Hellman
have 128 online evaluations per challenge. Hellman chains use eight steps.
Each bar shows the mean percentage of challenges answered correctly
across all trials, including late submissions. A proof passes only if all
answers are correct within the deadline. The experiment compares those
pass rates to recommend a setting. Ties favor fewer challenges, then a
smaller N.

The plots are saved under `Project/Diagramms/PoSpace/plots/` as
`correct-answers-partial-storage.png`, `correct-answers-time-storage.png`,
and `correct-answers-hellman.png`.
