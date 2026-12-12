"""Phase 2: Channel delivery -- Strategy pattern for Email, SMS, Push."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
from models import ChannelType


# -- Send Result ------------------------------------------------------

@dataclass
class SendResult:
    """Result of a channel send attempt."""
    success: bool
    retryable: bool = False      # should caller retry?
    error: Optional[str] = None  # internal log, never shown to user
    provider_message_id: Optional[str] = None  # for delivery tracking


# -- Channel Interface (Strategy Pattern) -----------------------------

class NotificationChannel(ABC):
    """Interface all channels implement. Strategy pattern."""

    @abstractmethod
    def channel_type(self) -> ChannelType:
        ...

    @abstractmethod
    def send(self, recipient: str, content: str) -> SendResult:
        """Send notification. Returns result with retry/fatal distinction."""
        ...


# -- Email Channel (SES) ---------------------------------------------

class EmailChannel(NotificationChannel):
    """Sends via Amazon SES (mocked)."""

    def __init__(self, failure_rate: float = 0.0, mode: str = "normal"):
        self.failure_rate = failure_rate
        self.mode = mode  # "normal", "throttled", "down"

    def channel_type(self) -> ChannelType:
        return ChannelType.EMAIL

    def send(self, recipient: str, content: str) -> SendResult:
        # Validate endpoint
        if not recipient or "@" not in recipient:
            return SendResult(
                success=False, retryable=False,
                error=f"Invalid email: {recipient}"
            )

        # Simulate provider states
        if self.mode == "down":
            return SendResult(
                success=False, retryable=True,
                error="SES 503 Service Unavailable"
            )

        if self.mode == "throttled":
            return SendResult(
                success=False, retryable=True,
                error="SES Throttling: Maximum sending rate exceeded"
            )

        # Random failures for testing
        if random.random() < self.failure_rate:
            return SendResult(
                success=False, retryable=True,
                error="SES temporary failure"
            )

        # Success
        msg_id = f"ses_{random.randint(1000, 9999)}"
        return SendResult(
            success=True, provider_message_id=msg_id
        )


# -- SMS Channel (Twilio) --------------------------------------------

class SMSChannel(NotificationChannel):
    """Sends via Twilio (mocked)."""

    def __init__(self, failure_rate: float = 0.0, mode: str = "normal"):
        self.failure_rate = failure_rate
        self.mode = mode

    def channel_type(self) -> ChannelType:
        return ChannelType.SMS

    def send(self, recipient: str, content: str) -> SendResult:
        if not recipient or not recipient.startswith("+"):
            return SendResult(
                success=False, retryable=False,
                error=f"Twilio 21211: Invalid phone number: {recipient}"
            )

        if self.mode == "down":
            return SendResult(
                success=False, retryable=True,
                error="Twilio 503 Service Unavailable"
            )

        if random.random() < self.failure_rate:
            return SendResult(
                success=False, retryable=True,
                error="Twilio 20429: Too many requests"
            )

        msg_id = f"twilio_{random.randint(1000, 9999)}"
        return SendResult(success=True, provider_message_id=msg_id)


# -- Push Channel (FCM) ----------------------------------------------

class PushChannel(NotificationChannel):
    """Sends via Firebase Cloud Messaging (mocked)."""

    # Tokens that simulate stale/expired devices
    STALE_TOKENS = {"expired_token", "old_device", "uninstalled"}

    def __init__(self, failure_rate: float = 0.0, mode: str = "normal"):
        self.failure_rate = failure_rate
        self.mode = mode

    def channel_type(self) -> ChannelType:
        return ChannelType.PUSH

    def send(self, recipient: str, content: str) -> SendResult:
        if not recipient:
            return SendResult(
                success=False, retryable=False,
                error="No device token"
            )

        # Stale token -- fatal + needs cleanup
        if recipient in self.STALE_TOKENS:
            return SendResult(
                success=False, retryable=False,
                error=f"FCM NOT_REGISTERED: token '{recipient}' is stale"
            )

        if self.mode == "down":
            return SendResult(
                success=False, retryable=True,
                error="FCM 503 Service Unavailable"
            )

        if random.random() < self.failure_rate:
            return SendResult(
                success=False, retryable=True,
                error="FCM temporary failure"
            )

        msg_id = f"fcm_{random.randint(1000, 9999)}"
        return SendResult(success=True, provider_message_id=msg_id)


# -- Channel Registry (Factory) --------------------------------------

class ChannelRegistry:
    """O(1) lookup of channel by type. Factory pattern."""

    def __init__(self):
        self._channels: dict[ChannelType, NotificationChannel] = {}

    def register(self, channel: NotificationChannel) -> None:
        self._channels[channel.channel_type()] = channel

    def get(self, channel_type: ChannelType) -> Optional[NotificationChannel]:
        return self._channels.get(channel_type)

    def list_channels(self) -> list[ChannelType]:
        return list(self._channels.keys())


# -- Demo -------------------------------------------------------------

def demo():
    print("=== Phase 2: Channel Delivery (Strategy Pattern) ===\n")

    # Register channels
    registry = ChannelRegistry()
    registry.register(EmailChannel())
    registry.register(SMSChannel())
    registry.register(PushChannel())

    print(f"Registered channels: {[c.value for c in registry.list_channels()]}\n")

    # --- Test 1: Successful sends ---
    print("--- Test 1: Successful sends ---\n")

    tests = [
        (ChannelType.EMAIL, "alice@example.com", "Your order is confirmed"),
        (ChannelType.SMS, "+1234567890", "Code: 847291"),
        (ChannelType.PUSH, "fcm_token_abc", "New message from Bob"),
    ]

    for ch_type, recipient, content in tests:
        channel = registry.get(ch_type)
        result = channel.send(recipient, content)
        print(f"  {ch_type.value:>5}: success={result.success}, "
              f"msg_id={result.provider_message_id}")

    # --- Test 2: Fatal errors (don't retry) ---
    print("\n--- Test 2: Fatal errors (retryable=False) ---\n")

    fatal_tests = [
        (ChannelType.EMAIL, "not-an-email", "test"),
        (ChannelType.SMS, "1234567890", "test"),      # missing +
        (ChannelType.PUSH, "expired_token", "test"),   # stale token
        (ChannelType.PUSH, "", "test"),                 # no token
    ]

    for ch_type, recipient, content in fatal_tests:
        channel = registry.get(ch_type)
        result = channel.send(recipient, content)
        print(f"  {ch_type.value:>5}: success={result.success}, "
              f"retryable={result.retryable}, error='{result.error}'")

    # --- Test 3: Retryable errors (provider down) ---
    print("\n--- Test 3: Retryable errors (provider down) ---\n")

    down_registry = ChannelRegistry()
    down_registry.register(EmailChannel(mode="down"))
    down_registry.register(SMSChannel(mode="down"))
    down_registry.register(PushChannel(mode="down"))

    for ch_type in [ChannelType.EMAIL, ChannelType.SMS, ChannelType.PUSH]:
        channel = down_registry.get(ch_type)
        result = channel.send("test@example.com", "test")
        print(f"  {ch_type.value:>5}: success={result.success}, "
              f"retryable={result.retryable}, error='{result.error}'")

    # --- Test 4: Strategy pattern in action ---
    print("\n--- Test 4: Strategy pattern -- same interface, different providers ---\n")

    print("  NotificationService calls channel.send(recipient, content)")
    print("  It doesn't know if it's SES, Twilio, or FCM behind the interface.")
    print("  Adding WhatsApp = new class, zero changes to NotificationService.")
    print()

    # Demonstrate: loop through channels with same code
    user_channels = [ChannelType.EMAIL, ChannelType.PUSH, ChannelType.SMS]
    recipient_map = {
        ChannelType.EMAIL: "alice@example.com",
        ChannelType.PUSH: "fcm_token_abc",
        ChannelType.SMS: "+1234567890",
    }

    print("  Fallback chain simulation (no retry logic yet):")
    for ch_type in user_channels:
        channel = registry.get(ch_type)
        recipient = recipient_map[ch_type]
        result = channel.send(recipient, "Your order #123 is confirmed")
        status = "DELIVERED" if result.success else "FAILED"
        print(f"    Try {ch_type.value}: {status}")
        if result.success:
            print(f"    -> Sent via {ch_type.value}, msg_id={result.provider_message_id}")
            break


if __name__ == "__main__":
    demo()
