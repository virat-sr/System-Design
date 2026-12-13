# Notification System (HLD + LLD)

**Status: Planned, not yet built.** See `PLAN.md` for the 7-phase roadmap.

Covers: strategy pattern for channels, retry + circuit breaker, dedup, rate limiting, priority queues, quiet hours, dead letter queues.

## Planned Run Commands

```bash
cd notification-system
uv sync

uv run python models.py              # Domain models + enums
uv run python channels.py            # Strategy pattern: email/SMS/push
uv run python reliability.py         # Retry + circuit breaker + fallback
uv run python dedup_rate_template.py  # Dedup, rate limit, templates
uv run python priority.py            # Priority queues + quiet hours
uv run python failures.py            # DLQ, provider outage, stale tokens
uv run python main.py                # Full pipeline interactive demo
```

## Key Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Delivery guarantee | At-least-once + idempotent | Can't do exactly-once with external providers |
| Queue strategy | Topic per priority | Prevents head-of-line blocking |
| Dedup | Redis SETNX + TTL | Absorbs retry duplicates |
| Rate limit | Sliding window | More accurate than fixed window |
| Quiet hours | Defer, don't drop | Redis ZSET scheduler |
