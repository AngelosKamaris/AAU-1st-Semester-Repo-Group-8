"""Command-line demo for the three proof-of-space stages."""

from __future__ import annotations

import argparse

from pos import PoSParams, Verifier
from pos.cli import (
    challenges_arg, fraction, int_in_range, n_bits_arg, positive_milliseconds, seed_arg,
)
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH
from pos.provers.nested_hellman import DEFAULT_INNER_CHAIN_LENGTH
from pos.schemes import SimpleScheme
from pos.schemes.paired import PairedScheme
from pos.session import (
    PROVERS, STAGE_2_BATCH_DEADLINE_MS, STAGE_2_CHALLENGES, build_prover, initialize, run_trials,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Proof of space demo")
    parser.add_argument("--stage", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--n-bits", type=n_bits_arg, default=16, help="domain size N = 2^n_bits")
    parser.add_argument("--seed", "--seed-f", type=seed_arg, default=1, help="public plot seed")
    parser.add_argument("--seed-g", type=seed_arg, default=2, help="public seed for Stage 3 pair hashing")
    parser.add_argument("--challenge-seed", type=seed_arg, help="optional seed for repeatable challenge sampling")
    parser.add_argument("--challenges", type=challenges_arg, help=f"challenges per trial (Stage 2 default: {STAGE_2_CHALLENGES})")
    parser.add_argument("--threshold", "--acceptance-threshold", type=challenges_arg, help="minimum valid answers per Stage 2 or 3 trial (Stage 2 defaults to all)")
    parser.add_argument("--trials", type=challenges_arg, default=1, help="number of independent trials")
    parser.add_argument("--time-limit-ms", type=positive_milliseconds,  help=f"response deadline (Stage 2: {STAGE_2_BATCH_DEADLINE_MS:g} ms per batch by default)")
    parser.add_argument("--online-query-budget", type=int_in_range(0), help="maximum online function evaluations per challenge")
    parser.add_argument("--chain-length", type=challenges_arg, default=DEFAULT_CHAIN_LENGTH, help=f"Hellman evaluations per chain (default: {DEFAULT_CHAIN_LENGTH})")
    parser.add_argument("--inner-chain-length", type=challenges_arg, default=DEFAULT_INNER_CHAIN_LENGTH,
                        help=f"nestedhellman only: chain length of the inner table that inverts f (default: {DEFAULT_INNER_CHAIN_LENGTH}); --chain-length sets the outer chains")
    parser.add_argument("--prover", choices=PROVERS, default="honest", help="which prover to run")
    parser.add_argument("--fraction", type=fraction, help="storage budget from 0 to 1 (default: 0.5 for partial and time/storage, automatic full coverage for Hellman)")
    parser.add_argument("--verbose", action="store_true", help="print every challenge in Stage 2 (default: only invalid answers)")
    args = parser.parse_args()

    stage = args.stage
    paired = stage == 3
    count = args.challenges or {1: 1, 2: STAGE_2_CHALLENGES, 3: 10}[stage]
    deadline = args.time_limit_ms
    threshold = args.threshold
    if stage == 1 and (count != 1 or deadline is not None):
        parser.error("Stage 1 uses one untimed challenge per trial; use --trials to repeat it")
    if threshold is not None and (stage == 1 or threshold > count):
        parser.error("--threshold is only available in Stages 2 and 3 and cannot exceed --challenges")
    if stage == 2 and deadline is None:
        deadline = STAGE_2_BATCH_DEADLINE_MS
    if args.prover == "nestedhellman" and stage != 3:
        parser.error("--prover nestedhellman needs --stage 3")

    params = PoSParams(n_bits=args.n_bits, seed=args.seed, seed_g=args.seed_g)
    scheme = PairedScheme(params) if paired else SimpleScheme(params)
    prover = build_prover(scheme, args.prover, args.fraction, args.online_query_budget, chain_length=args.chain_length, inner_chain_length=args.inner_chain_length)
    verifier = Verifier(scheme, rng_seed=args.challenge_seed, max_response_time_ms=deadline)
    if stage == 2 and count > verifier.output_count:
        parser.error(
            f"--challenges ({count}) exceeds the {verifier.output_count} distinct outputs for N = 2^{args.n_bits}; use fewer challenges or a larger --n-bits"
        )
    initialize(prover)
    if threshold is not None: rule = f"threshold {threshold}"
    else: rule = "coverage only" if paired else "require all"
    print(f"\nStage {stage}: {count} challenges per trial ({rule})")
    accepted = run_trials(
        prover, verifier, count, args.trials,
        require_all=not paired, threshold=threshold, batch=stage in (2, 3),
        verbose=args.verbose or paired,
    )
    if accepted == 0 and args.trials == 1: raise SystemExit(1)


if __name__ == "__main__":
    main()
