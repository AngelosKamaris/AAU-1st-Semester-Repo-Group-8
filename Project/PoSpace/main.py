"""Command-line demo for the four proof-of-space stages."""

from __future__ import annotations

import argparse

from pos import PoSParams, Verifier
from pos.cli import (
    challenges_arg, fraction, int_in_range, n_bits_arg, positive_milliseconds, seed_arg,
)
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH
from pos.provers.nested_hellman import DEFAULT_INNER_CHAIN_LENGTH
from pos.schemes import SimpleScheme
from pos.schemes.nested import NestedScheme
from pos.schemes.paired import PairedScheme
from pos.session import (
    HONEST_DEADLINE_MULTIPLIER, PROVERS, STAGE_2_CHALLENGES, batch_deadline_ms,
    build_prover, calibrate_honest_tau_ms, initialize, required_answers, run_trials,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Proof of space demo")
    parser.add_argument("--stage", type=int, choices=(1, 2, 3, 4), default=3)
    parser.add_argument("--k", type=int_in_range(1), help="Stage 4 nesting parameter (default: 3)")
    parser.add_argument("--n-bits", type=n_bits_arg, default=16, help="domain size N = 2^n_bits")
    parser.add_argument("--seed", "--seed-f", type=seed_arg, default=1, help="public plot seed")
    parser.add_argument("--seed-g", type=seed_arg, default=2, help="public seed for Stage 3 and 4 pair hashing")
    parser.add_argument("--challenge-seed", type=seed_arg, help="optional seed for repeatable challenge sampling")
    parser.add_argument("--challenges", type=challenges_arg,
                        help=f"challenges per trial (Stage 2 default: {STAGE_2_CHALLENGES})")
    parser.add_argument("--threshold", "--acceptance-threshold", type=challenges_arg,
                        help="confirm the derived cutoff (all in Stage 2, at least half in Stages 3–4)")
    parser.add_argument("--trials", type=challenges_arg, default=1, help="number of independent trials")
    deadlines = parser.add_mutually_exclusive_group()
    deadlines.add_argument("--time-limit-ms", type=positive_milliseconds,
                           help=f"override the calibrated batch deadline ({HONEST_DEADLINE_MULTIPLIER} times "
                                "the honest response time per challenge)")
    deadlines.add_argument("--ms-per-challenge", type=positive_milliseconds,
                           help="derive the batch deadline from this allowance per challenge")
    parser.add_argument("--online-query-budget", type=int_in_range(0),
                        help="maximum online function evaluations per challenge")
    parser.add_argument("--chain-length", type=challenges_arg, default=DEFAULT_CHAIN_LENGTH,
                        help=f"Hellman evaluations per chain (default: {DEFAULT_CHAIN_LENGTH})")
    parser.add_argument("--inner-chain-length", type=challenges_arg, default=DEFAULT_INNER_CHAIN_LENGTH,
                        help=f"Nested Hellman steps per inner chain (default: {DEFAULT_INNER_CHAIN_LENGTH})")
    parser.add_argument("--prover", choices=PROVERS, default="honest", help="which prover to run")
    parser.add_argument("--fraction", type=fraction,
                        help="storage budget from 0 to 1 (default: 0.5 for partial and time/storage, "
                             "automatic full coverage for Hellman, unrestricted for Nested Hellman)")
    parser.add_argument("--verbose", action="store_true",
                        help="print every challenge in Stage 2 (default: only invalid answers)")
    args = parser.parse_args()

    stage = args.stage
    full_domain = stage in (3, 4)
    count = args.challenges or {1: 1, 2: STAGE_2_CHALLENGES, 3: 10, 4: 10}[stage]
    deadline = (batch_deadline_ms(count, args.ms_per_challenge)
                if args.ms_per_challenge is not None else args.time_limit_ms)
    threshold = required_answers(stage, count)
    if args.prover == "nestedhellman" and not full_domain:
        parser.error("--prover nestedhellman needs --stage 3 or 4")
    if stage == 1 and args.prover == "hellman":
        parser.error("Stage 1 compares partial-storage and time/storage attacks")
    if stage == 1 and (count != 1 or deadline is not None):
        parser.error("Stage 1 uses one untimed challenge per trial; use --trials to repeat it")
    if stage == 1 and args.threshold is not None:
        parser.error("--threshold is only available for batches in Stages 2 through 4")
    if args.threshold is not None and args.threshold != threshold:
        parser.error(f"Stage {stage} requires {threshold}/{count} correct answers. Use --challenges to change the batch size.")
    if args.k is not None and stage != 4:
        parser.error("--k is only available in Stage 4")
    params = PoSParams(n_bits=args.n_bits, seed=args.seed, seed_g=args.seed_g)
    if stage == 4:
        scheme = NestedScheme(params, k=args.k or 3)
    elif stage == 3:
        scheme = PairedScheme(params)
    else:
        scheme = SimpleScheme(params)
    prover = build_prover(scheme, args.prover, args.fraction, args.online_query_budget,
                          chain_length=args.chain_length, inner_chain_length=args.inner_chain_length)
    verifier = Verifier(scheme, rng_seed=args.challenge_seed, max_response_time_ms=deadline)
    if stage == 2 and count > verifier.output_count:
        parser.error(
            f"--challenges ({count}) exceeds the {verifier.output_count} distinct outputs "
            f"for N = 2^{args.n_bits}; use fewer challenges or a larger --n-bits"
        )
    initialize(prover)
    if stage != 1 and deadline is None:
        if args.prover == "honest":
            tau_ms = calibrate_honest_tau_ms(prover)
        else:
            honest = build_prover(scheme, "honest")
            honest.setup()
            tau_ms = calibrate_honest_tau_ms(honest)
            del honest
        verifier.max_response_time_ms = batch_deadline_ms(count, tau_ms, multiplier=HONEST_DEADLINE_MULTIPLIER)
        print(f"Honest response time τ: {tau_ms:.6g} ms per challenge")
    stage_label = f"Stage 4 (k = {scheme.k})" if isinstance(scheme, NestedScheme) else f"Stage {stage}"
    print(f"\n{stage_label}: {count} challenges per trial (requires {threshold}/{count} correct)")
    accepted = run_trials(
        prover, verifier, count, args.trials,
        require_all=not full_domain, threshold=threshold, batch=stage != 1,
        verbose=args.verbose or full_domain,
    )
    if accepted == 0 and args.trials == 1:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
