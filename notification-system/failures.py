"""Phase 6: Failure modes, scaling math, DLQ, token hygiene."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import time
from dataclasses import dataclass, field
from typing import Optional
from models import ChannelType, Priority, DeliveryStatus, Notification


# -- Dead Letter Queue ------------------------------------------------

@dataclass
class DLQEntry:
    """Failed notification in the Dead Letter Queue."""
    notification: Notification
    user_id: str
    failed_channels: list[ChannelType]
    last_error: str
    failed_at: float = field(default_factory=time.time)
    retry_count: int = 0


class DeadLetterQueue:
    """Holds notifications that exhausted all channels and retries.

    Operator actions: inspect, replay, discard.
    """

    def __init__(self):
        self.entries: list[DLQEntry] = []

    def add(self, entry: DLQEntry) -> None:
        self.entries.append(entry)
        print(f"    [DLQ] Added: {entry.notification.template_id} "
              f"for {entry.user_id} -- {entry.last_error}")

    def inspect(self) -> list[DLQEntry]:
        return list(self.entries)

    def replay(self, index: int) -> Optional[DLQEntry]:
        """Remove entry from DLQ for reprocessing."""
        if 0 <= index < len(self.entries):
            entry = self.entries.pop(index)
            entry.retry_count += 1
            return entry
        return None

    def discard(self, index: int) -> Optional[DLQEntry]:
        """Permanently discard a DLQ entry."""
        if 0 <= index < len(self.entries):
            return self.entries.pop(index)
        return None


# -- Token Hygiene ----------------------------------------------------

class DeviceTokenRegistry:
    """Tracks device tokens and invalidates stale ones.

    Production: provider returns NOT_REGISTERED (FCM) or 410 Gone (APNs).
    We immediately invalidate the token so future notifications don't waste time.
    Sweep: tokens unused for 90 days get batch-removed.
    """

    def __init__(self):
        self._tokens: dict[str, dict] = {}  # user_id -> {token, last_used, valid}

    def register(self, user_id: str, token: str) -> None:
        self._tokens[user_id] = {
            "token": token,
            "last_used": time.time(),
            "valid": True,
        }

    def get_token(self, user_id: str) -> Optional[str]:
        entry = self._tokens.get(user_id)
        if entry and entry["valid"]:
            entry["last_used"] = time.time()
            return entry["token"]
        return None

    def invalidate(self, user_id: str, reason: str) -> None:
        """Invalidate token on provider error (NOT_REGISTERED, 410 Gone)."""
        if user_id in self._tokens:
            self._tokens[user_id]["valid"] = False
            print(f"    [TOKEN] Invalidated {user_id}: {reason}")

    def sweep_stale(self, max_age_seconds: float = 90 * 86400) -> int:
        """Remove tokens unused for N days. Production: 90 days."""
        now = time.time()
        stale = [
            uid for uid, entry in self._tokens.items()
            if now - entry["last_used"] > max_age_seconds
        ]
        for uid in stale:
            del self._tokens[uid]
        return len(stale)

    def stats(self) -> dict:
        valid = sum(1 for e in self._tokens.values() if e["valid"])
        invalid = sum(1 for e in self._tokens.values() if not e["valid"])
        return {"total": len(self._tokens), "valid": valid, "invalid": invalid}


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 6: Failure Modes + Scaling ===\n")

    # ============================================================
    # Scaling math
    # ============================================================
    print("=" * 55)
    print("SCALING MATH")
    print("=" * 55)
    print()

    daily = 10_000_000
    peak_per_sec = 10_000

    print(f"  Daily volume:  {daily:>15,} notifications")
    print(f"  Peak rate:     {peak_per_sec:>15,}/sec")
    print()

    # Channel split
    push_pct, email_pct, sms_pct = 0.60, 0.30, 0.10
    push_peak = int(peak_per_sec * push_pct)
    email_peak = int(peak_per_sec * email_pct)
    sms_peak = int(peak_per_sec * sms_pct)

    print(f"  Channel split at peak:")
    print(f"    Push:  {push_peak:,}/sec  ({push_pct:.0%})")
    print(f"    Email: {email_peak:,}/sec ({email_pct:.0%})")
    print(f"    SMS:   {sms_peak:,}/sec  ({sms_pct:.0%})")
    print()

    # Workers
    worker_capacity = 100  # requests/sec per worker
    print(f"  Workers needed (@ {worker_capacity}/sec each, 1.5x headroom):")
    for name, peak in [("Push", push_peak), ("Email", email_peak), ("SMS", sms_peak)]:
        workers = peak // worker_capacity
        with_headroom = int(workers * 1.5)
        print(f"    {name:>5}: {workers} base, {with_headroom} with headroom")
    print()

    # Storage
    dedup_key_size = 150  # bytes (key + Redis overhead)
    dedup_total = daily * dedup_key_size
    print(f"  Storage:")
    print(f"    Dedup keys (24hr): {daily:,} x {dedup_key_size}B = "
          f"{dedup_total / 1e9:.1f} GB Redis")

    pref_size = 1024  # 1KB per user
    users = 1_000_000_000  # 1B users
    pref_total = users * pref_size
    dau = 100_000_000  # 100M DAU
    cache_total = dau * pref_size
    print(f"    Preferences DB:    {users/1e9:.0f}B users x 1KB = "
          f"{pref_total / 1e12:.0f} TB Postgres")
    print(f"    Preferences cache: {dau/1e6:.0f}M DAU x 1KB = "
          f"{cache_total / 1e9:.0f} GB Redis")
    print()

    # Latency budget
    print(f"  Latency budget (critical, <1s total):")
    steps = [
        ("API receive", 10),
        ("Dedup (Redis)", 1),
        ("Preference (Redis cache)", 1),
        ("Template render", 1),
        ("Queue publish (Kafka)", 5),
        ("Queue->Worker pickup", 50),
        ("Worker logic", 2),
        ("Provider call (FCM)", 430),
    ]
    total = sum(ms for _, ms in steps)
    print(f"    {'Step':<30} {'ms':>5}")
    print(f"    {'-'*30} {'-'*5}")
    for step, ms in steps:
        print(f"    {step:<30} {ms:>5}")
    print(f"    {'-'*30} {'-'*5}")
    print(f"    {'TOTAL':<30} {total:>5}")
    print(f"    {'Budget':<30} {'1000':>5}")
    print(f"    {'Headroom':<30} {1000 - total:>5}")

    # ============================================================
    # DLQ demo
    # ============================================================
    print()
    print("=" * 55)
    print("DEAD LETTER QUEUE")
    print("=" * 55)
    print()

    dlq = DeadLetterQueue()

    # Simulate failed notifications
    n1 = Notification.create("payment_failed", {"amount": "$99"},
                             Priority.TRANSACTIONAL, "billing")
    n2 = Notification.create("promo", {"discount": "40%"},
                             Priority.MARKETING, "marketing")

    dlq.add(DLQEntry(
        notification=n1, user_id="u42",
        failed_channels=[ChannelType.EMAIL, ChannelType.PUSH, ChannelType.SMS],
        last_error="All providers returned 503",
    ))
    dlq.add(DLQEntry(
        notification=n2, user_id="u99",
        failed_channels=[ChannelType.EMAIL],
        last_error="Invalid email, no other channels configured",
    ))

    print(f"\n  DLQ size: {len(dlq.entries)}")
    print(f"\n  Inspecting DLQ:")
    for i, entry in enumerate(dlq.inspect()):
        print(f"    [{i}] {entry.notification.template_id} for {entry.user_id}")
        print(f"        Failed channels: {[c.value for c in entry.failed_channels]}")
        print(f"        Error: {entry.last_error}")
        print(f"        Retries: {entry.retry_count}")

    # Replay one
    print(f"\n  Replaying entry [0] (provider might be back up):")
    replayed = dlq.replay(0)
    print(f"    Replayed: {replayed.notification.template_id}, "
          f"retry #{replayed.retry_count}")
    print(f"    DLQ size after replay: {len(dlq.entries)}")

    # Discard one
    print(f"\n  Discarding entry [0] (marketing promo, not worth retrying):")
    discarded = dlq.discard(0)
    print(f"    Discarded: {discarded.notification.template_id}")
    print(f"    DLQ size after discard: {len(dlq.entries)}")

    # ============================================================
    # Token hygiene
    # ============================================================
    print()
    print("=" * 55)
    print("TOKEN HYGIENE")
    print("=" * 55)
    print()

    registry = DeviceTokenRegistry()

    # Register tokens
    registry.register("u1", "fcm_active_token")
    registry.register("u2", "fcm_stale_token")
    registry.register("u3", "fcm_old_token")

    print(f"  Registered 3 device tokens: {registry.stats()}")

    # Simulate provider error -> invalidate
    print(f"\n  Provider returns NOT_REGISTERED for u2:")
    registry.invalidate("u2", "FCM NOT_REGISTERED")
    print(f"  Stats: {registry.stats()}")

    # Try to get invalidated token
    token = registry.get_token("u2")
    print(f"\n  Get token for u2: {token}")
    print(f"  (None -- invalidated, future sends skip push for u2)")

    # Stale sweep (simulate 90-day old token)
    registry._tokens["u3"]["last_used"] = time.time() - 100  # 100s ago for demo
    swept = registry.sweep_stale(max_age_seconds=50)  # 50s threshold for demo
    print(f"\n  Sweep stale tokens (unused >50s for demo):")
    print(f"    Swept: {swept} tokens")
    print(f"    Stats: {registry.stats()}")

    # ============================================================
    # Failure modes summary
    # ============================================================
    print()
    print("=" * 55)
    print("FAILURE MODES SUMMARY")
    print("=" * 55)
    print()

    failures = [
        ("Duplicate sends", "Crash after send, before ack",
         "Redis SETNX dedup key"),
        ("Lost notifications", "Commit offset before provider confirms",
         "Commit AFTER send, replay from DLQ"),
        ("Head-of-line blocking", "Single queue, bulk starves critical",
         "Separate topics per priority"),
        ("Provider outage", "503/timeout from SES/Twilio/FCM",
         "Circuit breaker + exponential backoff"),
        ("Thundering herd", "All clients retry at same instant",
         "Jitter on backoff delay"),
        ("Stale tokens", "User uninstalled app",
         "Invalidate on NOT_REGISTERED, sweep 90-day stale"),
        ("Notification fatigue", "Too many notifications -> user opts out",
         "Per-user rate limit + frequency cap + digest batching"),
        ("Preference service down", "Can't look up user channels",
         "Fail-open (critical), fail-closed (marketing)"),
    ]

    print(f"  {'Failure':<25} {'Cause':<40} {'Fix'}")
    print(f"  {'-'*25} {'-'*40} {'-'*40}")
    for failure, cause, fix in failures:
        print(f"  {failure:<25} {cause:<40} {fix}")


if __name__ == "__main__":
    demo()
