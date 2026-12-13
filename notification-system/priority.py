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
