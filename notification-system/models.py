"""Phase 1: Core models -- enums, User, Notification, Preferences."""

from enum import Enum
from dataclasses import dataclass, field
from typing import Optional
import time
import uuid


# -- Enums ------------------------------------------------------------

class ChannelType(Enum):
    EMAIL = "EMAIL"
    SMS = "SMS"
    PUSH = "PUSH"
    WHATSAPP = "WHATSAPP"


class DeliveryStatus(Enum):
    QUEUED = "QUEUED"        # sitting in priority queue
    SENT = "SENT"            # provider accepted it
    DELIVERED = "DELIVERED"  # provider confirmed it reached device
    READ = "READ"            # user opened/clicked
    FAILED = "FAILED"        # all retries + fallback exhausted


class DeliveryResult(Enum):
    SUCCESS = "SUCCESS"
    USER_NOT_FOUND = "USER_NOT_FOUND"
    NO_CHANNEL = "NO_CHANNEL"          # user has no active channels
    RATE_LIMITED = "RATE_LIMITED"
    DUPLICATE = "DUPLICATE"            # dedup caught it
    DEFERRED = "DEFERRED"              # quiet hours, will send later
    ALL_FAILED = "ALL_FAILED"          # all channels exhausted


class Priority(Enum):
    CRITICAL = "CRITICAL"           # 2FA, password reset -- skip queue, rate limit
    TRANSACTIONAL = "TRANSACTIONAL" # order confirm, shipping -- normal queue
    MARKETING = "MARKETING"         # promos, newsletters -- bulk queue


# -- User Preferences ------------------------------------------------

@dataclass
class UserPreferences:
    """Per-user channel preferences and opt-outs."""
    # Ordered list: try first channel, then second, etc.
    preferred_channels: list[ChannelType] = field(
        default_factory=lambda: [ChannelType.EMAIL, ChannelType.PUSH, ChannelType.SMS]
    )
    # Channels user has opted out of
    opt_outs: set[ChannelType] = field(default_factory=set)
    # Quiet hours (24hr format). None = no quiet hours.
    quiet_start: Optional[int] = 22  # 10pm
    quiet_end: Optional[int] = 8     # 8am

    def get_active_channels(self) -> list[ChannelType]:
        """Preferred channels minus opt-outs, preserving order."""
        return [ch for ch in self.preferred_channels if ch not in self.opt_outs]

    def is_quiet_hours(self, current_hour: Optional[int] = None) -> bool:
        """Check if current time is in quiet hours."""
        if self.quiet_start is None or self.quiet_end is None:
            return False
        if current_hour is None:
            current_hour = time.localtime().tm_hour
        if self.quiet_start > self.quiet_end:
            # Wraps midnight: e.g., 22-8 means 22,23,0,1,...,7
            return current_hour >= self.quiet_start or current_hour < self.quiet_end
        return self.quiet_start <= current_hour < self.quiet_end


# -- User ------------------------------------------------------------

@dataclass
class User:
    """User with contact endpoints."""
    user_id: str
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    device_token: Optional[str] = None  # for push notifications
    preferences: UserPreferences = field(default_factory=UserPreferences)

    def get_endpoint(self, channel: ChannelType) -> Optional[str]:
        """Return contact endpoint for a channel, or None if missing."""
        return {
            ChannelType.EMAIL: self.email,
            ChannelType.SMS: self.phone,
            ChannelType.PUSH: self.device_token,
            ChannelType.WHATSAPP: self.phone,
        }.get(channel)


# -- Notification ----------------------------------------------------

@dataclass(frozen=True)
class Notification:
    """Immutable notification payload."""
    notification_id: str
    template_id: str
    variables: dict
    priority: Priority = Priority.TRANSACTIONAL
    source: str = "unknown"  # which service sent it (orders, auth, etc.)

    @property
    def is_critical(self) -> bool:
        return self.priority == Priority.CRITICAL

    @staticmethod
    def create(template_id: str, variables: dict,
               priority: Priority = Priority.TRANSACTIONAL,
               source: str = "unknown") -> "Notification":
        """Factory with auto-generated ID."""
        return Notification(
            notification_id=str(uuid.uuid4())[:8],
            template_id=template_id,
            variables=variables,
            priority=priority,
            source=source,
        )


# -- Notification Log ------------------------------------------------

@dataclass
class NotificationLog:
    """Audit trail entry for one delivery attempt."""
    notification_id: str
    user_id: str
    channel: ChannelType
    status: DeliveryStatus
    sent_at: float = field(default_factory=time.time)
    provider_message_id: Optional[str] = None
    error: Optional[str] = None


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 1: Core Models ===\n")

    # Create users with different preferences
    user1 = User(
        user_id="u42",
        name="Alice",
        email="alice@example.com",
        phone="+1234567890",
        device_token="fcm_token_abc",
    )

    user2 = User(
        user_id="u99",
        name="Bob",
        email="bob@example.com",
        phone=None,  # no phone!
        device_token="fcm_token_xyz",
        preferences=UserPreferences(
            preferred_channels=[ChannelType.PUSH, ChannelType.EMAIL],
            opt_outs={ChannelType.SMS},
            quiet_start=23,
            quiet_end=7,
        ),
    )

    print("--- User 1: Alice ---")
    print(f"  Active channels: {[c.value for c in user1.preferences.get_active_channels()]}")
    print(f"  Email endpoint: {user1.get_endpoint(ChannelType.EMAIL)}")
    print(f"  Quiet hours (10pm-8am): {user1.preferences.is_quiet_hours(23)}")
    print(f"  Quiet hours (10pm-8am) at 2pm: {user1.preferences.is_quiet_hours(14)}")

    print("\n--- User 2: Bob (no phone, opted out of SMS) ---")
    print(f"  Active channels: {[c.value for c in user2.preferences.get_active_channels()]}")
    print(f"  SMS endpoint: {user2.get_endpoint(ChannelType.SMS)}")
    print(f"  SMS opted out + no phone = double reason to skip SMS")

    # Create notifications
    print("\n--- Notifications ---")

    n1 = Notification.create(
        template_id="order_confirmed",
        variables={"name": "Alice", "order_id": "123", "total": "$49.99"},
        priority=Priority.TRANSACTIONAL,
        source="orders",
    )
    print(f"\n  Order notification:")
    print(f"    id={n1.notification_id}, template={n1.template_id}")
    print(f"    priority={n1.priority.value}, critical={n1.is_critical}")
    print(f"    variables={n1.variables}")

    n2 = Notification.create(
        template_id="2fa_code",
        variables={"code": "847291"},
        priority=Priority.CRITICAL,
        source="auth",
    )
    print(f"\n  2FA notification:")
    print(f"    id={n2.notification_id}, template={n2.template_id}")
    print(f"    priority={n2.priority.value}, critical={n2.is_critical}")

    n3 = Notification.create(
        template_id="new_product",
        variables={"product": "Nike Air Max", "discount": "20%"},
        priority=Priority.MARKETING,
        source="marketing",
    )
    print(f"\n  Marketing notification:")
    print(f"    id={n3.notification_id}, template={n3.template_id}")
    print(f"    priority={n3.priority.value}, critical={n3.is_critical}")

    # Delivery status lifecycle
    print("\n--- Delivery Status Lifecycle ---")
    print(f"  {' -> '.join(s.value for s in DeliveryStatus)}")
    print(f"  Note: SENT != DELIVERED")
    print(f"    SENT = provider accepted our API call")
    print(f"    DELIVERED = provider confirmed it reached device")

    # What critical skips
    print("\n--- Critical vs Normal Pipeline ---")
    steps = ["Dedup", "Rate Limit", "Preferences", "Quiet Hours", "Queue", "Worker", "Provider"]
    critical_skip = {"Rate Limit", "Preferences", "Quiet Hours", "Queue"}
    print(f"  {'Step':<15} {'Normal':<10} {'Critical'}")
    for step in steps:
        normal = "yes"
        critical = "SKIP" if step in critical_skip else "yes"
        print(f"  {step:<15} {normal:<10} {critical}")


if __name__ == "__main__":
    demo()
