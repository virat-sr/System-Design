# Notification System -- System Design Plan (HLD + LLD)

> **Language:** Python (+ Go for concurrency if needed)
> **Started:** 2026-12-12

---

## Phase 1: Architecture Overview + Core Models

### HLD Concepts
- [ ] End-to-end data flow: API -> Dedup -> Preferences -> Priority Queue -> Workers -> Providers
- [ ] Why notification systems exist as separate infrastructure (not embedded in each service)
- [ ] Three traffic classes: critical (2FA), transactional (order), marketing (bulk)

### LLD Code
- [ ] `models.py` -- ChannelType, DeliveryStatus, DeliveryResult enums
- [ ] User, UserPreferences, Notification dataclasses

---

## Phase 2: Channel Delivery (Strategy Pattern)

### HLD Concepts
- [ ] Provider landscape: FCM/APNs (push), SES/SendGrid (email), Twilio (SMS)
- [ ] Why channel-specific workers (different rate limits, retry semantics)
- [ ] Provider error types: retryable (5xx/timeout) vs fatal (invalid token, bad address)

### LLD Code
- [ ] `channels.py` -- NotificationChannel ABC, EmailChannel, SMSChannel, PushChannel
- [ ] Strategy pattern: registry map for O(1) channel lookup
- [ ] Channel sends with mock providers

---

## Phase 3: Reliability -- Retry, Fallback, Circuit Breaker

### HLD Concepts
- [ ] At-least-once delivery: why not exactly-once with external providers
- [ ] Exponential backoff: why not fixed delay
- [ ] Circuit breaker states: CLOSED -> OPEN -> HALF_OPEN
- [ ] Chain of responsibility: try preferred channels in order

### LLD Code
- [ ] `retry.py` -- RetryPolicy with exponential backoff
- [ ] `circuit_breaker.py` -- ChannelCircuitBreaker (failure threshold, recovery probe)
- [ ] `fallback.py` -- Fallback chain: try channel 1 -> retry exhausted -> channel 2

---

## Phase 4: Dedup + Rate Limiting + Templates

### HLD Concepts
- [ ] Dedup with Redis SETNX: why idempotency keys matter (crash after send, before ack)
- [ ] Sliding window rate limiting vs token bucket
- [ ] Template injection attack: why single-pass regex matters

### LLD Code
- [ ] `dedup.py` -- IdempotencyChecker (simulated Redis SETNX)
- [ ] `rate_limiter.py` -- SlidingWindowRateLimiter (per-user, per-category)
- [ ] `template_engine.py` -- Single-pass regex template renderer

---

## Phase 5: Priority Isolation + Quiet Hours + Preferences

### HLD Concepts
- [ ] Kafka topic separation: notifications-high / normal / marketing
- [ ] Head-of-line blocking: why one queue for everything fails
- [ ] Quiet hours: Redis ZSET scheduler (defer, don't drop)
- [ ] Preference service: fail-open for critical, fail-closed for marketing

### LLD Code
- [ ] `priority_queue.py` -- Priority-based routing simulation
- [ ] `scheduler.py` -- Quiet hours deferral with sorted-set simulation
- [ ] `preferences.py` -- UserPreferenceService with cache + fallback policy

---

## Phase 6: Scaling Math + Failure Modes + Production Reality

### HLD Concepts
- [ ] Throughput: 10M/day, 10K/s peak, latency budgets
- [ ] Storage: preferences (1KB/user), dedup keys (24hr TTL), delivery log
- [ ] Dead Letter Queue: poison messages, monitoring, replay
- [ ] Token hygiene: invalidate on 410/NOT_REGISTERED, sweep stale after 90 days
- [ ] Notification fatigue: frequency caps, digest batching

### LLD Code
- [ ] `failures.py` -- DLQ simulation, provider outage, stale token handling

---

## Phase 7: Full Pipeline + Interactive Demo + Documentation

### Code
- [ ] `service.py` -- NotificationService orchestrator (full pipeline)
- [ ] `main.py` -- Interactive demo: send notifications, see the pipeline
- [ ] `WALKTHROUGH.md`, `LEARNING-LOG.md`, `README.md`
- [ ] Update `SD-PROGRESS.md`

---

## Key Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Channel dispatch | Strategy pattern | New channels without modifying service |
| Fallback | Chain of responsibility | Try channels in preference order |
| Delivery guarantee | At-least-once + idempotent | Can't guarantee exactly-once to external |
| Queue strategy | Topic per priority | Prevents head-of-line blocking |
| Dedup | Redis SETNX + TTL | Absorbs retry duplicates |
| Rate limit | Sliding window | More accurate than fixed window |
| Template | Single-pass regex | Prevents injection attacks |
| Quiet hours | Redis ZSET defer | Don't drop, defer to delivery time |
| Pref failure | Fail-open critical, fail-closed marketing | Critical = availability, marketing = safety |
