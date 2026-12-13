# Notification System -- Walkthrough

## Setup

```bash
cd C:\Dev\learning\SD\notification-system
uv sync
```

## Run Commands (Local simulations — no Docker needed)

| Phase | What | Command |
|-------|------|---------|
| 1 | Models + Architecture | `uv run python models.py` |
| 2 | Channel delivery (Strategy) | `uv run python channels.py` |
| 3 | Retry + Circuit breaker + Fallback | `uv run python reliability.py` |
| 3b | Thundering herd (Go) | `cd thundering-herd && go run . -both` |
| 4 | Dedup + Rate limit + Templates | `uv run python dedup_rate_template.py` |
| 5 | Priority queues + Quiet hours | `uv run python priority.py` |
| 6 | Scaling math + Failure modes | `uv run python failures.py` |
| 7 | Full pipeline (simulated) | `uv run python service.py` |

---

## Production Simulation (Real Kafka + Real Redis)

### Prerequisites

1. **Start Docker Desktop** (open the app, wait for it to be ready)
2. Start containers:
   ```bash
   cd C:\Dev\learning\SD\notification-system
   docker compose up -d
   ```
3. Wait ~15 seconds for Kafka to initialize
4. Verify:
   ```bash
   docker compose ps
   # Should show kafka and redis both "running"
   
   docker compose logs kafka | tail -5
   # Should show "Kafka Server started"
   ```

### Run Commands

```bash
# Full demo — runs all 5 tests in sequence
uv run python production.py

# Just produce notifications to Kafka (then consume separately)
uv run python production.py producer

# Just consume from all 3 Kafka topics
uv run python production.py consumer
```

### What You'll See

#### Test 1: Redis SETNX Dedup
```
Real Redis SET key NX EX:
  First send:  duplicate=False  (key didn't exist, SET succeeded)
  Retry send:  duplicate=True   (key exists, SET NX rejected)
  TTL auto-expires after 60s (no cleanup code needed)
```
**What to learn:** This is the EXACT same command production systems use.
No in-memory dict, no cleanup thread. Redis handles expiry natively.

#### Test 2: Redis ZSET Sliding Window Rate Limit
```
Each notification = ZADD ratelimit:user_42 <timestamp> <unique_id>
Prune old:         ZREMRANGEBYSCORE ratelimit:user_42 0 <cutoff>
Count:             ZCARD ratelimit:user_42
```
**What to learn:** ZSET gives O(log n) insert, O(1) count, O(log n + k) prune.
No race conditions — Redis is single-threaded, all ops are atomic.

#### Test 3: Redis ZSET Quiet Hours Deferral
```
Defer:   ZADD deferred_notifications <deliver_at_timestamp> <notification_json>
Poll:    ZRANGEBYSCORE deferred_notifications 0 <now>
Deliver: ZREMRANGEBYSCORE deferred_notifications 0 <now>
```
**What to learn:** Sorted set with score = timestamp is THE pattern for
scheduled delivery. Same as cron jobs, delayed queues, rate limit windows.

#### Test 4: Kafka Priority Topics
```
3 topics: notifications-high, notifications-normal, notifications-marketing
3 consumer groups: worker-high, worker-normal, worker-marketing
Each consumes independently — critical never blocked by marketing.
```
**What to learn:** Topic isolation = no head-of-line blocking.
Consumer groups = multiple workers can share a topic.
Manual offset commit = at-least-once delivery guarantee.

#### Test 5: Full Pipeline
```
Notification -> Redis SETNX dedup -> Redis rate limit -> Kafka produce
  -> Kafka consume -> deliver -> commit offset
```
**What to learn:** This is production flow. Duplicate caught by Redis
before it even reaches Kafka. Rate limit is per-user via ZSET.
Critical skips rate limit. Each priority has its own topic.

### Cleanup

```bash
docker compose down          # stop containers
docker compose down -v       # stop + remove volumes (clean data)
```

### Troubleshooting

| Problem | Fix |
|---------|-----|
| `KafkaException: broker not available` | Wait 15s after `docker compose up`, Kafka needs startup time |
| `redis.ConnectionError` | Is Docker running? `docker compose ps` |
| `Topic already exists` | Normal — idempotent topic creation, not an error |
