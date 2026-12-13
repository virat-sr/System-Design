"""Phase 7: NotificationService — full pipeline orchestrator."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dataclasses import dataclass
from typing import Optional
from models import (
    ChannelType, DeliveryResult, DeliveryStatus, Priority,
    Notification, User, NotificationLog,
)
from channels import (
    NotificationChannel, SendResult, ChannelRegistry,
    EmailChannel, SMSChannel, PushChannel,
)
from reliability import RetryPolicy, CircuitBreaker, FallbackChain
from dedup_rate_template import (
    IdempotencyChecker, SlidingWindowRateLimiter, TemplateEngine,
)
from priority import PriorityRouter, QuietHoursScheduler, PreferenceService


class NotificationService:
    """Full pipeline: dedup -> rate limit -> preferences -> quiet hours
    -> template -> priority queue -> fallback delivery.
    """

    def __init__(self):
        # Channels
        self.registry = ChannelRegistry()
        self.registry.register(EmailChannel())
        self.registry.register(SMSChannel())
        self.registry.register(PushChannel())

        # Reliability
        self.retry_policy = RetryPolicy(max_retries=2, base_backoff_s=0.01, jitter=False)
        self.breakers: dict[ChannelType, CircuitBreaker] = {
            ct: CircuitBreaker(failure_threshold=5, recovery_timeout_s=30)
            for ct in ChannelType
        }
        self.fallback = FallbackChain(self.registry, self.retry_policy, self.breakers)

        # Dedup + Rate limit
        self.dedup = IdempotencyChecker(ttl_seconds=86400)
        self.rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=3600)

        # Templates
        self.templates = TemplateEngine()

        # Priority + Scheduling
        self.router = PriorityRouter()
        self.scheduler = QuietHoursScheduler()
        self.pref_service = PreferenceService()

        # Audit log
        self.logs: list[NotificationLog] = []

    def register_template(self, template_id: str, template: str) -> None:
        self.templates.register(template_id, template)

    def register_user(self, user: User) -> None:
        self.pref_service.store(user.user_id, user.preferences)

    def send(self, notification: Notification, user: User,
             current_hour: Optional[int] = None) -> DeliveryResult:
        """Full pipeline. Returns delivery result."""
        uid = user.user_id
        nid = notification.notification_id
        print(f"\n  [{nid}] {notification.priority.value}: "
              f"{notification.template_id} -> {user.name}")

        # Step 1: Dedup
        dedup_key = self.dedup.make_key(
            notification.source, notification.template_id, nid
        )
        if self.dedup.is_duplicate(dedup_key):
            print(f"    DEDUP: duplicate -- skipping")
            return DeliveryResult.DUPLICATE

        # Step 2: Rate limit (critical bypasses)
        if not self.rate_limiter.allow(uid, notification.priority):
            print(f"    RATE LIMITED: {uid} exceeded cap")
            return DeliveryResult.RATE_LIMITED

        # Step 3: Preferences
        prefs = self.pref_service.get(uid, notification.priority)
        if prefs is None:
            print(f"    NO CHANNEL: preference lookup failed (fail-closed)")
            return DeliveryResult.NO_CHANNEL

        # Step 4: Quiet hours (critical bypasses)
        if not notification.is_critical and prefs.is_quiet_hours(current_hour):
            print(f"    DEFERRED: quiet hours -- will deliver later")
            return DeliveryResult.DEFERRED

        # Step 5: Render template
        content = self.templates.render(notification.template_id, notification.variables)
        if content is None:
            content = str(notification.variables)  # fallback: raw variables

        print(f"    Content: {content}")

        # Step 6: Get active channels + endpoints
        channels = prefs.get_active_channels()
        if not channels:
            print(f"    NO CHANNEL: user has no active channels")
            return DeliveryResult.NO_CHANNEL

        endpoints = {ct: user.get_endpoint(ct) for ct in channels}

        # Step 7: Deliver via fallback chain
        # Critical: skip queue, deliver directly
        if notification.is_critical:
            print(f"    CRITICAL: direct delivery (skip queue)")
        else:
            print(f"    Queued as {notification.priority.value}")

        success, attempts = self.fallback.deliver(channels, endpoints, content)

        # Log attempts
        for attempt in attempts:
            status = DeliveryStatus.SENT if attempt.result.success else DeliveryStatus.FAILED
            self.logs.append(NotificationLog(
                notification_id=nid,
                user_id=uid,
                channel=attempt.channel,
                status=status,
                provider_message_id=attempt.result.provider_message_id,
                error=attempt.result.error,
            ))

        if success:
            delivered_via = next(a for a in attempts if a.result.success)
            print(f"    DELIVERED via {delivered_via.channel.value} "
                  f"(msg_id: {delivered_via.result.provider_message_id})")
            return DeliveryResult.SUCCESS
        else:
            print(f"    ALL FAILED")
            return DeliveryResult.ALL_FAILED


# -- Demo: Full pipeline ----------------------------------------------

def demo():
    print("=== Phase 7: Full Notification Pipeline ===")

    svc = NotificationService()

    # Register templates
    svc.register_template("order_confirmed",
        "Hi {{name}}, your order #{{order_id}} for {{total}} is confirmed!")
    svc.register_template("2fa_code",
        "Your verification code is {{code}}. Expires in 5 minutes.")
    svc.register_template("promo",
        "{{name}}, {{discount}} off everything this weekend!")
    svc.register_template("shipping",
        "{{name}}, order #{{order_id}} shipped! Track: {{url}}")

    # Create users
    from models import UserPreferences

    alice = User(
        user_id="u42", name="Alice",
        email="alice@example.com",
        phone="+1234567890",
        device_token="fcm_alice",
    )
    svc.register_user(alice)

    bob = User(
        user_id="u99", name="Bob",
        email="bob@example.com",
        phone=None,
        device_token="expired_token",  # stale!
        preferences=UserPreferences(
            preferred_channels=[ChannelType.PUSH, ChannelType.EMAIL],
            opt_outs={ChannelType.SMS},
        ),
    )
    svc.register_user(bob)

    # --- Scenario 1: Normal transactional ---
    print("\n" + "=" * 55)
    print("SCENARIO 1: Order confirmation (transactional)")
    print("=" * 55)

    n1 = Notification.create("order_confirmed",
        {"name": "Alice", "order_id": "ORD-101", "total": "$49.99"},
        Priority.TRANSACTIONAL, "orders")
    result = svc.send(n1, alice, current_hour=14)
    print(f"\n  Result: {result.value}")

    # --- Scenario 2: Duplicate (retry after crash) ---
    print("\n" + "=" * 55)
    print("SCENARIO 2: Duplicate send (crash recovery)")
    print("=" * 55)

    result = svc.send(n1, alice, current_hour=14)
    print(f"\n  Result: {result.value}")

    # --- Scenario 3: Critical 2FA ---
    print("\n" + "=" * 55)
    print("SCENARIO 3: 2FA code (critical, 11pm quiet hours)")
    print("=" * 55)

    n3 = Notification.create("2fa_code",
        {"code": "847291"},
        Priority.CRITICAL, "auth")
    result = svc.send(n3, alice, current_hour=23)  # 11pm
    print(f"\n  Result: {result.value}")

    # --- Scenario 4: Marketing during quiet hours ---
    print("\n" + "=" * 55)
    print("SCENARIO 4: Marketing email during quiet hours")
    print("=" * 55)

    n4 = Notification.create("promo",
        {"name": "Alice", "discount": "30%"},
        Priority.MARKETING, "marketing")
    result = svc.send(n4, alice, current_hour=23)  # 11pm
    print(f"\n  Result: {result.value}")

    # --- Scenario 5: Fallback (stale push token) ---
    print("\n" + "=" * 55)
    print("SCENARIO 5: Fallback (Bob has stale push token)")
    print("=" * 55)

    n5 = Notification.create("shipping",
        {"name": "Bob", "order_id": "ORD-202", "url": "track.example.com/xyz"},
        Priority.TRANSACTIONAL, "orders")
    result = svc.send(n5, bob, current_hour=14)
    print(f"\n  Result: {result.value}")

    # --- Audit log ---
    print("\n" + "=" * 55)
    print("AUDIT LOG")
    print("=" * 55)
    print()

    for log in svc.logs:
        print(f"  [{log.notification_id}] {log.channel.value:>5} "
              f"{log.status.value:>8} "
              f"{'msg=' + log.provider_message_id if log.provider_message_id else log.error or ''}")


if __name__ == "__main__":
    demo()
