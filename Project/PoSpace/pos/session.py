"""Set up a prover and run the local proof-of-space demo."""

import time
from decimal import Decimal
from statistics import median
from typing import Optional

from pos.provers import HellmanProver, HonestProver, PartialStorageProver, Prover, TimeStorageProver
from pos.provers.hellman import DEFAULT_CHAIN_LENGTH, NestedHellmanProver, PairedHellmanProver
from pos.provers.nested_hellman import DEFAULT_INNER_CHAIN_LENGTH, PairedNestedHellmanProver, RecursivePairedNestedHellmanProver
from pos.provers.time_storage import PairedTimeStorageProver
from pos.schemes.base import Scheme
from pos.schemes.nested import NestedScheme
from pos.schemes.paired import PairedScheme
from pos.verifier import Verifier

PROVERS = ("honest", "partial", "timestorage", "hellman", "nestedhellman")
STAGE_2_CHALLENGES = 100
STAGE_2_BATCH_DEADLINE_MS = 5.0  # Fixed deadline used by the Stage 2 and 3 plot scripts.
HONEST_DEADLINE_MULTIPLIER = 10


def required_answers(stage: int, count: int) -> int:
    """Return all challenges for Stages 1-2 and at least half for later stages."""
    return count if stage <= 2 else (count + 1) // 2


def batch_deadline_ms(count: int, rate_ms: float, *, multiplier: int = 1) -> float:
    """Scale the time allowance with the number of challenges in a batch."""
    return float(Decimal(str(rate_ms)) * count * multiplier)


def build_prover(scheme: Scheme, name: str, fraction: Optional[float] = None, online_query_budget: Optional[int] = None, *, chain_length: int = DEFAULT_CHAIN_LENGTH, inner_chain_length: int = DEFAULT_INNER_CHAIN_LENGTH) -> Prover:
    if name == "honest":
        return HonestProver(scheme)
    if name == "hellman":
        if isinstance(scheme, NestedScheme):
            return NestedHellmanProver(scheme, fraction, online_query_budget, chain_length)
        prover_type = PairedHellmanProver if isinstance(scheme, PairedScheme) else HellmanProver
        return prover_type(scheme, fraction, online_query_budget, chain_length)
    if name == "nestedhellman":
        if isinstance(scheme, NestedScheme):
            return RecursivePairedNestedHellmanProver(scheme, online_query_budget, chain_length, inner_chain_length)
        if isinstance(scheme, PairedScheme):
            return PairedNestedHellmanProver(scheme, online_query_budget, chain_length, inner_chain_length)
        raise ValueError("the nestedhellman prover requires Stage 3 or 4")
    if fraction is None:
        fraction = 0.5
    if name == "partial":
        return PartialStorageProver(scheme, fraction, rng_seed=scheme.params.seed)
    if name == "timestorage":
        prover_type = PairedTimeStorageProver if isinstance(scheme, (PairedScheme, NestedScheme)) else TimeStorageProver
        return prover_type(scheme, fraction, scheme.params.seed, online_query_budget)
    raise ValueError(f"unknown prover {name}")


def initialize(prover: Prover) -> None:
    start = time.perf_counter()
    prover.setup()
    setup_seconds = time.perf_counter() - start
    params = prover.scheme.params
    print(f"Prover: {prover.name}")
    print(f"Initialization (N = 2^{params.n_bits} = {params.N}, function = blake2b)")
    print(f"  table entries:     {len(prover.plot)}")
    print(f"  plot storage:      {(prover.plot.storage_bits() + 7) // 8:,} packed bytes")
    print(f"  storage:           {prover.storage_bits():,} bits")
    if isinstance(prover, HellmanProver):
        if isinstance(prover, PairedNestedHellmanProver):
            print(f"  inner chains:      {prover.inner_storage_bits:,} packed bits")
            print(f"  outer chains:      {prover.outer_storage_bits:,} packed bits")
            a = prover.answerable_count
            print(f"  structural ceiling: {prover.reach_count / a:.1%}")
            print(f"  inner tables allow: {prover.reachable_count / a:.1%}")
            print(f"  outer chains cover: {prover.coverage:.1%}")
        elif isinstance(prover, RecursivePairedNestedHellmanProver):
            for level in range(1, len(prover.plots) + 1):
                print(f"  level {level} chains:    {prover.level_storage_bits(level):,} packed bits")
        if prover.catalogue_storage_bits:
            label = "witness catalogue" if isinstance(prover.scheme, NestedScheme) else "pair catalogue"
            print(f"  {label + ':':19}{prover.catalogue_storage_bits:,} packed bits")
        if prover.honest_storage_bits:
            ratio = prover.storage_bits() / prover.honest_storage_bits
            print(f"  honest plot:       {prover.honest_storage_bits:,} packed bits")
            print(f"  storage vs honest: {ratio:.1%}")
    elif isinstance(prover.scheme, (PairedScheme, NestedScheme)):
        print(f"  plot coverage:     {len(prover.plot) / params.N:.1%}")
    elif isinstance(prover, HonestProver):
        print(f"  distinct outputs:  {len(prover.plot):,}")
        print(f"  collisions:        {params.N - len(prover.plot):,}")
    print(f"  setup evaluations: {prover.queries:,}")
    print(f"  setup time:        {setup_seconds:.3f} s")


def submit_batch(prover: Prover, challenges: tuple[int, ...]):
    """Time one submission after the entire batch has been selected."""
    start = time.perf_counter()
    answers = prover.answer_batch(challenges)
    return answers, time.perf_counter() - start


def calibrate_honest_tau_ms(prover: Prover) -> float:
    """Measure the median honest response time for a one-challenge submission."""
    verifier = Verifier(prover.scheme, rng_seed=prover.scheme.params.seed)
    samples = [(verifier.new_challenge(),) for _ in range(101)]
    response_times = []
    answer_times = []
    for sample in samples:
        answers, elapsed = submit_batch(prover, sample)
        response_times.append(elapsed)
        if answers[0] is not None:
            answer_times.append(elapsed)
    # A nested plot can be empty, in which case every submission is a miss.
    tau = median(answer_times or response_times)
    return 1000 * max(tau, time.get_clock_info("perf_counter").resolution)


def run_trials(
    prover: Prover, verifier: Verifier, count: int, trials: int, *, require_all: bool = True, threshold: Optional[int] = None, batch: bool = False, verbose: bool = False
) -> Optional[int]:
    if require_all and threshold is None: threshold = count
    deadline = verifier.max_response_time_ms
    if deadline is not None: print(f"Response limit: {deadline:g} ms per {'batch' if batch else 'challenge'}")
    accepted_trials = 0
    on_time_submissions = 0
    valid_answers = 0
    attempted = 0
    response_seconds = 0.0
    verification_seconds = 0.0
    setup_calls = prover.queries
    verifier_calls = verifier.f.calls
    for trial in range(1, trials + 1):
        on_time = True
        valid_count = 0
        if batch:
            if isinstance(verifier.scheme, (PairedScheme, NestedScheme)):
                challenges = tuple(verifier.new_challenge() for _ in range(count))
            else:
                challenges = verifier.new_batch(count)
            answers, response_time = submit_batch(prover, challenges)
            response_ms = response_time * 1000
            response_seconds += response_time
            on_time = deadline is None or response_ms <= deadline
            on_time_submissions += on_time

            verification_start = time.perf_counter()
            validity = [verifier.check_answer(challenge, answer) for challenge, answer in zip(challenges, answers, strict=True)]
            verification_seconds += time.perf_counter() - verification_start
            valid_count = sum(validity)
            attempted += count
            for index, (challenge, answer, valid) in enumerate(zip(challenges, answers, validity), 1):
                if valid and not verbose: continue # only show invalid  answers by default
                status = "valid" if valid else "invalid"
                print(f"  #{index:<3} y = {challenge:<8} answer = {answer!s:<8} {status}")
        else:
            for index in range(1, count + 1):
                challenge = verifier.new_challenge()
                calls_before = prover.queries
                response_start = time.perf_counter()
                answer = prover.answer(challenge)
                response_time = time.perf_counter() - response_start
                response_ms = response_time * 1000
                response_seconds += response_time

                verification_start = time.perf_counter()
                valid = verifier.check(challenge, answer, response_time_ms=response_ms)
                verification_seconds += time.perf_counter() - verification_start
                valid_count += valid
                attempted += 1

                if deadline is not None and response_ms > deadline:
                    status = "timed out"
                else:
                    status = "accepted" if valid else "rejected"
                work = prover.queries - calls_before
                print(
                    f"  #{index:<3} y = {challenge:<8} answer = {answer!s:<8} {status:<9} "
                    f"({work} function calls, {response_ms:.4f} ms)"
                )
                if require_all and not valid:
                    break
        valid_answers += valid_count
        result = f"Trial {trial}: {valid_count}/{count} answers valid."
        if batch:
            status = "on time" if on_time else "timed out"
            result += f" Submission {status} ({response_ms:.4f} ms)."
        if threshold is not None:
            accepted = on_time and valid_count >= threshold
            accepted_trials += accepted
            result += " Proof accepted" if accepted else " Proof rejected"
            if not batch and require_all and not accepted and deadline is not None:
                result += " (classified as adversary)"
        print(result)

    print(f"\nChallenges attempted: {attempted}/{count * trials}")
    print(f"Valid answers: {valid_answers}/{attempted} attempted ({valid_answers / attempted:.1%})")
    if batch and deadline is not None:
        print(f"Submissions on time: {on_time_submissions}/{trials} ({on_time_submissions / trials:.1%})")
    if threshold is not None:
        print(f"Trials accepted: {accepted_trials}/{trials} ({accepted_trials / trials:.1%})")
    print(f"Online prover evaluations: {prover.queries - setup_calls:,}")
    print(f"Verifier evaluations (including challenge generation): {verifier.f.calls - verifier_calls:,}")
    print(f"Total response time: {response_seconds * 1000:.4f} ms")
    print(f"Verification time: {verification_seconds * 1000:.4f} ms")
    return None if threshold is None else accepted_trials
