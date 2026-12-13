# System Design — Learning Progress

Reference: https://nishchalnishant.gitbook.io/system-design

| # | Topic | Date | Status | Notes |
|---|-------|------|--------|-------|
| 1 | Unique ID Generator | 2026-11-27 | 🟡 in progress | Phase 1-5 done, Phase 6-7 remaining |
| 2 | URL Shortener | 2026-12-03 | ✅ done | 6 phases: base62, core, write-through cache (E5/E6), sharding, CDN sim, full stack |
| 3 | Book My Show | 2026-12-07 | ✅ done | Go + Redis + SQLite. Seat locking (SET NX, Lua), booking saga, cancellation + refund, DB UNIQUE safety net, 16 design patterns. Interactive demos. |
| 4 | Elevator System | 2026-12-11 | ✅ done | Python + Go. FCFS/SCAN/LOOK scheduling, Simple + PathAware dispatch, per-elevator locks (Go concurrency), zoning, boarding cap, emergency mode. ASCII sim. |
| 5 | Notification System (HLD+LLD) | 2026-12-12 | ✅ done | Python + Go. Strategy channels, chain-of-responsibility fallback, circuit breaker, exponential backoff + jitter, dedup (SETNX), sliding window rate limit, template engine, priority isolation (3 queues), quiet hours (ZSET defer), fail-open/fail-closed prefs, DLQ, token hygiene, thundering herd sim (Go). 7 phases. |
