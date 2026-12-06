from __future__ import annotations

from ratelimiter.algorithms.base import RateLimitAlgorithm
from ratelimiter.clock import Clock, MonotonicClock


class TokenBucket(RateLimitAlgorithm):
    """Up to `capacity` tokens, refilled lazily at `refill_rate` tokens/sec.

    YOUR TURN: fill in the three TODOs, then run `uv run pytest -v`.
    """

    def __init__(self, capacity: int, refill_rate: float, clock: Clock | None = None) -> None:
        # TODO 1: validation + state
        #   - raise ValueError if capacity < 1 or refill_rate <= 0
        #   - store capacity, refill_rate, and the clock (default: MonotonicClock())
        #   - state: self._tokens (float) -> should the bucket start empty or full?
        #            self._last_refill    -> what time value goes here?
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        if refill_rate <= 0:
            raise ValueError("refil rate must be grater than 0")
        self._capacity = capacity

        raise NotImplementedError

    def _refill(self) -> None:
        # TODO 2: lazy refill (only called from allow)
        #   - elapsed = now - last refill
        #   - add elapsed * refill_rate, but never exceed capacity
        #   - move last refill forward to now
        raise NotImplementedError

    def allow(self) -> bool:
        # TODO 3: refill first, then try to take ONE token
        #   - enough tokens?  -> take 1, return True
        #   - otherwise       -> return False (and take nothing!)
        raise NotImplementedError
