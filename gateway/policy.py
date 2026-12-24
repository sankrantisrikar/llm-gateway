"""The three policies this project compares. The gateway code is the same for all of them."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    name: str
    limit_concurrency: bool = True
    waiting_per_slot: float = 100.0  # with `deadline_aware` this only protects memory; the deadline check acts first
    first_token_timeout: float | None = 1.0
    stall_timeout: float | None = 1.0
    fallback: bool = True
    breaker: bool = True
    deadline_aware: bool = True
    deviations: float = 2.0

    def slots(self, provider_slots):
        return provider_slots if self.limit_concurrency else math.inf


NO_PROTECTION = Policy("none", limit_concurrency=False, waiting_per_slot=math.inf, first_token_timeout=None,
                       stall_timeout=None, fallback=False, breaker=False, deadline_aware=False)
SIMPLE_LIMITS = Policy("simple", waiting_per_slot=2.0, breaker=False, deadline_aware=False)
FULL = Policy("full")
POLICIES = {policy.name: policy for policy in (NO_PROTECTION, SIMPLE_LIMITS, FULL)}
