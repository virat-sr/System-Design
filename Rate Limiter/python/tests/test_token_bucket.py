"""Token Bucket behaviour tests, written BEFORE the implementation (TDD).

These tests check behaviour only: they call allow() and never read
private fields like _tokens. Any implementation that behaves correctly passes,
which leaves the internals free to change (e.g. to Redis state in Step 7).

Each test is named after the rule it checks, and its comment notes the bug
it exists to catch.
"""
import pytest

from ratelimiter.algorithms.token_bucket import TokenBucket
from ratelimiter.clock import FakeClock


def make(capacity: int = 5, refill_rate: float = 1.0) -> tuple[TokenBucket, FakeClock]:
    """Build a bucket on a FakeClock. Returns the clock too, so the test can
    move time. The defaults match the timeline table in REQUIREMENTS.md."""
    clock = FakeClock()
    return TokenBucket(capacity, refill_rate, clock=clock), clock


def drain(bucket: TokenBucket, n: int) -> None:
    """Use up n tokens AND check that each of those requests was allowed."""
    for _ in range(n):
        # `is True`, not `== True`: catches allow() returning 1 or a truthy object.
        assert bucket.allow() is True


# --- behaviour from the timeline table (capacity 5, rate 1/s) ---------------

def test_starts_full_and_allows_burst_up_to_capacity():
    # Catches: a bucket that starts empty, or capacity off by one.
    bucket, _ = make()
    drain(bucket, 5)
    assert bucket.allow() is False


def test_refills_one_token_per_second():
    # Catches: no refill at all, or refilling more than elapsed * rate.
    bucket, clock = make()
    drain(bucket, 5)
    clock.advance(1.0)
    assert bucket.allow() is True
    assert bucket.allow() is False


def test_half_a_token_is_not_enough():
    # Catches: int tokens (the 0.5 is thrown away), or `> 1` instead of `>= 1`.
    bucket, clock = make()
    drain(bucket, 5)
    clock.advance(0.5)
    assert bucket.allow() is False   # 0.5 tokens
    clock.advance(0.5)
    assert bucket.allow() is True    # the 0.5 was kept, now 1.0


def test_refill_is_capped_at_capacity():
    # Catches: missing min(capacity, ...). Without the cap, an idle user
    # builds up unlimited tokens and could send a huge burst.
    bucket, clock = make()
    drain(bucket, 5)
    clock.advance(100)               # would be 100 tokens without the cap
    drain(bucket, 5)
    assert bucket.allow() is False


def test_rejections_do_not_consume_tokens():
    # Catches: subtracting BEFORE checking. Tokens would go negative and
    # every rejected retry would push the user's recovery further away.
    bucket, clock = make()
    drain(bucket, 5)
    for _ in range(50):
        assert bucket.allow() is False
    clock.advance(1.0)
    assert bucket.allow() is True    # tokens never went negative


def test_fractional_refill_rate():
    # Catches: integer maths, or mixing up rate (tokens/s) with interval (s/token).
    bucket, clock = make(capacity=1, refill_rate=0.5)   # 1 token every 2 s
    drain(bucket, 1)
    clock.advance(1.0)
    assert bucket.allow() is False
    clock.advance(1.0)
    assert bucket.allow() is True


# --- configuration ----------------------------------------------------------

@pytest.mark.parametrize("capacity, refill_rate", [(0, 1.0), (-1, 1.0), (5, 0), (5, -1.0)])
def test_invalid_config_raises(capacity, refill_rate):
    # Design choice: fail loudly at construction. capacity<1 can never allow
    # anything; rate<=0 never refills. rate=0 as "fixed quota" is a different
    # feature, so it's rejected here.
    with pytest.raises(ValueError):
        TokenBucket(capacity, refill_rate)


def test_default_clock_is_real_monotonic_time():
    # Catches: forgetting the MonotonicClock default. Real time, but no
    # sleep needed: two back-to-back calls refill almost nothing.
    bucket = TokenBucket(1, 1.0)     # no clock given
    assert bucket.allow() is True
    assert bucket.allow() is False
