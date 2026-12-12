"""Phase 3: Reliability -- retry with backoff, fallback chain, circuit breaker."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import time
import random
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum
from models import ChannelType, DeliveryStatus, Priority
from channels import (
    NotificationChannel, SendResult, ChannelRegistry,
    EmailChannel, SMSChannel, PushChannel,
)


# -- Retry Policy -----------------------------------------------------

@dataclass
class RetryPolicy:
    """Exponential backoff with jitter."""
    max_retries: int = 3
    base_backoff_s: float = 0.1  # small for demo (production: 1.0)
    max_backoff_s: float = 10.0
    jitter: bool = True

    def get_delay(self, attempt: int) -> float:
        """delay = base * 2^attempt + random jitter"""
        delay = self.base_backoff_s * (2 ** attempt)
        delay = min(delay, self.max_backoff_s)
        if self.jitter:
            delay += random.uniform(0, self.base_backoff_s)
        return delay

    def attempt_send(self, channel: NotificationChannel,
                     recipient: str, content: str) -> SendResult:
        """Try sending with retries. Returns final result."""
        last_result = None

        for attempt in range(self.max_retries + 1):  # +1 for initial attempt
            result = channel.send(recipient, content)

            if result.success:
                if attempt > 0:
                    print(f"      Succeeded on attempt {attempt + 1}")
                return result

            last_result = result

            # Fatal error -- don't retry
            if not result.retryable:
                print(f"      Fatal error: {result.error} -- skipping retries")
                return result

            # Retryable -- backoff and try again
            if attempt < self.max_retries:
                delay = self.get_delay(attempt)
                print(f"      Attempt {attempt + 1} failed: {result.error} "
                      f"-- retry in {delay:.2f}s")
                time.sleep(delay)

        print(f"      All {self.max_retries + 1} attempts exhausted")
        return last_result


# -- Circuit Breaker --------------------------------------------------

class CircuitState(Enum):
    CLOSED = "CLOSED"      # normal, requests flow through
    OPEN = "OPEN"          # broken, reject all requests
    HALF_OPEN = "HALF_OPEN"  # probing, allow one request to test


class CircuitBreaker:
    """Prevents hammering a downed provider.

    CLOSED -> (failures >= threshold) -> OPEN
    OPEN -> (recovery_timeout elapsed) -> HALF_OPEN
    HALF_OPEN -> (probe succeeds) -> CLOSED
    HALF_OPEN -> (probe fails) -> OPEN
    """

    def __init__(self, failure_threshold: int = 3,
                 recovery_timeout_s: float = 5.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.last_failure_time: float = 0

    def allow_request(self) -> bool:
        """Should we allow a request through?"""
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            # Check if recovery timeout has elapsed
            if time.time() - self.last_failure_time >= self.recovery_timeout_s:
                self.state = CircuitState.HALF_OPEN
                print(f"      Circuit: OPEN -> HALF_OPEN (probing)")
                return True  # allow one probe request
            return False
        if self.state == CircuitState.HALF_OPEN:
            return True  # allow probe
        return False

    def record_success(self) -> None:
        """Call after successful send."""
        if self.state == CircuitState.HALF_OPEN:
            print(f"      Circuit: HALF_OPEN -> CLOSED (probe succeeded)")
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        """Call after failed send."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN
            print(f"      Circuit: HALF_OPEN -> OPEN (probe failed)")
        elif self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN
            print(f"      Circuit: CLOSED -> OPEN "
                  f"(failures={self.failure_count} >= threshold={self.failure_threshold})")


# -- Fallback Chain (Chain of Responsibility) -------------------------

@dataclass
class DeliveryAttempt:
    """Record of trying one channel."""
    channel: ChannelType
    result: SendResult
    attempts: int


class FallbackChain:
    """Try channels in preference order. Retry each. DLQ on total failure."""

    def __init__(self, registry: ChannelRegistry,
                 retry_policy: RetryPolicy,
                 circuit_breakers: Optional[dict[ChannelType, CircuitBreaker]] = None):
        self.registry = registry
        self.retry_policy = retry_policy
        self.breakers = circuit_breakers or {}

    def deliver(self, channels: list[ChannelType],
                endpoints: dict[ChannelType, Optional[str]],
                content: str) -> tuple[bool, list[DeliveryAttempt]]:
        """Try each channel in order. Returns (success, attempts_log)."""
        attempts_log = []

        for ch_type in channels:
            recipient = endpoints.get(ch_type)
            channel = self.registry.get(ch_type)

            if not channel:
                print(f"    [{ch_type.value}] Channel not registered -- skip")
                continue

            if not recipient:
                print(f"    [{ch_type.value}] No endpoint -- skip")
                continue

            # Circuit breaker check
            breaker = self.breakers.get(ch_type)
            if breaker and not breaker.allow_request():
                print(f"    [{ch_type.value}] Circuit OPEN -- skip")
                attempts_log.append(DeliveryAttempt(
                    channel=ch_type,
                    result=SendResult(success=False, retryable=True,
                                     error="Circuit breaker open"),
                    attempts=0,
                ))
                continue

            print(f"    [{ch_type.value}] Trying...")
            result = self.retry_policy.attempt_send(channel, recipient, content)

            # Update circuit breaker
            if breaker:
                if result.success:
                    breaker.record_success()
                elif result.retryable:
                    breaker.record_failure()

            attempts_log.append(DeliveryAttempt(
                channel=ch_type, result=result,
                attempts=self.retry_policy.max_retries + 1,
            ))

            if result.success:
                return True, attempts_log

            print(f"    [{ch_type.value}] Exhausted -- falling back")

        # All channels failed -> DLQ candidate
        print(f"    [DLQ] All channels exhausted -- notification goes to Dead Letter Queue")
        return False, attempts_log


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 3: Reliability ===\n")

    # --- Test 1: Retry with exponential backoff ---
    print("=" * 55)
    print("TEST 1: Retry with exponential backoff")
    print("=" * 55)
    print()

    policy = RetryPolicy(max_retries=3, base_backoff_s=0.05, jitter=False)
    print("  Backoff delays (base=0.05s):")
    for i in range(4):
        print(f"    Attempt {i}: delay = {policy.get_delay(i):.2f}s")

    # Email that fails twice then succeeds
    print("\n  Sending to flaky email provider (50% failure rate):")
    random.seed(42)  # reproducible
    channel = EmailChannel(failure_rate=0.5)
    result = policy.attempt_send(channel, "alice@example.com", "Hello")
    print(f"  Final: success={result.success}")

    # --- Test 2: Fallback chain ---
    print()
    print("=" * 55)
    print("TEST 2: Fallback chain (Email -> Push -> SMS)")
    print("=" * 55)
    print()

    registry = ChannelRegistry()
    registry.register(EmailChannel(mode="down"))  # Email is DOWN
    registry.register(PushChannel())               # Push works
    registry.register(SMSChannel())                # SMS works

    policy = RetryPolicy(max_retries=2, base_backoff_s=0.01, jitter=False)
    chain = FallbackChain(registry, policy)

    channels = [ChannelType.EMAIL, ChannelType.PUSH, ChannelType.SMS]
    endpoints = {
        ChannelType.EMAIL: "alice@example.com",
        ChannelType.PUSH: "fcm_token_abc",
        ChannelType.SMS: "+1234567890",
    }

    print("  Email is DOWN. Fallback chain:")
    success, log = chain.deliver(channels, endpoints, "Order #123 confirmed")
    print(f"\n  Result: {'DELIVERED' if success else 'FAILED'}")
    print(f"  Delivered via: {log[-1].channel.value if success else 'NONE'}")

    # --- Test 3: All channels down -> DLQ ---
    print()
    print("=" * 55)
    print("TEST 3: All channels down -> DLQ")
    print("=" * 55)
    print()

    all_down = ChannelRegistry()
    all_down.register(EmailChannel(mode="down"))
    all_down.register(PushChannel(mode="down"))
    all_down.register(SMSChannel(mode="down"))

    chain_down = FallbackChain(all_down, policy)
    success, log = chain_down.deliver(channels, endpoints, "Payment failed!")
    print(f"\n  Result: {'DELIVERED' if success else 'ALL FAILED -> DLQ'}")

    # --- Test 4: Circuit breaker ---
    print()
    print("=" * 55)
    print("TEST 4: Circuit breaker")
    print("=" * 55)
    print()

    breaker = CircuitBreaker(failure_threshold=3, recovery_timeout_s=0.5)
    email_down = EmailChannel(mode="down")

    print("  Sending 5 requests to downed email provider:")
    for i in range(5):
        if breaker.allow_request():
            result = email_down.send("alice@example.com", "test")
            if result.retryable:
                breaker.record_failure()
            print(f"    Request {i+1}: sent, failed. "
                  f"Circuit={breaker.state.value}, failures={breaker.failure_count}")
        else:
            print(f"    Request {i+1}: BLOCKED by circuit breaker. "
                  f"Circuit={breaker.state.value}")

    print(f"\n  Circuit is OPEN. Waiting {breaker.recovery_timeout_s}s for recovery...")
    time.sleep(breaker.recovery_timeout_s + 0.1)

    # Provider recovers
    email_ok = EmailChannel(mode="normal")
    if breaker.allow_request():
        result = email_ok.send("alice@example.com", "test")
        if result.success:
            breaker.record_success()
        print(f"    Probe request: success={result.success}. "
              f"Circuit={breaker.state.value}")

    # --- Test 5: Fatal vs retryable in fallback ---
    print()
    print("=" * 55)
    print("TEST 5: Fatal error skips retries, falls back immediately")
    print("=" * 55)
    print()

    registry2 = ChannelRegistry()
    registry2.register(EmailChannel())
    registry2.register(PushChannel())
    registry2.register(SMSChannel())

    chain2 = FallbackChain(registry2, RetryPolicy(max_retries=3, base_backoff_s=0.01))

    # User has stale push token and no phone
    print("  User: stale push token, no phone, valid email")
    endpoints2 = {
        ChannelType.EMAIL: "alice@example.com",
        ChannelType.PUSH: "expired_token",  # stale -- fatal
        ChannelType.SMS: None,              # no phone
    }
    channels2 = [ChannelType.PUSH, ChannelType.SMS, ChannelType.EMAIL]

    success, log = chain2.deliver(channels2, endpoints2, "Your 2FA code: 847291")
    print(f"\n  Result: {'DELIVERED' if success else 'FAILED'}")
    if success:
        print(f"  Push failed (stale token), SMS skipped (no phone), "
              f"fell back to EMAIL")


if __name__ == "__main__":
    demo()
