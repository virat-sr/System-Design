"""Clocks for the rate limiter.

Rule for the whole project: algorithms NEVER call time.* directly; a Clock is
passed in instead (dependency injection).
  - Production uses MonotonicClock.
  - Tests use FakeClock and move time by hand, so "wait 100 seconds" takes
    0 real seconds and lands exactly where we want (no flaky sleep()).
"""
from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    """Anything with a `now() -> float` method counts as a Clock.

    Protocol = structural typing ("if it has the method, it fits"); classes
    don't need to inherit from Clock. Go interfaces work the same way, so this
    becomes `type Clock interface { Now() float64 }` in Step 3.
    """

    def now(self) -> float:
        """Seconds as a float. Only the DIFFERENCE between two calls is
        meaningful; the absolute value has no meaning."""
        ...


class MonotonicClock:
    """The production clock."""

    def now(self) -> float:
        # time.monotonic() rather than time.time():
        #   - time.time() is the wall clock. NTP or a manual change can move it
        #     BACKWARDS, which would make `elapsed` negative and remove tokens
        #     from a user's bucket.
        #   - time.monotonic() is guaranteed never to go backwards. Its zero
        #     point is arbitrary (often system boot), which is fine because we
        #     only ever subtract two readings.
        # Caveat: it's per-machine, so two servers' monotonic clocks can't be
        # compared. In Step 7 (Redis) we use Redis's TIME as the shared clock.
        return time.monotonic()


class FakeClock:
    """A test clock that only moves when the test calls advance()."""

    def __init__(self, start: float = 0.0) -> None:
        # Starting at 0 lets tests read like the timeline table (t=0, t=1, ...).
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        # Keep the same promise as a monotonic clock, so a test can't create
        # a situation that production never could.
        if seconds < 0:
            raise ValueError("time only moves forward")
        self._now += seconds
