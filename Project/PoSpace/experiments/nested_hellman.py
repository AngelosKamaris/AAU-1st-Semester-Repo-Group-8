"""Experiment: single-table vs multi-table nested Hellman on the paired scheme, against plain Hellman.

Sweeps (each repeated over independent seeds; the seed changes the function AND the challenges):
  simple       plain Hellman on the simple scheme, chain length 1..64          (baseline for the frontier)
  single       PairedNestedHellmanProver, storage fraction 10% .. 100%
  multi_L      PairedNestedTablesProver, inner L = outer L
  multi_inner  PairedNestedTablesProver, outer L = 8, inner L varies

Figures (one panel per domain size N):
  1 success vs storage      2 time vs storage (with the 2N recompute cost)     3 success vs query budget
  4 (S, T) frontier in log_N coordinates, plain vs nested    5 storage split inner/outer
  6 paper's bounds with the measured fronts + hidden constants    7 theory check: set sizes vs 1 - 1/e predictions

Definitions
  Ceiling      With ONE partner per x, the outer function F only reaches about 74% of the answerable challenges
               (1 - exp(-(1-1/e))) / (1-1/e), whatever the storage. The ceiling of an instance is measured once:
               answerable/N * coverage of the full-coverage single-table prover (simple scheme: |image|/N).
               "Success" = (valid answers / challenges) / ceiling, clipped to 1. Multi-table provers are divided
               by the SAME single-table ceiling, so they are compared on one scale (their own reachable set can differ).
  Budget       one unbounded run records the oracle calls of each winning challenge, so the success at any query
               budget B is exact: a search that needs c calls succeeds iff c <= B.
  T_target     least budget at which a prover answers TARGET (30%) of its ceiling. All configurations can reach
               this, unlike 90%, which classical multi-table Hellman never does.
  S            storage in words of n bits (or bits with --bounds-bits), T oracle calls per challenge.

Bounds (constants copied from your earlier script; check them against the paper before quoting):
  simple:  S T >= eps N   [DTT10 lower bound]      attack S^2 T ~ N^2 (Hellman)
  nested:  S^2 T >= eps^2 N^2 (Theorem 2, proven only for T <= (N/4e)^(2/3))      attack S^4 T ~ N^4
A lower bound is respected when its hidden constant does not decay with N; an attack when it does not grow.
At small N constants dominate: expect trends, not exact slopes.

Run from the PoSpace folder:
    python -m experiments.nested_hellman_tradeoff --quick
    python -m experiments.nested_hellman_tradeoff --seeds 8 --challenges 150 --n-bits 10 12 14
    python -m experiments.nested_hellman_tradeoff --replot
"""

import csv, math, time, argparse
from pathlib import Path
from statistics import mean, pstdev
from typing import Callable, get_type_hints
from dataclasses import asdict, dataclass

import numpy as np

from pos.cli import challenges_arg
from pos import PoSParams, Verifier
from pos.functions import pi
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.provers.hellman import HellmanProver
from pos.provers.nested_hellman import PairedNestedHellmanProver
from experiments.thresholds import PLOTS_DIR


OUTER, INNER = 8, 4                      # chain lengths of the reference and of the single-table sweep
TARGET = 0.3                             # share of the ceiling used for T_target (frontier and bounds)
ABS_TARGET = 0.05
BUDGETS = (10, 30, 100, 300, 1000, 3000, 10000, None)   # None = unbounded
THEORY_BITS = (6, 8, 10, 12, 14)
E_INV = math.exp(-1)
BOUNDS_IN_BITS = False

GROUPS = {   # group -> (legend text, colour, marker)
    "simple": ("Plain Hellman, simple scheme", "tab:gray", "D"),
    "nested_single": ("Nested, single table", "tab:blue", "o"),
    "multi_L": ("Nested, multi-table, inner L = outer L", "tab:orange", "s"),
    "multi_inner": (f"Nested, multi-table, outer L = {OUTER}, inner L varies", "tab:green", "^"),
}
NESTED = ("nested_single", "multi_L", "multi_inner")
FAMILIES = {   # frontier families: name -> (groups, colour)
    "plain Hellman (simple)": (("simple",), "tab:gray"),
    "nested single-table": (("single",), "tab:blue"),
    "nested multi-table": (("multi_L", "multi_inner"), "tab:orange"),
}
BUDGET_PICKS = (("single", "100%", "tab:blue"), ("multi_L", "L=4", "tab:orange"),
                ("multi_L", "L=8", "tab:red"), ("multi_L", "L=12", "tab:purple"))


@dataclass(frozen=True)
class Config:
    group: str
    label: str
    param: float
    scheme: str            # "simple" or "paired"
    factory: Callable


def configs() -> list[Config]:
    cfgs = [Config("simple", f"L={L}", L, "simple", lambda s, L=L: HellmanProver(s, fraction=None, online_query_budget=None, chain_length=L))
            for L in (1, 2, 4, 8, 16, 32, 64)]
    # cfgs += [Config("single", f"{f:.0%}", f, "paired", lambda s, f=f: PairedNestedHellmanProver(s, chain_length=OUTER, inner_chain_length=INNER))
    #          for f in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0)]
    cfgs += [Config("nested_single",f"L={L}", L, "paired", lambda s, L=L: PairedNestedHellmanProver(s, chain_length=L, inner_chain_length=L, tables=1, inner_tables=1))
            for L in (2, 4, 8, 12, 16)]
    cfgs += [Config("multi_L", f"L={L}", L, "paired", lambda s, L=L: PairedNestedHellmanProver(s, chain_length=L, inner_chain_length=L))
             for L in (2, 3, 4, 6, 8, 10, 12)]
    cfgs += [Config("multi_inner", f"Lin={L}", L, "paired", lambda s, L=L: PairedNestedHellmanProver(s, chain_length=OUTER, inner_chain_length=L))
             for L in (3, 4, 6, 8, 10, 12, 16)]
    return cfgs


@dataclass(frozen=True)
class Measurement:
    domain_size: int
    seed: int
    scheme: str
    group: str
    label: str
    param: float
    challenges: int
    storage_bits: int
    inner_bits: int
    outer_bits: int
    honest_bits: int
    ceiling: float            # population ceiling of this instance (share of [N])
    avg_calls: float
    max_calls: int
    avg_ms: float
    setup_s: float
    win_calls: str            # oracle calls of every winning challenge, ';'-separated (gives exact budget curves)

    @property
    def n_bits(self) -> int:
        return round(math.log2(self.domain_size))

    @property
    def storage_ratio(self) -> float:
        return self.storage_bits / self.honest_bits if self.honest_bits else math.nan

    @property
    def storage_words(self) -> float:
        return self.storage_bits / self.n_bits

    @property
    def wins(self) -> list[int]:
        return [int(v) for v in self.win_calls.split(";")] if self.win_calls else []

    def success_at(self, budget=None) -> float:
        """Share of the ceiling answered when every search may use at most `budget` oracle calls."""
        denom = self.ceiling * self.challenges
        cap = math.inf if budget is None else budget
        return sum(c <= cap for c in self.wins) / denom if denom else 0.0

    @property
    def success(self) -> float:
        return self.success_at(None)

    def t_target(self, share: float = TARGET) -> float:
        """Least budget at which `share` of the ceiling is reached (nan = never)."""
        # k = math.ceil(share * self.ceiling * self.challenges)
        k = math.ceil(ABS_TARGET * self.challenges)
        wins = sorted(self.wins)
        return float(wins[k - 1]) if 1 <= k <= len(wins) else math.nan


def hash_of(fn):
    """Callable x -> f(x) for a prover's function object (paired: fn.f, simple: fn itself or a named method)."""
    if hasattr(fn, "f"): return fn.f
    if callable(fn): return fn
    for name in ("evaluate", "eval", "hash", "compute", "apply"):
        if hasattr(fn, name): return getattr(fn, name)
    raise AttributeError(f"don't know how to evaluate {type(fn).__name__}; public attributes: {[a for a in dir(fn) if not a.startswith('_')]}")

def ceiling_of(kind: str, scheme, seed: int) -> float:
    """Population ceiling: simple scheme |image|/N; paired answerable/N * coverage of the full-coverage prover."""
    N = scheme.params.N
    if kind == "simple":
        ref = HellmanProver(scheme, fraction=None, online_query_budget=None, chain_length=OUTER)
        ref.setup()
        count = getattr(ref, "answerable_count", None)       # use it if the prover reports the image size
        if count is not None: return count / N
        evaluate = hash_of(ref.f)
        return len({evaluate(x) for x in range(N)}) / N
    ref = PairedNestedHellmanProver(scheme, online_query_budget=None, chain_length=OUTER, inner_chain_length=INNER)
    ref.setup()
    return ref.reach_count / N


def measure(cfg: Config, scheme, seed: int, ceiling: float, challenges: int) -> Measurement:
    prover = cfg.factory(scheme)
    verifier = Verifier(scheme, rng_seed=seed)   # same challenge sequence for every prover
    start = time.perf_counter()
    prover.setup()
    setup_s = time.perf_counter() - start
    wins, total, longest, seconds = [], 0, 0, 0.0
    for _ in range(challenges):
        y = verifier.new_challenge()
        before = prover.queries
        start = time.perf_counter()
        answer = prover.answer(y)
        seconds += time.perf_counter() - start
        used = prover.queries - before
        total, longest = total + used, max(longest, used)
        if verifier.check(y, answer): wins.append(used)
    return Measurement(
        scheme.params.N, seed, cfg.scheme, cfg.group, cfg.label, cfg.param, challenges, prover.storage_bits(),
        getattr(prover, "inner_storage_bits", 0), getattr(prover, "outer_storage_bits", prover.storage_bits()),
        getattr(prover, "honest_storage_bits", 0), ceiling, total / challenges, longest, seconds / challenges * 1000,
        setup_s, ";".join(map(str, wins)),
    )


def measure_seed(n_bits: int, seed: int, challenges: int) -> list[Measurement]:
    params = PoSParams(n_bits=n_bits, seed=seed)
    schemes = {"simple": SimpleScheme(params), "paired": PairedScheme(params)}
    ceilings = {k: ceiling_of(k, s, seed) for k, s in schemes.items()}
    return [measure(cfg, schemes[cfg.scheme], seed, ceilings[cfg.scheme], challenges) for cfg in configs()]


# ---------------------------------------------------------------------------------------------- helpers
def labels_of(rows, group: str) -> list[str]:
    seen = {r.label: r.param for r in rows if r.group == group}
    return sorted(seen, key=seen.get)


def selection(rows, group: str, label: str) -> list[Measurement]:
    return [r for r in rows if r.group == group and r.label == label]


def band(ax, x, values, color, label, marker="o", linestyle="-") -> None:
    """Mean over seeds as a line, min-max as a band; values[i] = list of seed values at x[i]."""
    ax.plot(x, [mean(v) for v in values], marker=marker, markersize=4, color=color, label=label, linestyle=linestyle)
    ax.fill_between(x, [min(v) for v in values], [max(v) for v in values], color=color, alpha=0.18, linewidth=0)


def curves(ax, rows, xget, yget, groups=NESTED, annotate=True) -> None:
    for group in groups:
        name, color, marker = GROUPS[group]
        labs = labels_of(rows, group)
        if not labs: continue
        sel = [selection(rows, group, lab) for lab in labs]
        x = [mean(xget(r) for r in s) for s in sel]
        band(ax, x, [[yget(r) for r in s] for s in sel], color, name, marker)
        if annotate and group != "single":
            for lab, xi, s in zip(labs, x, sel): ax.annotate(lab, (xi, mean(yget(r) for r in s)), textcoords="offset points", xytext=(4, 4), fontsize=7, color=color)


def grid(results, title: str, path: Path, draw: Callable, per_panel=(6.2, 5.2)) -> None:
    from matplotlib import pyplot as plt
    figure, axes = plt.subplots(1, len(results), figsize=(per_panel[0] * len(results), per_panel[1]), squeeze=False, layout="constrained")
    for ax, (n, rows) in zip(axes[0], results.items()):
        draw(ax, rows)
        ax.set_title(f"N = {n:,}")
        ax.grid(alpha=0.3)
    figure.suptitle(title, fontweight="bold", fontsize=13)
    figure.savefig(path, dpi=160)
    plt.close(figure)


# ---------------------------------------------------------------------------------------------- frontier analysis
def point_table(rows, groups) -> dict[tuple, tuple[float, float]]:
    """(group, label) -> (S in words or bits, mean T_target over seeds; nan unless at least half the seeds reach it)."""
    table = {}
    for group in groups:
        for lab in labels_of(rows, group):
            s = selection(rows, group, lab)
            t = [r.t_target() for r in s if not math.isnan(r.t_target())]
            words = mean(r.storage_words * (r.n_bits if BOUNDS_IN_BITS else 1) for r in s)
            table[(group, lab)] = (words, mean(t) if t and 2 * len(t) >= len(s) else math.nan)
    return table


def pareto(points) -> list[tuple[float, float]]:
    """Lower envelope: keep a point only if no point with less storage needs less time."""
    best, keep = math.inf, []
    for s, t in sorted(p for p in points if not math.isnan(p[1]) and p[0] > 0 and p[1] > 0):
        if t < best: keep.append((s, t)); best = t
    return keep


def front_of(rows, groups) -> list[tuple[float, float]]:
    return pareto(list(point_table(rows, groups).values()))


def log_coords(points, N: int):
    return [(math.log(s) / math.log(N), math.log(t) / math.log(N)) for s, t in points]


def slope(points) -> float:
    """Least-squares slope of log_N T against log_N S. S^k T = N^k has slope -k."""
    if len(points) < 3: return math.nan
    xs, ys = zip(*points)
    mx, my = mean(xs), mean(ys)
    var = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in points) / var if var else math.nan


def honest_words(rows, groups) -> float:
    vals = [r.honest_bits / (1 if BOUNDS_IN_BITS else r.n_bits) for r in rows if r.group in groups and r.honest_bits]
    return mean(vals) if vals else math.nan


# ---------------------------------------------------------------------------------------------- paper bounds
def proven_limit(N: int) -> float:
    """Theorem 2 is proven only for T <= (N / 4e)^(2/3)."""
    return (N / (4 * math.e)) ** (2 / 3)


def epsilon(rows, groups) -> float:
    """Success on uniform challenges at which T_target is measured (the theorems' epsilon)."""
    c = [r.ceiling for r in rows if r.group in groups]
    return ABS_TARGET * mean(c) if c else math.nan


def invariant(front, N: int, eps: float, k: int, with_eps: bool) -> float:
    """min over the front of S^k T / (eps^k N^k) or S^k T / N^k: the constant hidden in S^k T = Omega(N^k)."""
    scale = (eps ** k if with_eps else 1.0) * N ** k
    values = [s ** k * t / scale for s, t in front]
    return min(values) if values else math.nan


# ---------------------------------------------------------------------------------------------- figures
def draw_sweeps(results, seeds, challenges, plots: Path) -> None:
    note = f"mean over {seeds} seeds (band = min-max), {challenges} challenges"

    def success(ax, rows):
        curves(ax, rows, lambda r: r.storage_ratio, lambda r: r.success)
        ax.plot([0, 1], [0, 1], "k--", lw=1, label="Honest: answers exactly what it stores")
        ax.set(xlim=(0, 1.05), ylim=(0, 1.05), xlabel="Storage (fraction of honest plot)", ylabel="Success / ceiling")
        ax.legend(fontsize=7, loc="lower right")
    grid(results, f"Success vs storage; {note}", plots / "nested_success_vs_storage_new4.png", success)

    def time_ax(ax, rows):
        curves(ax, rows, lambda r: r.storage_ratio, lambda r: r.avg_calls)
        n = rows[0].domain_size
        ax.axhline(2 * n, color="k", linestyle=":", lw=1, label="recompute from scratch (2N)")
        # Lower bound S^2 T = N^2: with S = ratio * honest storage (words), T = N^2 / S^2
        hw = honest_words(rows, NESTED)
        rho = np.linspace(0.01, 1.05, 400)
        ax.plot(rho, n ** 2 / (rho * hw) ** 2, color="black", linestyle="--", lw=1.3, scalex=False, scaley=False, label=r"lower bound $S^2T=N^2$")
        ax.set(yscale="log", xlabel="Storage (fraction of honest plot)", ylabel="Avg oracle calls per challenge (log)")
        ax.legend(fontsize=7)
    grid(results, f"Time vs storage; {note}", plots / "nested_time_vs_storage_new4.png", time_ax)

    def budget(ax, rows):
        finite = [b for b in BUDGETS if b is not None]
        x = finite + [finite[-1] * 3]
        for group, label, color in BUDGET_PICKS:
            sel = selection(rows, group, label)
            if sel: band(ax, x, [[r.success_at(b) for r in sel] for b in BUDGETS], color, f"{group} {label}")
        if 2 * rows[0].domain_size <= x[-1]: ax.axvline(2 * rows[0].domain_size, color="k", linestyle=":", lw=1, label="recompute cost 2N")
        ax.axhline(ABS_TARGET, color="gray", linestyle="--", lw=1, label=f"target {TARGET:.0%}")
        ax.set(xscale="log", xlabel="Query budget per challenge", ylabel="Success / ceiling", ylim=(-0.03, 1.05))
        ax.set_xticks(x); ax.set_xticklabels([str(b) for b in finite] + ["inf"])
        ax.legend(fontsize=7, loc="upper left")
    grid(results, f"Success vs query budget; {note}", plots / "nested_budget_new4.png", budget)

    def breakdown(ax, rows):
        labs = labels_of(rows, "multi_inner")
        sel = [selection(rows, "multi_inner", lab) for lab in labs]
        inner, outer = np.array([mean(r.inner_bits for r in s) for s in sel]), np.array([mean(r.outer_bits for r in s) for s in sel])
        ax.bar(labs, inner, color="tab:green", alpha=0.7, label="inner tables (invert f)")
        ax.bar(labs, outer, bottom=inner, color="tab:purple", alpha=0.6, label="outer tables (invert F)")
        ax.set(xlabel=f"Inner chain length (outer fixed at {OUTER})", ylabel="Storage (bits)")
        twin = ax.twinx()
        twin.plot(labs, [mean(r.success for r in s) for s in sel], "ko-", label="success (right axis)")
        twin.set(ylim=(0, 1.05), ylabel="Success / ceiling")
        h1, l1 = ax.get_legend_handles_labels(); h2, l2 = twin.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, fontsize=7, loc="upper right")
    grid(results, f"Storage breakdown; {note}", plots / "nested_inner_breakdown_new4.png", breakdown)


def reference_lines(ax) -> None:
    s = np.linspace(0.2, 1.2, 50)
    for k, style in ((1, ":"), (2, "--"), (4, "-.")):
        ax.plot(s, k * (1 - s), "k", linestyle=style, lw=1, label=rf"$S^{k}T=N^{k}$" if k > 1 else r"$ST=N$")
    ax.set(xlim=(0.2, 1.2), ylim=(0, 2.5), xlabel=r"$\log_N S$  ($S$ in " + ("bits" if BOUNDS_IN_BITS else "words") + ")",
           ylabel=rf"$\log_N T_{{{int(ABS_TARGET * 100)}\%}}$  (oracle calls to reach {ABS_TARGET:.0%} of the ceiling)")
    ax.grid(alpha=0.3)


def draw_frontier(results, seeds, challenges, path: Path) -> None:
    """Left: every configuration and the Pareto front, largest N. Right: fronts of all N (slope in the legend)."""
    from matplotlib import pyplot as plt
    n_max = max(results)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.6), layout="constrained")
    for name, (groups, color) in FAMILIES.items():
        table = point_table(results[n_max], groups)
        pts = log_coords([p for p in table.values() if not math.isnan(p[1]) and p[1] > 0], n_max)
        if pts: axes[0].scatter(*zip(*pts), color=color, alpha=0.35, s=18)
        front = log_coords(pareto(list(table.values())), n_max)
        if front: axes[0].plot(*zip(*front), color=color, marker="o", label=f"{name} front")
        hw = honest_words(results[n_max], groups)
        if not math.isnan(hw) and groups != ("simple",):
            axes[0].axvline(math.log(hw) / math.log(n_max), color=color, linestyle=":", lw=1.2, label=f"honest storage ({name})")
    reference_lines(axes[0]); axes[0].set_title(f"All configurations, N = {n_max:,}"); axes[0].legend(fontsize=7)
    for name, (groups, color) in FAMILIES.items():
        for (n, rows), marker in zip(results.items(), ("o", "s", "^", "D", "v")):
            front = log_coords(front_of(rows, groups), n)
            if front: axes[1].plot(*zip(*front), marker=marker, color=color, markersize=5, label=f"{name}, N={n:,} (slope {slope(front):.1f})")
    reference_lines(axes[1]); axes[1].set_title("Pareto fronts: steeper = better trade-off"); axes[1].legend(fontsize=6, ncol=2)
    fig.suptitle(f"(S, T) frontier at {ABS_TARGET:.0%} of the ceiling, {seeds} seeds, {challenges} challenges", fontweight="bold", fontsize=14)
    fig.savefig(path, dpi=160); plt.close(fig)


def draw_bounds(results, seeds, challenges, path: Path) -> None:
    """Left: the paper's bounds in log_N coordinates with the measured fronts. Right: hidden constants vs N."""
    from matplotlib import pyplot as plt
    n_max = max(results)
    unit = "bits" if BOUNDS_IN_BITS else "words"
    lg = lambda v, n: math.log(v) / math.log(n)
    fig, axes = plt.subplots(1, 2, figsize=(15, 7.2), layout="constrained")
    ax = axes[0]
    s = np.linspace(0, 1.6, 300)
    wall = lambda k: np.clip(k * (1 - s), 0, None)
    limit = lg(proven_limit(n_max), n_max)
    ax.fill_between(s, 0, np.minimum(wall(2), limit), color="tab:green", alpha=0.15, label="impossible for nested (Theorem 2)")
    ax.plot(s, wall(1), color="tab:orange", lw=2, label=r"$ST=N$: lower bound for random functions")
    ax.plot(s, np.where(wall(2) <= limit, wall(2), np.nan), color="tab:green", lw=2, label=r"$S^2T=N^2$: nested lower bound (proven range)")
    ax.plot(s, wall(2), color="tab:green", linestyle=":", lw=1)
    ax.plot(s, wall(3), color="tab:purple", linestyle="-.", lw=1, label=r"$S^3T=N^3$: Fiat-Naor attack")
    ax.plot(s, wall(4), color="tab:red", linestyle="--", lw=2, label=r"$S^4T=N^4$: nested Hellman attack")
    ax.axhline(limit, color="gray", linestyle=":", lw=1, label=rf"proven range at $N={n_max:,}$: $T\leq{proven_limit(n_max):.0f}$")
    ax.axhline(1, color="darkgreen", lw=1); ax.axvline(1, color="darkgreen", lw=1)
    sets = (("plain Hellman (simple)", ("simple",), "tab:gray", "s"), ("nested (single + multi)", NESTED, "tab:red", "o"))
    for name, groups, color, marker in sets:
        for n, rows in results.items():
            front = [(lg(a, n), lg(b, n)) for a, b in front_of(rows, groups) if a > 0 and b > 0]
            if front:
                main = n == n_max
                ax.plot(*zip(*front), marker=marker, color=color, alpha=1 if main else 0.3, markersize=6 if main else 3,
                        lw=2 if main else 1, label=f"measured {name}, $N={n:,}$" if main else None)
    ax.set(xlim=(0.2, 1.6), ylim=(0, 1.3), xlabel=rf"$\log_N S$  ($S$ in {unit})", ylabel=rf"$\log_N T_{{{int(TARGET * 100)}\%}}$",
           title="Bounds and measured fronts")
    ax.grid(alpha=0.3); ax.legend(fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)

    ax = axes[1]
    ns = list(results)
    specs = (("simple", ("simple",), 1, True, "tab:orange", "s", "--", r"plain: $ST/(\epsilon N)$ (lower bound)"),
             ("simple", ("simple",), 2, False, "tab:green", "s", "--", r"plain: $S^2T/N^2$ (Hellman attack)"),
             ("nested", NESTED, 2, True, "tab:green", "o", "-", r"nested: $S^2T/(\epsilon^2N^2)$ (Theorem 2)"),
             ("nested", NESTED, 4, False, "tab:red", "o", "-", r"nested: $S^4T/N^4$ (nested attack)"))
    for _, groups, k, with_eps, color, marker, style, label in specs:
        xs, ys = [], []
        for n in ns:
            value = invariant(front_of(results[n], groups), n, epsilon(results[n], groups), k, with_eps)
            if not math.isnan(value): xs.append(n); ys.append(value)
        if xs: ax.plot(xs, ys, marker=marker, linestyle=style, color=color, label=label)
    ax.axhline(1, color="gray", lw=0.8)
    ax.set(yscale="log", xlabel="Domain size $N$", ylabel=f"Constant hidden in the bound ($S$ in {unit})",
           title="Hidden constants: bounds must not decay with N, attacks must not grow")
    ax.set_xscale("log", base=2); ax.set_xticks(ns); ax.set_xticklabels([f"$2^{{{int(math.log2(n))}}}$" for n in ns])
    ax.grid(alpha=0.3); ax.legend(fontsize=8)
    fig.suptitle(f"Theoretical time-memory bounds against the measured frontiers ({seeds} seeds, {challenges} challenges)", fontweight="bold", fontsize=14)
    fig.savefig(path, dpi=160); plt.close(fig)


# ---------------------------------------------------------------------------------------------- theory check
@dataclass(frozen=True)
class Theory:
    """Sizes of the sets of the methodology for one instance, as shares of N."""
    domain_size: int
    seed: int
    image: float         # |im f| / N
    partner: float       # |D| / N: inputs that have a partner
    targets: float       # |G| / N: values the inner table must invert
    answerable: float    # |Y| / N
    reachable: float     # |Y_p| / N: what ONE outer table can reach
    covered: float       # |Y_p| / N: what the prover can reach (coverage * answerable)

    @property
    def reach_ratio(self) -> float:
        return self.reachable / self.answerable if self.answerable else 0.0


PREDICTED = {"image": 1 - E_INV, "partner": 1 - E_INV, "targets": (1 - E_INV) ** 2, "answerable": 1 - E_INV,
             "reachable": 1 - math.exp(-(1 - E_INV)), "reach_ratio": (1 - math.exp(-(1 - E_INV))) / (1 - E_INV)}
THEORY_LABELS = {"image": r"$|\mathrm{im} f|$", "partner": r"$|D|$", "targets": r"$|\mathcal{G}|$",
                 "answerable": r"$|Y|$", "reachable": r"$|Y_p|$"}


def measure_theory(n_bits: int, seed: int) -> Theory:
    scheme = PairedScheme(PoSParams(n_bits=n_bits, seed=seed))
    prover = PairedNestedHellmanProver(scheme, online_query_budget=None, chain_length=OUTER, inner_chain_length=INNER)
    prover.setup()
    N = scheme.params.N
    outputs = [prover.f.f(x) for x in range(N)]
    image = set(outputs)
    partner = sum(pi(v, n_bits) in image for v in outputs)
    targets = sum(pi(v, n_bits) in image for v in image)
    reachable = prover.reach_count / N
    answerable = prover.answerable_count
    return Theory(N, seed, len(image) / N, partner / N, targets / N, answerable / N, round(prover.coverage * answerable) / N, prover.coverage * answerable / N)


def draw_theory(data, seeds, challenges, path: Path) -> None:
    from matplotlib import pyplot as plt
    ns = list(data)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5), layout="constrained")
    colors = dict(zip(THEORY_LABELS, ("tab:blue", "tab:orange", "tab:green", "tab:red", "tab:purple")))
    for key, label in THEORY_LABELS.items():
        band(axes[0], ns, [[getattr(r, key) for r in data[n]] for n in ns], colors[key], label)
        axes[0].axhline(PREDICTED[key], color=colors[key], linestyle="--", lw=1, alpha=0.7)
    axes[0].set(ylabel="Share of $N$", title="Set sizes (dashed: prediction)", ylim=(0, 1))
    band(axes[1], ns, [[r.reach_ratio for r in data[n]] for n in ns], "tab:purple", r"measured $|Y_p|/|Y|$ (the ceiling)")
    axes[1].axhline(PREDICTED["reach_ratio"], color="k", linestyle="--", lw=1, label=f"predicted {PREDICTED['reach_ratio']:.3f}")
    axes[1].set(ylabel="Share of the answerable challenges", ylim=(0, 1), title="Ceiling of the one-partner attack")
    for ax in axes:
        ax.set_xscale("log", base=2); ax.set_xticks(ns); ax.set_xticklabels([f"$2^{{{int(math.log2(n))}}}$" for n in ns])
        ax.set_xlabel("Domain size $N$"); ax.grid(alpha=0.3); ax.legend()
    fig.suptitle(f"Measured set sizes against the methodology, mean over {seeds} seeds (band = min-max)", fontweight="bold", fontsize=14)
    fig.savefig(path, dpi=160); plt.close(fig)


def print_theory(data) -> None:
    print("\n[theory] measured share of N (mean +- std over seeds) against the prediction")
    print(f"{'N':>8} " + " ".join(f"{k:>16}" for k in PREDICTED))
    print(f"{'predicted':>8} " + " ".join(f"{v:>16.3f}" for v in PREDICTED.values()))
    for n, rows in data.items():
        print(f"{n:>8,} " + " ".join(f"{mean(getattr(r, k) for r in rows):>9.3f}+-{pstdev([getattr(r, k) for r in rows]):.3f}" for k in PREDICTED))


# ---------------------------------------------------------------------------------------------- reporting / IO
def print_results(rows, n_bits: int, challenges: int) -> None:
    N = 2 ** n_bits
    print(f"\nNested Hellman vs plain Hellman (N = 2^{n_bits} = {N:,}, {challenges} challenges each, "
          f"ceiling paired {mean(r.ceiling for r in rows if r.scheme == 'paired'):.1%}, simple {mean(r.ceiling for r in rows if r.scheme == 'simple'):.1%})\n")
    print(f"{'Prover':<22} {'Storage':>8} {'Success':>8} {'Avg calls':>10} {'Max calls':>10} {'T_target':>9} {'Setup':>8}")
    print("-" * 84)
    for group in GROUPS:
        for lab in labels_of(rows, group):
            s = selection(rows, group, lab)
            t = [r.t_target() for r in s if not math.isnan(r.t_target())]
            ratio = mean(r.storage_ratio for r in s)
            print(f"{group + ' ' + lab:<22} {('n/a' if math.isnan(ratio) else f'{ratio:.1%}'):>8} {mean(r.success for r in s):>8.0%} "
                  f"{mean(r.avg_calls for r in s):>10.1f} {max(r.max_calls for r in s):>10} {(f'{mean(t):.0f}' if t else '-'):>9} {mean(r.setup_s for r in s):>7.2f}s")
    print(f"\nFronts at {TARGET:.0%} of the ceiling (slope of log_N T vs log_N S; S^kT=N^k has slope -k):")
    for name, (groups, _) in FAMILIES.items():
        front = front_of(rows, groups)
        print(f"  {name:<24} {len(front)} front points, slope {slope(log_coords(front, N)):.2f}, "
              f"min T = {min((t for _, t in front), default=math.nan):.0f}")
    print(f"  Theorem 2 is proven for T <= {proven_limit(N):.0f}; recompute cost 2N = {2 * N:,}")
    for name, groups, ks in (("plain", ("simple",), ((1, True), (2, False))), ("nested", NESTED, ((2, True), (4, False)))):
        front, eps = front_of(rows, groups), epsilon(rows, groups)
        print(f"  hidden constants {name}: " + ", ".join(f"S^{k}T/({'eps^%d ' % k if w else ''}N^{k}) = {invariant(front, N, eps, k, w):.2f}" for k, w in ks))


def load_rows(path: Path, cls) -> dict[int, list]:
    if not path.exists(): return {}
    types = get_type_hints(cls)
    rows: dict[int, list] = {}
    with path.open(newline="", encoding="utf-8") as file:
        for record in csv.DictReader(file):
            row = cls(**{key: types[key](value) for key, value in record.items() if key in types})
            rows.setdefault(row.domain_size, []).append(row)
    return dict(sorted(rows.items()))


def write_rows(path: Path, rows: dict[int, list]) -> None:
    flat = [asdict(row) for group in rows.values() for row in group]
    if not flat: return
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=challenges_arg, default=8, help="independent functions per domain size")
    parser.add_argument("--challenges", type=challenges_arg, default=100, help="challenges per prover")
    parser.add_argument("--n-bits", type=int, nargs="+", default=[10, 12], help="domain sizes N = 2^n_bits (use at least two for the bounds panel)")
    parser.add_argument("--theory-bits", type=int, nargs="+", default=list(THEORY_BITS), help="domain sizes of the theory check")
    parser.add_argument("--no-theory", action="store_true", help="skip the theory check")
    parser.add_argument("--bounds-bits", action="store_true", help="count S in bits (as in the theorems) instead of words of n bits")
    parser.add_argument("--quick", action="store_true", help="3 seeds, 40 challenges")
    parser.add_argument("--output-dir", type=Path, default=PLOTS_DIR.parent)
    parser.add_argument("--replot", action="store_true", help="redraw from the existing CSVs without rerunning")
    args = parser.parse_args()
    if args.quick: args.seeds, args.challenges = 3, 40
    global BOUNDS_IN_BITS
    BOUNDS_IN_BITS = args.bounds_bits

    import matplotlib
    matplotlib.use("Agg")

    plots, csv_dir = args.output_dir / "plots", args.output_dir / "csv"
    plots.mkdir(parents=True, exist_ok=True)
    csv_dir.mkdir(parents=True, exist_ok=True)
    table, theory_table = csv_dir / "nested_hellman_tradeoff_new4.csv", csv_dir / "nested_hellman_tradeoff_theory_new4.csv"

    if args.replot:
        results, theory = load_rows(table, Measurement), load_rows(theory_table, Theory)
        seeds = len({row.seed for rows in results.values() for row in rows})
        challenges = next(iter(results.values()))[0].challenges
        for n, rows in results.items(): print_results(rows, round(math.log2(n)), challenges)
        if theory: print_theory(theory)
    else:
        seeds, challenges = args.seeds, args.challenges
        results, theory = {}, {}
        for bits in args.n_bits:
            rows = []
            for seed in range(1, seeds + 1):
                rows += measure_seed(bits, seed, challenges)
                print(f"  N=2^{bits}: seed {seed}/{seeds} done", flush=True)
            results[2 ** bits] = rows
            print_results(rows, bits, challenges)
        if not args.no_theory:
            theory = {2 ** b: [measure_theory(b, seed) for seed in range(1, seeds + 1)] for b in args.theory_bits}
            print_theory(theory)
        write_rows(table, results)
        write_rows(theory_table, theory)

    draw_sweeps(results, seeds, challenges, plots)
    draw_frontier(results, seeds, challenges, plots / "nested_frontier_new4.png")
    draw_bounds(results, seeds, challenges, plots / "nested_bounds_new4.png")
    if theory: draw_theory(theory, seeds, challenges, plots / "nested_theory_new4.png")
    print(f"\nPlots: {plots}/nested_*_new4.png\nCSV: {table}")


if __name__ == "__main__":
    main()