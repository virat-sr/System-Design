"""Phase 5: Priority isolation, quiet hours deferral, preference service."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import time
import heapq
import threading
from dataclasses import dataclass, field
from typing import Optional
from models import (
    ChannelType, Priority, Notification, User, UserPreferences,
)


# -- Priority Queue (simulates Kafka topics) --------------------------

@dataclass(order=True)
class QueuedJob:
    """Job in the priority queue. Ordered by priority then arrival time."""
    # heapq is a min-heap, lower number = higher priority
    priority_rank: int = field(compare=True)
    arrival_time: float = field(compare=True)
    notification: Notification = field(compare=False)
    user_id: str = field(compare=False)


class PriorityRouter:
    """Routes notifications to separate queues by priority.
    Simulates Kafka topics: notifications-high, notifications-normal, notifications-marketing.
    """

    PRIORITY_RANK = {
        Priority.CRITICAL: 0,       # processed first
        Priority.TRANSACTIONAL: 1,
        Priority.MARKETING: 2,      # processed last
    }

    def __init__(self):
        self.queues: dict[Priority, list[QueuedJob]] = {
            Priority.CRITICAL: [],
            Priority.TRANSACTIONAL: [],
            Priority.MARKETING: [],
        }
        self._lock = threading.Lock()
        self.stats = {p: 0 for p in Priority}

    def enqueue(self, notification: Notification, user_id: str) -> None:
        """Route to correct priority queue."""
        job = QueuedJob(
            priority_rank=self.PRIORITY_RANK[notification.priority],
            arrival_time=time.time(),
            notification=notification,
            user_id=user_id,
        )
        with self._lock:
            heapq.heappush(self.queues[notification.priority], job)
            self.stats[notification.priority] += 1

    def dequeue(self, priority: Priority) -> Optional[QueuedJob]:
        """Pop next job from a specific priority queue."""
        with self._lock:
            q = self.queues[priority]
            if q:
                return heapq.heappop(q)
            return None

    def dequeue_next(self) -> Optional[QueuedJob]:
        """Pop highest priority job across all queues.
        CRITICAL first, then TRANSACTIONAL, then MARKETING.
        """
        with self._lock:
            for p in [Priority.CRITICAL, Priority.TRANSACTIONAL, Priority.MARKETING]:
                if self.queues[p]:
                    return heapq.heappop(self.queues[p])
            return None

    def queue_sizes(self) -> dict[str, int]:
        with self._lock:
            return {p.value: len(q) for p, q in self.queues.items()}


# -- Quiet Hours Scheduler (simulates Redis ZSET) --------------------

@dataclass
class DeferredNotification:
    deliver_at: float  # unix timestamp when to deliver
    notification: Notification
    user_id: str

    def __lt__(self, other):
        return self.deliver_at < other.deliver_at


class QuietHoursScheduler:
    """Defers non-critical notifications during quiet hours.
    Uses a sorted heap (simulates Redis ZSET with score = deliver_at).
    """

    def __init__(self):
        self._heap: list[DeferredNotification] = []
        self._lock = threading.Lock()

    def defer(self, notification: Notification, user_id: str,
              deliver_at: float) -> None:
        """Schedule notification for later delivery."""
        item = DeferredNotification(deliver_at, notification, user_id)
        with self._lock:
            heapq.heappush(self._heap, item)

    def get_due(self, now: Optional[float] = None) -> list[DeferredNotification]:
        """Get all notifications due for delivery.
        Equivalent to: ZRANGEBYSCORE deferred 0 <now>
        """
        if now is None:
            now = time.time()

        due = []
        with self._lock:
            while self._heap and self._heap[0].deliver_at <= now:
                due.append(heapq.heappop(self._heap))
        return due

    def pending_count(self) -> int:
        with self._lock:
            return len(self._heap)


# -- Preference Service -----------------------------------------------

class PreferenceService:
    """User preference lookups with fail-open/fail-closed policy.

    fail-open:   if preference lookup fails, allow (used for critical)
    fail-closed: if preference lookup fails, block (used for marketing)
    """

    def __init__(self):
        self._cache: dict[str, UserPreferences] = {}  # simulates Redis cache
        self._db: dict[str, UserPreferences] = {}     # simulates Postgres
        self.cache_hits = 0
        self.cache_misses = 0

    def store(self, user_id: str, prefs: UserPreferences) -> None:
        """Save preferences (writes to both DB and cache)."""
        self._db[user_id] = prefs
        self._cache[user_id] = prefs

    def get(self, user_id: str, priority: Priority = Priority.TRANSACTIONAL,
            simulate_failure: bool = False) -> Optional[UserPreferences]:
        """Lookup preferences. Cache first, then DB.

        Failure policy:
          CRITICAL:    fail-open  (return defaults, allow delivery)
          MARKETING:   fail-closed (return None, block delivery)
          TRANSACTION: fail-open  (return defaults)
        """
        # Try cache first
        if not simulate_failure and user_id in self._cache:
            self.cache_hits += 1
            return self._cache[user_id]

        self.cache_misses += 1

        # Try DB
        if not simulate_failure and user_id in self._db:
            # Populate cache for next time
            self._cache[user_id] = self._db[user_id]
            return self._db[user_id]

        # Lookup failed — apply policy
        if priority == Priority.MARKETING:
            # Fail-closed: don't send marketing to unknown preferences
            return None
        else:
            # Fail-open: use defaults for critical/transactional
            return UserPreferences()  # defaults: EMAIL > PUSH > SMS


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 5: Priority Isolation + Quiet Hours ===\n")

    # ============================================================
    # Test 1: Priority routing
    # ============================================================
    print("=" * 55)
    print("TEST 1: Priority Queue Routing")
    print("=" * 55)
    print()

    router = PriorityRouter()

    # Simulate mixed traffic
    notifications = [
        ("u1", Notification.create("promo", {"discount": "20%"}, Priority.MARKETING, "marketing")),
        ("u2", Notification.create("promo", {"discount": "30%"}, Priority.MARKETING, "marketing")),
        ("u3", Notification.create("order_confirm", {"id": "101"}, Priority.TRANSACTIONAL, "orders")),
        ("u4", Notification.create("2fa", {"code": "111"}, Priority.CRITICAL, "auth")),
        ("u5", Notification.create("promo", {"discount": "50%"}, Priority.MARKETING, "marketing")),
        ("u6", Notification.create("2fa", {"code": "222"}, Priority.CRITICAL, "auth")),
        ("u7", Notification.create("shipping", {"id": "102"}, Priority.TRANSACTIONAL, "orders")),
    ]

    print("  Enqueueing 7 notifications (mixed priorities):")
    for user_id, notif in notifications:
        router.enqueue(notif, user_id)
        print(f"    {notif.priority.value:>15}: {notif.template_id} -> {user_id}")

    print(f"\n  Queue sizes: {router.queue_sizes()}")

    print(f"\n  Processing order (highest priority first):")
    order = []
    while True:
        job = router.dequeue_next()
        if not job:
            break
        order.append(f"{job.notification.priority.value}: {job.notification.template_id}")
        print(f"    {job.notification.priority.value:>15}: "
              f"{job.notification.template_id} for {job.user_id}")

    print(f"\n  2FA codes processed FIRST regardless of arrival order")

    # ============================================================
    # Test 2: Head-of-line blocking demo
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 2: Head-of-Line Blocking")
    print("=" * 55)
    print()

    # Single queue approach
    print("  Single queue (all priorities mixed):")
    single_queue = []
    # 100 marketing messages, then 1 critical
    for i in range(100):
        single_queue.append(("MARKETING", f"promo_{i}"))
    single_queue.append(("CRITICAL", "2fa_code"))

    position = next(i for i, (p, _) in enumerate(single_queue) if p == "CRITICAL")
    print(f"    100 marketing + 1 critical")
    print(f"    2FA code position in queue: #{position + 1}")
    print(f"    At 100 msg/sec processing: 2FA waits {position / 100:.1f}s")

    # Separate queues approach
    print(f"\n  Separate queues:")
    print(f"    HIGH queue:      [2fa_code]  -> processed in <0.01s")
    print(f"    MARKETING queue: [100 promos] -> processed at own pace")
    print(f"    2FA wait time:   ~0s (own queue, own workers)")

    # ============================================================
    # Test 3: Quiet hours deferral
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 3: Quiet Hours Deferral")
    print("=" * 55)
    print()

    scheduler = QuietHoursScheduler()
    now = time.time()

    # User's quiet hours: 10pm-8am. It's 11pm.
    print("  Current time: 11pm (quiet hours: 10pm-8am)")
    print()

    # Defer transactional to 8am (9 hours from now)
    eight_am = now + 2  # 2 seconds for demo (would be 9hrs in production)

    order_notif = Notification.create("order_confirm", {"id": "101"},
                                      Priority.TRANSACTIONAL, "orders")
    marketing_notif = Notification.create("promo", {"discount": "50%"},
                                          Priority.MARKETING, "marketing")
    critical_notif = Notification.create("2fa", {"code": "999"},
                                         Priority.CRITICAL, "auth")

    # Transactional -> defer
    print(f"  Order confirmation (TRANSACTIONAL):")
    print(f"    -> DEFERRED to 8am")
    scheduler.defer(order_notif, "u1", eight_am)

    # Marketing -> defer
    print(f"  Promo (MARKETING):")
    print(f"    -> DEFERRED to 8am")
    scheduler.defer(marketing_notif, "u2", eight_am)

    # Critical -> send immediately
    print(f"  2FA code (CRITICAL):")
    print(f"    -> SEND NOW (critical bypasses quiet hours)")

    print(f"\n  Deferred count: {scheduler.pending_count()}")

    # Wait for "8am"
    print(f"  Waiting for 8am (2s in demo)...")
    time.sleep(2.5)

    due = scheduler.get_due()
    print(f"  Due notifications at 8am: {len(due)}")
    for item in due:
        print(f"    {item.notification.priority.value}: "
              f"{item.notification.template_id} for {item.user_id}")

    # ============================================================
    # Test 4: Preference service fail-open/fail-closed
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 4: Preference Service (fail-open vs fail-closed)")
    print("=" * 55)
    print()

    pref_svc = PreferenceService()

    # Store preferences for known user
    pref_svc.store("u42", UserPreferences(
        preferred_channels=[ChannelType.PUSH, ChannelType.EMAIL],
        opt_outs={ChannelType.SMS},
    ))

    # Known user -- cache hit
    prefs = pref_svc.get("u42")
    print(f"  Known user (u42):")
    print(f"    Channels: {[c.value for c in prefs.get_active_channels()]}")
    print(f"    Cache hit: yes")

    # Unknown user -- critical (fail-open)
    print(f"\n  Unknown user (u99), CRITICAL notification:")
    prefs = pref_svc.get("u99", Priority.CRITICAL, simulate_failure=True)
    print(f"    Lookup failed -> fail-OPEN -> use defaults")
    print(f"    Channels: {[c.value for c in prefs.get_active_channels()]}")
    print(f"    (2FA code WILL be delivered using default channels)")

    # Unknown user -- marketing (fail-closed)
    print(f"\n  Unknown user (u99), MARKETING notification:")
    prefs = pref_svc.get("u99", Priority.MARKETING, simulate_failure=True)
    print(f"    Lookup failed -> fail-CLOSED -> return None")
    print(f"    Prefs: {prefs}")
    print(f"    (Marketing email will NOT be sent -- safer to skip)")

    print(f"\n  Why different policies?")
    print(f"    CRITICAL fail-open:   better to send 2FA to default channels")
    print(f"                          than fail to deliver login code")
    print(f"    MARKETING fail-closed: better to skip a promo email")
    print(f"                           than spam someone who opted out")


if __name__ == "__main__":
    demo()
