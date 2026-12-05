"""The Strategy interface that every rate-limiting algorithm implements.

Token Bucket, Fixed Window, Sliding Window Log/Counter and Leaky Bucket
(Steps 1-2) all subclass RateLimitAlgorithm. Code above them (the RateLimiter
in Step 3, the HTTP middleware in Step 5) depends only on this interface, so
algorithms can be swapped through configuration without changing any caller.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class RateLimitAlgorithm(ABC):
    """One instance holds the state for ONE key (one user / IP / API key).

    That's why allow() takes no `key` argument: a bucket doesn't know or care
    whose bucket it is. Mapping key -> instance is the RateLimiter's job
    (Step 3). Keeping the two apart (single responsibility) is what lets
    us later move the state to Redis without touching the algorithm logic.

    ABC (not Protocol, as in clock.py) on purpose: an algorithm should
    explicitly DECLARE that it's a rate-limit algorithm, and Python refuses
    to create a subclass that forgot to implement allow().
    """

    @abstractmethod
    def allow(self) -> bool:
        """Record one request and decide whether it may proceed.

        Returns True (allowed; capacity spent) or False (reject with
        HTTP 429; NO capacity spent). Step 5 extends this into a Decision
        with remaining/reset_at so the middleware can set X-RateLimit-* headers.
        """
