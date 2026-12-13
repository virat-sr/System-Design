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
