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
