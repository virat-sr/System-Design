"""Phase 4: Dedup, rate limiting, template engine."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import re
import time
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Optional
from models import ChannelType, Priority


# -- Dedup (Idempotency Check) ----------------------------------------

class IdempotencyChecker:
    """Simulates Redis SETNX for deduplication.

    Real production: Redis SET key NX EX 86400
    Here: in-memory dict with TTL cleanup.
    """

    def __init__(self, ttl_seconds: float = 86400):
        self.ttl = ttl_seconds
        self._keys: dict[str, float] = {}  # key -> expiry timestamp
        self._lock = threading.Lock()

    def is_duplicate(self, key: str) -> bool:
        """Returns True if key was already seen (duplicate).
        Returns False and marks key if new (not duplicate).

        Equivalent to: SET key NX EX ttl -> returns False if key existed.
        """
        now = time.time()
        with self._lock:
            # Prune expired keys (lazy cleanup)
            expired = [k for k, exp in self._keys.items() if exp <= now]
            for k in expired:
                del self._keys[k]

            if key in self._keys:
                return True  # duplicate

            # Mark as seen
            self._keys[key] = now + self.ttl
            return False  # first time

    def make_key(self, source: str, event_type: str, event_id: str) -> str:
        """Standard dedup key format: source:event_type:event_id"""
        return f"{source}:{event_type}:{event_id}"


# -- Sliding Window Rate Limiter --------------------------------------

class SlidingWindowRateLimiter:
    """Per-user sliding window rate limiter.

    Tracks timestamps of recent notifications per user.
    Thread-safe with per-user locks.
    """

    def __init__(self, max_requests: int = 10, window_seconds: float = 3600):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._windows: dict[str, deque] = {}  # user_id -> deque of timestamps
        self._lock = threading.Lock()

    def allow(self, user_id: str, priority: Priority = Priority.TRANSACTIONAL) -> bool:
        """Check if user can receive a notification.

        Critical notifications ALWAYS pass (never rate limited).
        """
        if priority == Priority.CRITICAL:
            return True  # 2FA codes bypass rate limits

        now = time.time()
        with self._lock:
            if user_id not in self._windows:
                self._windows[user_id] = deque()

            q = self._windows[user_id]

            # Prune expired timestamps (outside sliding window)
            cutoff = now - self.window_seconds
            while q and q[0] < cutoff:
                q.popleft()

            if len(q) >= self.max_requests:
                return False  # rate limited

            q.append(now)
            return True

    def remaining(self, user_id: str) -> int:
        """How many notifications can this user still receive?"""
        now = time.time()
        with self._lock:
            if user_id not in self._windows:
                return self.max_requests
            q = self._windows[user_id]
            cutoff = now - self.window_seconds
            while q and q[0] < cutoff:
                q.popleft()
            return max(0, self.max_requests - len(q))


# -- Template Engine --------------------------------------------------

class TemplateEngine:
    """Single-pass regex template renderer.

    Templates use {{variable}} placeholders.
    Single-pass prevents recursive injection from variable values.
    """

    def __init__(self):
        self._templates: dict[str, str] = {}
        # Matches {{variable_name}}
        self._pattern = re.compile(r"\{\{(\w+)\}\}")

    def register(self, template_id: str, template: str) -> None:
        self._templates[template_id] = template

    def render(self, template_id: str, variables: dict) -> Optional[str]:
        """Render template with variables. Single-pass substitution."""
        template = self._templates.get(template_id)
        if not template:
            return None

        # Single-pass: re.sub calls replacer function ONCE per match
        # Variable values are NOT re-scanned for {{}} patterns
        def replacer(match):
            key = match.group(1)
            return str(variables.get(key, f"{{{{MISSING:{key}}}}}"))

        return self._pattern.sub(replacer, template)
