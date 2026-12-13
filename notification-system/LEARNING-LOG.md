# Notification System -- Learning Log

> System Design Topic #5 | Python + Go | Dec 2026
> Concepts: HLD + LLD combined. Reliability at scale, priority isolation, channel strategy, dedup, rate limiting

---

## Q&A Scorecard

| # | Topic | Question | Result | Notes |
|---|-------|----------|--------|-------|
| Q1 | Architecture | Why separate notification service, not each team calls providers? | pass | Said centralized tracking, monitoring, consistent integration. Key additions: priority isolation prevents marketing starving 2FA, single rate limiter respects provider quotas. |
| Q2 | Data flow | Three missing pipeline steps (dedup, preferences, queue) | ~partial | Got preferences, async queue, DLQ. Missed that **dedup + rate limit happen FIRST** before channel selection. Early rejection saves work. |
| Q3 | Priority tiers | Examples of critical/transactional/marketing, one queue problem | pass | Good examples: 2FA (critical), order confirm (transactional), new product (marketing). Correctly said they need different queues. |
| Q4 | Latency budget | Where to spend 500ms internal budget for critical path? | ~partial | Said "better queue and retry." Correct direction but missed specifics: **Redis cache for preferences (1ms vs 100ms Postgres), separate high-priority topic, skip queue entirely for critical.** |
| Q5 | Delivery status | Notification lifecycle states | ~partial | Said queued -> pending -> delivered/failed. Missed **SENT != DELIVERED** distinction. SENT = provider accepted. DELIVERED = confirmed at device. |
| Q6 | Critical flag | What changes when critical=True? | pass | Said critical skips queue, sent directly. Full list: skip rate limit, preferences, quiet hours, queue. Dedup NEVER skipped. |
| Q7 | Strategy pattern | Common interface for Email/SMS/Push channels | pass | Correctly identified strategy pattern. Third time using it (elevator, BookMyShow, now notification). |
| Q8 | Error types | Fatal vs retryable errors, why it matters for fallback | pass | Said fatal shouldn't be retried. Key: fatal = skip retries immediately, fallback to next channel. Saves seconds on critical path. |
| Q9 | Send result | What should channel.send() return? | pass | Said True/False + reason, logged not shown to user. Extended to SendResult with retryable flag for retry/fallback decision. |
| Q10 | Backoff | Exponential backoff formula, why not fixed delay | pass | Said don't bombard a down service, give it time. Formula: base * 2^attempt. |
| Q11 | Fallback chain | What happens after all retries fail on one channel? | ~partial | Jumped to DLQ. Missed **fallback chain first**: try next channel in preference order. DLQ is LAST resort after ALL channels exhausted. Pattern: Chain of Responsibility. |
| Q12 | Rate limiting | Fixed window vs sliding window problem | pass | Nailed boundary attack: 10 requests at 2:59 + 10 at 3:01 = 20 in 2 minutes. Sliding window prevents this. |
| Q13 | Priority isolation | Why separate topics, not priority field in one topic? | ~partial | Said clean architecture and maintenance. Missed core reason: **FIFO queue can't skip ahead**. 2FA stuck behind 10M marketing messages = head-of-line blocking. |
| Q14 | Quiet hours deferral | How to store notifications for later delivery? | ~partial | Said "queue with fixed time dispatch." Right direction but missed specific structure: **Redis ZSET** (sorted set) with score = delivery timestamp. Query `ZRANGEBYSCORE 0 <now>` for due items. O(log n). |
| Q15 | Critical + quiet hours | 2FA at 11pm during quiet hours? | pass | Correctly said deliver immediately. Critical bypasses quiet hours. |
| Q16 | Scaling workers | Workers needed at 10K/sec peak | pass | Correctly calculated: 60 push, 30 email, 10 SMS workers (at 100/worker). |
| Q17 | Storage math | Dedup Redis memory for 10M keys x 50 bytes | fail | Said 200KB. Correct answer: **500MB** (10M x 50 = 500,000,000 bytes). Always do napkin math carefully: M x bytes = big numbers. |

---

## Revision Cheat Sheet (Struggled Topics)

### 1. Dedup + rate limit happen FIRST
Before preferences, before channel selection. Reject duplicates and rate-limited requests early to save work. Don't waste time rendering templates for a notification you'll discard.

### 2. SENT != DELIVERED
SENT = provider accepted our API call (message is in their system).
DELIVERED = provider confirmed it reached the user's device.
Phone off for 3 days? SENT but never DELIVERED.

### 3. Fallback chain BEFORE DLQ
Email fails -> try Push -> try SMS -> THEN DLQ. Chain of Responsibility pattern. DLQ is only after ALL channels, ALL retries exhausted.

### 4. FIFO queue can't skip ahead
Single topic with priority field: worker reads from head, can't jump to high-priority messages buried behind 10M bulk messages. Separate topics = separate consumer groups = no interference.

### 5. Critical path: skip everything you can
Critical notifications skip: rate limit, preferences, quiet hours, queue.
Only dedup stays (sending 2FA code twice is confusing).
Some systems call provider directly from API (no queue at all).

### 6. Redis ZSET for deferred notifications
Quiet hours: don't DROP, DEFER. Store in sorted set with score = delivery timestamp.
Poll: `ZRANGEBYSCORE deferred 0 <now>` returns all due items. O(log n + due).
Regular queue can't do "give me items due at 8am" without scanning all messages.

### 7. Napkin math: M x bytes = MB, not KB
10M x 50 bytes = 500 MB, not 200 KB. Common interview trap.
Quick reference: 1M x 1KB = 1 GB. 1B x 1KB = 1 TB.

---

## Key Formulas

### Exponential Backoff
```
delay = base * 2^attempt + random_jitter
Example (base=1s): 1s, 2s, 4s, 8s, 16s
Jitter prevents thundering herd (all clients retrying at same instant)
```

### Sliding Window Rate Limit
```
window = [timestamps of recent notifications for this user]
prune: remove timestamps older than (now - window_seconds)
allow: len(window) < max_requests
```

### Dedup Key
```
key = "source:event_type:event_id"
Redis: SET key NX EX 86400  (24hr TTL)
NX = only set if not exists (atomic check-and-set)
```

### Circuit Breaker
```
CLOSED: requests flow normally
  -> failure_count >= threshold -> OPEN
OPEN: all requests rejected immediately
  -> recovery_timeout elapsed -> HALF_OPEN  
HALF_OPEN: allow ONE probe request
  -> probe succeeds -> CLOSED
  -> probe fails -> OPEN
```

---

## Design Patterns Used

| Pattern | Where | Why |
|---------|-------|-----|
| Strategy | NotificationChannel (Email/SMS/Push) | New channels without modifying service |
| Chain of Responsibility | Fallback chain (Email -> Push -> SMS -> DLQ) | Try channels in order until one succeeds |
| Observer | Upstream services emit notifications | Orders/Auth don't know delivery details |
| Factory | ChannelRegistry (dict lookup) | O(1) channel resolution by type |

---

## Interview Tips

- **Open with the data flow** -- draw: API -> dedup -> prefs -> priority queue -> workers -> provider
- **Mention priority isolation unprompted** -- "critical 2FA can't sit behind 10M marketing emails"
- **Fatal vs retryable errors** -- shows you've worked with real provider APIs
- **Fail-open vs fail-closed** -- "if preference service is down, I still send the 2FA code (fail-open) but block marketing (fail-closed)"
- **Napkin math** -- do storage/throughput calculations on the board without being asked
- **Circuit breaker** -- name the three states (CLOSED/OPEN/HALF_OPEN), interviewers love this
- **Dedup = SETNX** -- same pattern as distributed locking, shows Redis depth
- **Thundering herd + jitter** -- mention proactively when discussing retry

## Commands for Quick Revision

```bash
cd C:\Dev\learning\SD\notification-system

# Phase 1: Models + enums
uv run python models.py

# Phase 2: Strategy pattern channels
uv run python channels.py

# Phase 3: Retry + circuit breaker + fallback
uv run python reliability.py

# Phase 3b: Thundering herd (Go)
cd thundering-herd && go run . -both

# Phase 4: Dedup + rate limit + templates
uv run python dedup_rate_template.py

# Phase 5: Priority queues + quiet hours
uv run python priority.py

# Phase 6: Scaling math + failure modes
uv run python failures.py

# Phase 7: Full pipeline
uv run python service.py
```

## Production Simulation (production.py)

```bash
docker compose up -d
uv run python production.py
```

### What was simulated vs what production.py uses

| Component | Local simulation (phases 1-7) | Production code (production.py) |
|-----------|------------------------------|--------------------------------|
| Dedup | Python dict + TTL cleanup | **Redis SET NX EX** (atomic, auto-expires) |
| Rate limit | Python deque + manual prune | **Redis ZSET** (ZADD/ZREMRANGEBYSCORE/ZCARD) |
| Quiet hours | Python heapq | **Redis ZSET** (ZADD with score=timestamp, ZRANGEBYSCORE) |
| Priority queue | Python heapq | **Kafka 3 topics** (high/normal/marketing) |
| Workers | Synchronous, in-process | **Kafka consumers** (consumer groups, manual offset commit) |
| Providers | random() mock | Still mocked (need real SES/Twilio/FCM accounts) |

### Still not covered (would need real infrastructure)

| What | Why not | Production tool |
|------|---------|----------------|
| Provider APIs | Need accounts + billing | SES, Twilio, FCM SDKs |
| Postgres for preferences | Overkill for demo | SQLAlchemy + migrations |
| Cassandra for delivery log | Needs cluster | Cassandra driver |
| Prometheus metrics | Needs Prometheus server | prometheus_client library |
| Grafana dashboards | Needs Grafana server | JSON dashboard configs |

## References
- Amazon SES, Twilio, FCM: real provider APIs and error codes
- Redis SETNX: atomic dedup/idempotency (same as BookMyShow seat locking)
- Redis ZSET: sliding window rate limit, deferred scheduling, sorted scores
- Kafka consumer groups: topic-per-priority isolation
- Kafka manual offset commit: at-least-once delivery guarantee
- Circuit breaker: Michael Nygard, "Release It!"
- Bitnami Kafka Docker: KRaft mode (no Zookeeper needed)
