"""Production simulation: Real Kafka + Real Redis.

Prerequisites:
  docker compose up -d   (starts Kafka + Redis)
  uv sync                (installs redis + confluent-kafka)

Run:
  uv run python production.py          -- full demo (producer + consumers)
  uv run python production.py producer -- just produce notifications
  uv run python production.py consumer -- just consume and deliver

What you'll see:
  1. Redis SETNX dedup in action (duplicate rejected atomically)
  2. Redis sliding window rate limit (real ZSET operations)
  3. Redis ZSET quiet hours deferral (sorted set with score = timestamp)
  4. Kafka priority topics (3 separate topics, independent consumers)
  5. Kafka consumer groups (offset management, at-least-once delivery)
  6. Full pipeline: produce -> dedup -> rate limit -> Kafka -> consume -> deliver
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import json
import time
import threading
import uuid
from typing import Optional

import redis
from confluent_kafka import Producer, Consumer, KafkaError
from confluent_kafka.admin import AdminClient, NewTopic

from models import Priority, ChannelType

# -- Config -----------------------------------------------------------

KAFKA_BROKER = "localhost:9092"
REDIS_URL = "redis://localhost:6379/0"

TOPIC_HIGH = "notifications-high"
TOPIC_NORMAL = "notifications-normal"
TOPIC_MARKETING = "notifications-marketing"

PRIORITY_TOPIC = {
    Priority.CRITICAL: TOPIC_HIGH,
    Priority.TRANSACTIONAL: TOPIC_NORMAL,
    Priority.MARKETING: TOPIC_MARKETING,
}


# -- Redis Services ---------------------------------------------------

class RedisDedup:
    """Real Redis SETNX deduplication."""

    def __init__(self, r: redis.Redis, ttl: int = 86400):
        self.r = r
        self.ttl = ttl

    def is_duplicate(self, key: str) -> bool:
        """SET key NX EX ttl. Returns True if duplicate (key existed)."""
        # SET NX returns True if key was SET (new), False if existed
        was_set = self.r.set(key, "1", nx=True, ex=self.ttl)
        return not was_set  # True = duplicate (key already existed)


class RedisSlidingWindowRateLimiter:
    """Real Redis sliding window using ZSET.

    Each notification is a member with score = timestamp.
    Count = ZCARD after pruning old entries.
    """

    def __init__(self, r: redis.Redis, max_requests: int = 10,
                 window_seconds: int = 3600):
        self.r = r
        self.max_requests = max_requests
        self.window = window_seconds

    def allow(self, user_id: str, priority: str = "TRANSACTIONAL") -> bool:
        if priority == "CRITICAL":
            return True  # critical bypasses

        key = f"ratelimit:{user_id}"
        now = time.time()
        pipe = self.r.pipeline()

        # Prune entries outside window
        pipe.zremrangebyscore(key, 0, now - self.window)
        # Count remaining
        pipe.zcard(key)
        # Add current request (member = unique ID, score = timestamp)
        member = f"{now}:{uuid.uuid4().hex[:8]}"
        pipe.zadd(key, {member: now})
        # Set TTL on the key itself
        pipe.expire(key, self.window + 60)

        results = pipe.execute()
        count = results[1]  # ZCARD result

        if count >= self.max_requests:
            # Remove the entry we just added (over limit)
            self.r.zrem(key, member)
            return False
        return True


class RedisQuietHoursScheduler:
    """Real Redis ZSET for deferred notifications.

    ZADD with score = delivery_timestamp.
    ZRANGEBYSCORE 0 <now> to get due items.
    """

    ZSET_KEY = "deferred_notifications"

    def __init__(self, r: redis.Redis):
        self.r = r

    def defer(self, notification_json: str, deliver_at: float) -> None:
        """Add notification to deferred set with delivery timestamp as score."""
        self.r.zadd(self.ZSET_KEY, {notification_json: deliver_at})

    def get_due(self) -> list[str]:
        """Get all notifications due for delivery (score <= now)."""
        now = time.time()
        # ZRANGEBYSCORE returns members with score between min and max
        due = self.r.zrangebyscore(self.ZSET_KEY, 0, now)
        if due:
            # Remove delivered items
            self.r.zremrangebyscore(self.ZSET_KEY, 0, now)
        return [item.decode() if isinstance(item, bytes) else item for item in due]

    def pending_count(self) -> int:
        return self.r.zcard(self.ZSET_KEY)


# -- Kafka Producer ---------------------------------------------------

class NotificationProducer:
    """Publishes notifications to priority-based Kafka topics."""

    def __init__(self, broker: str = KAFKA_BROKER):
        self.producer = Producer({"bootstrap.servers": broker})

    def send(self, notification: dict) -> bool:
        """Publish notification to correct priority topic."""
        priority = notification.get("priority", "TRANSACTIONAL")
        topic = PRIORITY_TOPIC.get(Priority(priority), TOPIC_NORMAL)

        try:
            self.producer.produce(
                topic=topic,
                key=notification.get("notification_id", "").encode(),
                value=json.dumps(notification).encode(),
                callback=self._delivery_callback,
            )
            self.producer.flush(timeout=5)
            return True
        except Exception as e:
            print(f"    [KAFKA] Produce failed: {e}")
            return False

    def _delivery_callback(self, err, msg):
        if err:
            print(f"    [KAFKA] Delivery failed: {err}")
        else:
            print(f"    [KAFKA] Delivered to {msg.topic()} "
                  f"[partition {msg.partition()}] @ offset {msg.offset()}")


# -- Kafka Consumer ---------------------------------------------------

class NotificationConsumer:
    """Consumes from a Kafka topic and processes notifications."""

    def __init__(self, topic: str, group_id: str, broker: str = KAFKA_BROKER):
        self.topic = topic
        self.consumer = Consumer({
            "bootstrap.servers": broker,
            "group.id": group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,  # manual commit after processing
        })
        self.consumer.subscribe([topic])
        self._running = False

    def consume_one(self, timeout: float = 5.0) -> Optional[dict]:
        """Poll for one message. Returns parsed notification or None."""
        msg = self.consumer.poll(timeout)
        if msg is None:
            return None
        if msg.error():
            if msg.error().code() == KafkaError._PARTITION_EOF:
                return None
            print(f"    [KAFKA] Consumer error: {msg.error()}")
            return None

        notification = json.loads(msg.value().decode())

        # Simulate delivery (mock provider call)
        print(f"    [WORKER] Processing: {notification.get('template_id')} "
              f"for {notification.get('user_id')} "
              f"via {notification.get('channel', 'EMAIL')}")
        time.sleep(0.05)  # simulate provider latency

        # Commit AFTER processing (at-least-once delivery)
        self.consumer.commit(msg)
        print(f"    [KAFKA] Offset committed (at-least-once guarantee)")

        return notification

    def close(self):
        self.consumer.close()


# -- Topic Setup ------------------------------------------------------

def create_topics(broker: str = KAFKA_BROKER):
    """Create the three priority topics if they don't exist."""
    admin = AdminClient({"bootstrap.servers": broker})

    topics = [
        NewTopic(TOPIC_HIGH, num_partitions=3, replication_factor=1),
        NewTopic(TOPIC_NORMAL, num_partitions=3, replication_factor=1),
        NewTopic(TOPIC_MARKETING, num_partitions=3, replication_factor=1),
    ]

    futures = admin.create_topics(topics)
    for topic, future in futures.items():
        try:
            future.result()
            print(f"  [KAFKA] Created topic: {topic}")
        except Exception as e:
            if "already exists" in str(e).lower() or "TopicAlreadyExistsError" in str(type(e).__name__):
                print(f"  [KAFKA] Topic exists: {topic}")
            else:
                print(f"  [KAFKA] Topic {topic}: {e}")


# -- Full Demo --------------------------------------------------------

def run_full_demo():
    print("=== Production Simulation: Real Kafka + Real Redis ===\n")

    # Connect
    print("--- Connecting ---\n")
    r = redis.from_url(REDIS_URL, decode_responses=True)
    r.ping()
    print("  [REDIS] Connected")

    create_topics()
    producer = NotificationProducer()
    print("  [KAFKA] Producer ready")
    print()

    # Clean slate
    r.flushdb()
    print("  [REDIS] Flushed test database\n")

    # Setup services
    dedup = RedisDedup(r, ttl=60)
    rate_limiter = RedisSlidingWindowRateLimiter(r, max_requests=5, window_seconds=10)
    scheduler = RedisQuietHoursScheduler(r)

    # ============================================================
    # Test 1: Redis SETNX Dedup
    # ============================================================
    print("=" * 55)
    print("TEST 1: Redis SETNX Deduplication")
    print("=" * 55)
    print()

    key = "orders:confirmed:ORD-101"
    dup1 = dedup.is_duplicate(key)
    print(f"  First send  '{key}': duplicate={dup1}")

    dup2 = dedup.is_duplicate(key)
    print(f"  Retry send  '{key}': duplicate={dup2}")

    dup3 = dedup.is_duplicate("orders:confirmed:ORD-102")
    print(f"  New order   'ORD-102':          duplicate={dup3}")

    # Verify in Redis
    ttl = r.ttl(key)
    print(f"\n  Redis TTL on key: {ttl}s (auto-expires, no cleanup needed)")

    # ============================================================
    # Test 2: Redis Sliding Window Rate Limit
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 2: Redis ZSET Sliding Window Rate Limit")
    print("=" * 55)
    print()

    print("  Config: max 5 per 10-second window\n")
    for i in range(7):
        allowed = rate_limiter.allow("user_42")
        zset_size = r.zcard("ratelimit:user_42")
        print(f"  #{i+1}: {'ALLOWED' if allowed else 'BLOCKED'} "
              f"(ZSET size: {zset_size})")

    # Critical bypasses
    allowed = rate_limiter.allow("user_42", "CRITICAL")
    print(f"  CRITICAL: {'ALLOWED' if allowed else 'BLOCKED'} (always passes)")

    # ============================================================
    # Test 3: Redis ZSET Quiet Hours Scheduler
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 3: Redis ZSET Quiet Hours Deferral")
    print("=" * 55)
    print()

    now = time.time()

    # Defer 2 notifications: one due in 2s, one due in 5s
    notif1 = json.dumps({"template": "order_confirm", "user": "u42"})
    notif2 = json.dumps({"template": "promo", "user": "u99"})

    scheduler.defer(notif1, now + 2)   # due in 2 seconds
    scheduler.defer(notif2, now + 5)   # due in 5 seconds

    print(f"  Deferred 2 notifications:")
    print(f"    order_confirm: due in 2s")
    print(f"    promo: due in 5s")
    print(f"  Pending: {scheduler.pending_count()}")

    # Check now -- nothing due yet
    due = scheduler.get_due()
    print(f"\n  Check now: {len(due)} due")

    # Wait 2.5s -- first should be due
    print(f"  Waiting 2.5s...")
    time.sleep(2.5)
    due = scheduler.get_due()
    print(f"  Check after 2.5s: {len(due)} due")
    for item in due:
        print(f"    -> {item}")

    # Wait 3 more seconds -- second should be due
    print(f"  Waiting 3s more...")
    time.sleep(3)
    due = scheduler.get_due()
    print(f"  Check after 5.5s: {len(due)} due")
    for item in due:
        print(f"    -> {item}")

    print(f"  Pending after all delivered: {scheduler.pending_count()}")

    # ============================================================
    # Test 4: Kafka Priority Topics
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 4: Kafka Priority Topics + Consumer")
    print("=" * 55)
    print()

    # Produce notifications to different topics
    notifications = [
        {"notification_id": "n1", "template_id": "promo", "user_id": "u1",
         "priority": "MARKETING", "channel": "EMAIL"},
        {"notification_id": "n2", "template_id": "order_confirm", "user_id": "u2",
         "priority": "TRANSACTIONAL", "channel": "EMAIL"},
        {"notification_id": "n3", "template_id": "2fa_code", "user_id": "u3",
         "priority": "CRITICAL", "channel": "SMS"},
        {"notification_id": "n4", "template_id": "promo2", "user_id": "u4",
         "priority": "MARKETING", "channel": "PUSH"},
        {"notification_id": "n5", "template_id": "password_reset", "user_id": "u5",
         "priority": "CRITICAL", "channel": "EMAIL"},
    ]

    print("  Producing 5 notifications to Kafka:\n")
    for notif in notifications:
        print(f"  -> {notif['priority']:>15}: {notif['template_id']}")
        producer.send(notif)
    print()

    # Consume from HIGH topic first (critical)
    print("  Consuming from HIGH topic (critical first):\n")
    consumer_high = NotificationConsumer(TOPIC_HIGH, "worker-high")
    for _ in range(3):
        msg = consumer_high.consume_one(timeout=3)
        if not msg:
            break
    consumer_high.close()

    # Then consume from NORMAL
    print("\n  Consuming from NORMAL topic:\n")
    consumer_normal = NotificationConsumer(TOPIC_NORMAL, "worker-normal")
    for _ in range(3):
        msg = consumer_normal.consume_one(timeout=3)
        if not msg:
            break
    consumer_normal.close()

    # Then MARKETING
    print("\n  Consuming from MARKETING topic:\n")
    consumer_mkt = NotificationConsumer(TOPIC_MARKETING, "worker-marketing")
    for _ in range(3):
        msg = consumer_mkt.consume_one(timeout=3)
        if not msg:
            break
    consumer_mkt.close()

    # ============================================================
    # Test 5: Full Pipeline
    # ============================================================
    print()
    print("=" * 55)
    print("TEST 5: Full Pipeline (Dedup -> Rate Limit -> Kafka -> Consume)")
    print("=" * 55)
    print()

    r.flushdb()  # clean slate

    def full_pipeline(notif: dict) -> str:
        nid = notif["notification_id"]
        priority = notif.get("priority", "TRANSACTIONAL")
        print(f"\n  [{nid}] {priority}: {notif['template_id']}")

        # Step 1: Dedup
        dedup_key = f"{notif.get('source', 'api')}:{notif['template_id']}:{nid}"
        if dedup.is_duplicate(dedup_key):
            print(f"    DEDUP: duplicate -- skipped")
            return "DUPLICATE"

        # Step 2: Rate limit
        if not rate_limiter.allow(notif["user_id"], priority):
            print(f"    RATE LIMITED")
            return "RATE_LIMITED"

        # Step 3: Publish to Kafka
        print(f"    Publishing to Kafka topic...")
        producer.send(notif)
        return "QUEUED"

    # Send some notifications through the full pipeline
    pipeline_notifs = [
        {"notification_id": "p1", "template_id": "order_confirm",
         "user_id": "alice", "priority": "TRANSACTIONAL", "source": "orders"},
        {"notification_id": "p1", "template_id": "order_confirm",
         "user_id": "alice", "priority": "TRANSACTIONAL", "source": "orders"},  # duplicate!
        {"notification_id": "p2", "template_id": "2fa",
         "user_id": "alice", "priority": "CRITICAL", "source": "auth"},
        {"notification_id": "p3", "template_id": "promo",
         "user_id": "alice", "priority": "MARKETING", "source": "marketing"},
    ]

    for notif in pipeline_notifs:
        result = full_pipeline(notif)

    print("\n\n  Pipeline complete.")
    print("  Duplicate was caught by Redis SETNX.")
    print("  Critical bypassed rate limit.")
    print("  Each priority went to its own Kafka topic.")

    r.close()


def run_producer_only():
    """Just produce test notifications."""
    producer = NotificationProducer()
    create_topics()

    for i in range(10):
        priority = ["CRITICAL", "TRANSACTIONAL", "MARKETING"][i % 3]
        notif = {
            "notification_id": f"test-{i}",
            "template_id": f"template_{i}",
            "user_id": f"user_{i}",
            "priority": priority,
        }
        print(f"  Producing: {priority} - {notif['template_id']}")
        producer.send(notif)


def run_consumer_only():
    """Consume from all three topics."""
    for topic, label in [(TOPIC_HIGH, "HIGH"), (TOPIC_NORMAL, "NORMAL"),
                         (TOPIC_MARKETING, "MARKETING")]:
        print(f"\n--- {label} topic ---\n")
        consumer = NotificationConsumer(topic, f"worker-{label.lower()}")
        for _ in range(10):
            msg = consumer.consume_one(timeout=2)
            if not msg:
                break
        consumer.close()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "full"

    if mode == "producer":
        run_producer_only()
    elif mode == "consumer":
        run_consumer_only()
    else:
        run_full_demo()
