# Rate Limiter: Requirements and Build Plan

This plan draws on two references:
- [HLD: Rate Limiter](https://nishchalnishant.gitbook.io/system-design/module-root-status-unread-tags-root-system-design-summary/05-hld-problems/01-easy/rate-limiter)
- [LLD: Design a Rate Limiter](https://nishchalnishant.gitbook.io/system-design/module-root-status-unread-tags-root-system-design-summary/06-lld/05-problems/01-core-problems/02-design-rate-limiter)

We build it **step by step**. First the algorithms, in Python. Then the concurrent library, in Go. Then a distributed HTTP limiter backed by Redis. Finally, an experiment that turns the limiter into a standalone gRPC service. Each step matches one deep dive from the references. Every step has its own acceptance criteria and interview questions.

---

## 0. Languages, Services and Tooling

### Which language for which part

| Part | Language | Why |
|---|---|---|
| Algorithm exploration (Steps 1–2), load generation, analysis | **Python** | Quick to change, matches the LLD guide, and easy to plot results |
| Concurrency, request-path middleware, Redis, failure handling, gRPC service (Steps 3–5, 7–10) | **Go** | `go test -race` catches race conditions exactly, it hits < 1 ms P99 comfortably, and `net/http` and gRPC are idiomatic |
| Rules/admin service (Step 6) | **Python** (FastAPI) | Ordinary CRUD with no speed pressure, kept apart from the request path |
| Redis Lua scripts | **Lua** in one shared `lua/` folder | The logic that keeps counters correct exists exactly once, and both languages load the same files |

### Service boundaries

Rule of thumb: a piece gets its own service only if it scales differently, is deployed on a different schedule, needs to fail separately, has a different owner, or is in a different language.

- **go-app** (×N): the application, with the rate-limit check built in as a **library**. The check is not a network call, so there is no extra hop.
- **py-rules-service**: rule CRUD. Rules are fetched by the Go servers every 60 s and cached. If this service is down, traffic continues on the last cached rules.
- **Redis**: shared counters.
- **go-ratelimit-svc** (Step 10 only): the same library behind gRPC, built to **measure** what a separate service costs.

### Runtime (from Step 5 on, `docker compose up`)

```
┌──────────────────────────────────────────────────────┐
│  nginx (load balancer :8080)                         │
│     ├──► go-app-1 ─┐                                 │
│     ├──► go-app-2 ─┼──► redis (shared counters)      │
│     └──► go-app-3 ─┘         ▲                       │
│              │ every 60 s: GET /rules                │
│              ▼               │                       │
│     py-rules-service (:9000) │                       │
│                              │                       │
│  (Step 10) envoy ──gRPC──► go-ratelimit-svc ──┘      │
└──────────────────────────────────────────────────────┘
   Locust load generator (Python) runs on your laptop
```

Steps 1–4 need no Docker: run them with `pytest` and `go test -race ./...`.

### Test tooling

| Need | Tool |
|---|---|
| Go unit tests against Redis | **miniredis**: a Redis server inside the test process that runs Lua scripts and has a controllable clock (`FastForward`) |
| Python unit tests against Redis | **fakeredis** with `lupa` for Lua |
| Integration tests on real Redis | **testcontainers-go**: a fresh Redis container for each test run |
| Redis failures (Step 8) | **Toxiproxy**: adds latency, drops connections, freezes traffic |
| Busy keys (Step 9) | A **3-node Redis Cluster** in Compose |
| gRPC unit tests (Step 10) | **bufconn**: an in-memory gRPC connection with no real network |
| Load and latency | **Locust** (or k6). Record P50, P99 and P99.9 |

---

## 1. Problem Statement

A rate limiter caps how many requests a client may make in a time window. When a client goes over the limit, the request is rejected with **HTTP 429 Too Many Requests**. The limiter must:
- support several algorithms and several scopes (user, IP, API key, endpoint);
- stay correct when the application runs on many server instances.

## 2. Functional Requirements

| ID | Requirement | Built in |
|----|-------------|----------|
| FR1 | `allow(key) -> bool` decides whether a request is allowed against a configured limit, for example 100 requests per minute | Step 1 |
| FR2 | The algorithm is pluggable (Strategy pattern): Token Bucket, Fixed Window, Sliding Window Log, Sliding Window Counter and Leaky Bucket | Steps 1–2 |
| FR3 | Each key (user, IP, API key or endpoint) is counted separately | Step 3 |
| FR4 | Several limits can apply at once (IP **and** user **and** API key). A request passes only if every limit passes | Step 4 |
| FR5 | Every HTTP response carries `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`. A rejected request gets `429` plus `Retry-After` | Step 5 |
| FR6 | Rules can be set per endpoint and per user tier (free, pro, enterprise) **without a code deploy** | Step 6 |
| FR7 | Correct across N app servers: a user cannot get N× the limit | Step 7 |
| FR8 | Failure behaviour is configurable per rule: fail open or fail closed when Redis is down | Step 8 |
| FR9 | Allowlisted clients skip the check. Denylisted clients are rejected without a Redis call | Step 9 |
| FR10 | The limiter can also run as a standalone gRPC service that any gateway or app can call | Step 10 |

**Out of scope:** limiting bytes on streaming APIs (we write about it but don't build it), billing and quotas, and a UI.

## 3. Non-Functional Requirements

| Concern | Target |
|---------|--------|
| Latency | The check adds **< 1 ms at P99** in library mode. Step 10 measures how much the gRPC hop adds |
| Scale | Designed for **1M requests/sec** globally. We benchmark locally and extrapolate |
| Accuracy | Going **< 0.1% over the limit** is acceptable in exchange for the latency target |
| Availability | No single point of failure. If the limiter or the rules service fails, the app keeps working (Steps 6, 8, 10) |
| Thread safety | Concurrent requests for the same key never let more than the limit through |
| Memory | O(1) per key for counter-based algorithms. The Sliding Window Log is O(limit) per key, about 16 B per timestamp |

## 4. Core Entities

| Entity | Fields | Notes |
|--------|--------|-------|
| `Rule` | `rule_id`, `scope` (user/ip/api_key/endpoint), `tier`, `endpoint`, `limit`, `window_seconds`, `algorithm`, `fail_mode` | Owned by py-rules-service and cached by the Go servers |
| Counter / bucket state | `key`, algorithm state, `expires_at` | In memory (Steps 1–4) or in Redis (Step 7+) |
| `Client` | `client_id`, `tier`, `api_key` | Used to pick the rule |
| `Decision` | `allowed`, `limit`, `remaining`, `reset_at`, `retry_after` | Its fields become the response headers and the gRPC response |

## 5. APIs

```
# Library
Python:  limiter.allow(key) -> bool
Go:      Allow(ctx, key) (Decision, error)

# HTTP (go-app middleware wraps every route)
GET /api/anything -> 200 + X-RateLimit-* headers, or 429 + Retry-After

# Rules service (py-rules-service)
PUT /admin/rules/{rule_id}   body: {scope, tier, endpoint, limit, window_seconds, algorithm, fail_mode}
GET /rules                   (with an ETag, so the Go servers can poll cheaply)

# gRPC (go-ratelimit-svc, Step 10)
rpc ShouldRateLimit(RateLimitRequest) returns (RateLimitResponse)
```

---

