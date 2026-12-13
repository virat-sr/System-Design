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


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 4: Dedup, Rate Limiting, Templates ===\n")

    # ============================================================
    # Test 1: Dedup
    # ============================================================
    print("=" * 55)
    print("TEST 1: Deduplication (idempotency)")
    print("=" * 55)
    print()

    dedup = IdempotencyChecker(ttl_seconds=5)  # short TTL for demo

    key1 = dedup.make_key("orders", "confirmed", "123")
    key2 = dedup.make_key("orders", "confirmed", "456")
    key3 = dedup.make_key("auth", "2fa", "789")

    print(f"  Key format: source:event_type:event_id")
    print(f"  Key 1: {key1}")
    print()

    # First send
    print(f"  Send order:confirmed:123 (first time):")
    dup = dedup.is_duplicate(key1)
    print(f"    is_duplicate = {dup}  -> SEND")

    # Retry (crash recovery) -- same notification
    print(f"  Send order:confirmed:123 (retry after crash):")
    dup = dedup.is_duplicate(key1)
    print(f"    is_duplicate = {dup} -> SKIP (already sent)")

    # Different notification -- OK
    print(f"  Send order:confirmed:456 (different order):")
    dup = dedup.is_duplicate(key2)
    print(f"    is_duplicate = {dup}  -> SEND")

    # TTL expiry
    print(f"\n  Waiting 5.5s for TTL expiry...")
    time.sleep(5.5)
    print(f"  Send order:confirmed:123 again (after TTL):")
    dup = dedup.is_duplicate(key1)
    print(f"    is_duplicate = {dup}  -> SEND (TTL expired, key cleaned up)")

    # ============================================================
    # Test 2: Sliding Window Rate Limiter
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 2: Sliding Window Rate Limiter")
    print("=" * 55)
    print()

    limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=2)

    print(f"  Config: max 5 notifications per 2-second window\n")

    # Send 7 notifications rapidly
    print(f"  Sending 7 notifications to user_42:")
    for i in range(7):
        allowed = limiter.allow("user_42")
        remaining = limiter.remaining("user_42")
        status = "ALLOWED" if allowed else "RATE LIMITED"
        print(f"    #{i+1}: {status} (remaining: {remaining})")

    # Critical bypasses
    print(f"\n  Sending CRITICAL notification to user_42 (rate limited):")
    allowed = limiter.allow("user_42", Priority.CRITICAL)
    print(f"    CRITICAL: {'ALLOWED' if allowed else 'BLOCKED'} "
          f"(critical ALWAYS passes)")

    # Different user -- separate window
    print(f"\n  Sending to user_99 (different user, fresh window):")
    allowed = limiter.allow("user_99")
    remaining = limiter.remaining("user_99")
    print(f"    {'ALLOWED' if allowed else 'BLOCKED'} (remaining: {remaining})")

    # Wait for window to slide
    print(f"\n  Waiting 2.5s for window to slide...")
    time.sleep(2.5)
    remaining = limiter.remaining("user_42")
    print(f"  user_42 remaining after window slide: {remaining}")
    allowed = limiter.allow("user_42")
    print(f"  Send to user_42: {'ALLOWED' if allowed else 'BLOCKED'}")

    # ============================================================
    # Test 3: Fixed Window Boundary Attack
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 3: Fixed Window vs Sliding Window (boundary attack)")
    print("=" * 55)
    print()

    # Simulate the boundary problem
    sliding = SlidingWindowRateLimiter(max_requests=5, window_seconds=1)

    print("  Sliding window (5 per 1 second):")
    print("  Burst 5 at end of window:")
    for i in range(5):
        sliding.allow("attacker")
    print(f"    Sent 5. Remaining: {sliding.remaining('attacker')}")

    print("  Try 5 more immediately (0.1s later):")
    time.sleep(0.1)
    blocked = 0
    for i in range(5):
        if not sliding.allow("attacker"):
            blocked += 1
    print(f"    Blocked: {blocked}/5 -- sliding window caught the burst")

    # ============================================================
    # Test 4: Template Engine
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 4: Template Engine (single-pass regex)")
    print("=" * 55)
    print()

    engine = TemplateEngine()

    # Register templates
    engine.register("order_confirmed",
                    "Hi {{name}}, your order #{{order_id}} for {{total}} is confirmed!")
    engine.register("2fa_code",
                    "Your verification code is {{code}}. Expires in 5 minutes.")
    engine.register("shipping_update",
                    "{{name}}, your order #{{order_id}} shipped via {{carrier}}. "
                    "Track: {{tracking_url}}")

    # Normal rendering
    print("  Template: order_confirmed")
    result = engine.render("order_confirmed", {
        "name": "Alice",
        "order_id": "123",
        "total": "$49.99",
    })
    print(f"  Rendered: {result}")

    print(f"\n  Template: 2fa_code")
    result = engine.render("2fa_code", {"code": "847291"})
    print(f"  Rendered: {result}")

    # Missing variable
    print(f"\n  Template: shipping_update (missing carrier)")
    result = engine.render("shipping_update", {
        "name": "Bob",
        "order_id": "456",
        "tracking_url": "https://track.example.com/abc",
    })
    print(f"  Rendered: {result}")
    print(f"  (missing variables show {{{{MISSING:carrier}}}})")

    # ============================================================
    # Test 5: Template Injection Attack
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 5: Template injection prevention")
    print("=" * 55)
    print()

    engine.register("welcome", "Welcome {{name}}! Your role is {{role}}.")

    # Malicious variable value contains {{}} pattern
    print("  Attack: variable value contains template syntax")
    print("  name = '{{role}}' (trying to leak role variable)")
    result = engine.render("welcome", {
        "name": "{{role}}",  # malicious input
        "role": "admin",
    })
    print(f"  Rendered: {result}")
    print(f"  Single-pass: '{{{{role}}}}' in name is NOT re-expanded")
    print(f"  Multi-pass would render: 'Welcome admin! Your role is admin.'")
    print(f"  -> leaked the role variable through the name field")


if __name__ == "__main__":
    demo()
