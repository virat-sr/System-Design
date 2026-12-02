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

## 6. Build Plan: One Step per Deep Dive

### Step 1 (Python): Strategy interface + Token Bucket
- `RateLimitAlgorithm` (an ABC) with `allow() -> bool`.
- `TokenBucket(capacity, refill_rate)` with **lazy refill**: no background thread. On each call, add `elapsed × rate` tokens, cap the total at `capacity`, then take 1 token if there is one.
- Use `time.monotonic()`. **Inject the clock** so tests never call `sleep`.

**Acceptance criteria:** With capacity 5 and rate 1/s, 5 calls in a row are allowed and the 6th is rejected. After the fake clock moves 1 s forward, 1 more call is allowed. After 100 s idle, the bucket holds exactly 5 tokens.

**Interview questions:** What does a token represent? Why refill lazily? Why cap at capacity? What is the downside of lazy refill?

### Step 2 (Python): Deep Dive, the Rate Limiting Algorithms
1. **Fixed Window Counter**, with a test **proving the boundary burst**: 100 requests at 59.9 s plus 100 at 60.0 s gives 200 requests in 0.1 s.
2. **Sliding Window Log** (a deque of timestamps). Exact, but O(limit) memory.
3. **Sliding Window Counter**: `prev × (1 − elapsed/W) + curr`.
4. **Leaky Bucket**: a queue drained at a fixed rate. The references only name it, so we design it ourselves.

**Acceptance criteria:**
- One shared test suite runs against every algorithm.
- A **simulation script** feeds the same traffic patterns (steady, bursty, boundary-straddling) into every algorithm and plots the decisions. It also measures how far the Sliding Window Counter's error is from the exact log.

**Interview questions:** Token bucket or sliding window: when do you pick each? Why does fixed window have the boundary problem? When does the sliding counter's assumption of evenly spread traffic fail?

### Step 3 (Go): Port the algorithms, per-key isolation and thread safety
- Port the algorithms to a Go `Algorithm` interface. Re-writing them is deliberate: it makes you understand them a second time.
- `Limiter` with a `key → Algorithm` store. Each bucket has its own `sync.Mutex`. Create buckets with `sync.Map`'s `LoadOrStore`, or with double-checked locking. Implement both and compare.

**Acceptance criteria:** All tests pass under `go test -race`.
- 50 goroutines × 10 calls against capacity 100 gives **exactly 100** allowed.
- 2 users hit at the same time are isolated.
- A race to create the same key produces only 1 instance.
- `go test -bench` records ns per call, with and without contention.

**Interview questions:** Show the race in a naive get-or-create. Why not use one global lock? Compare `sync.Map` with a map plus `RWMutex`.

### Step 4 (Go): Deep Dive, composite limits, bursts and eviction
- `CompositeLimiter`: IP 1000/min, user 100/min and API key 500/min must **all** pass. Decide how to handle a token already used by one limiter when a later one rejects: check everything first and then commit, or accept the over-count.
- Burst control: set `capacity = max_burst`.
- Evict keys idle for more than a TTL, with a janitor goroutine, or cap the store with an LRU.

### Step 5 (Go): HTTP middleware + response headers (HLD entry)
- `net/http` middleware. Identify the client by API key, then user ID, then IP.
- `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset` go on **every** response. A rejected request gets `429` plus `Retry-After`.
- Set up docker-compose: nginx in front of 3 go-app instances, still with in-memory counters.

**Acceptance criteria:** Of 101 requests to one instance, 100 return 200 with `Remaining` counting down from 99 to 0, and the 101st returns 429.

### Step 6 (Python + Go): Deep Dive, rule configuration and the hot path
- **py-rules-service** (FastAPI with SQLite): `PUT /admin/rules/{id}`, and `GET /rules` with an ETag.
- **Go side:** the rule cache refreshes every 60 s, using `If-None-Match` so unchanged rules cost almost nothing. Lookup goes from most specific to least: endpoint rule for this tier, then the tier default, then the global default.
- Tiers: free 100/min, pro 10,000/min, enterprise unlimited.

**Acceptance criteria:**
- A rule change applies within 60 s without a restart.
- Free and pro users see different limits on the same endpoint.
- **When the rules service is killed, traffic continues on the cached rules.**

### Step 7 (Go): Deep Dive, distributed rate limiting with Redis
- **Problem demo first:** with in-memory counters, 3 instances give a user 3× the limit.
- Move state to Redis. Each check is **one round trip** and **atomic** through Lua scripts (`EVALSHA`) kept in `lua/`:
  - Fixed window: `INCR` + `EXPIRE` in one script.
  - Token bucket: the script must **set up a missing key** and **set a TTL**. The reference script does neither.
  - Sliding window log: `ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `EXPIRE`.
  - Sliding window counter: two keys and a weighted sum.
  - Take "now" from Redis `TIME`, so clock differences between servers don't matter.
- Test with miniredis for unit tests and testcontainers-go for integration tests. Load the same Lua files into fakeredis from Python to check that both languages agree.

**Acceptance criteria:**
- 3 instances with a combined limit of 100: exactly 100 allowed in total.
- Locust records the **P99 the limiter adds in library mode**. This is the baseline for Step 10.

**Interview questions:** Why is a Lua script atomic in Redis? Why not use `MULTI`/`EXEC` with `WATCH`? How many round trips does each check cost?

### Step 8 (Go): Deep Dive, failure modes
- Redis calls have a deadline set through `context` (about 50 ms), plus a circuit breaker.
- `fail_mode` per rule: **open** (allow and alert, the default), **closed** (reject, for auth and payments), or **local fallback** (the in-memory limiter from Step 3, which allows up to N× the limit).

**Acceptance criteria:** Using Toxiproxy, run three scenarios: added latency (200 ms), connections reset, and a full outage. Each fail mode behaves as configured, and the circuit breaker opens and then closes again.

### Step 9 (Go): Deep Dive, hot keys, allowlist and denylist
- **Hot key:** shard the counter as `ratelimit:{key}:{server_id}:{window}` and sum the shards periodically. Demonstrate the problem on a 3-node Redis Cluster first, then measure how much the global count lags after sharding.
- **Allowlist:** skip the check entirely.
- **Denylist:** a local Bloom filter **confirmed with an exact set**, because a Bloom filter's false positives would block real users. The reference doesn't address this.

### Step 10 (Go): Deep Dive, the rate limiter as a gRPC service
**Goal:** Extract the library into **go-ratelimit-svc** and **measure** library mode against service mode, so "should the rate limiter be a microservice?" gets an answer backed by numbers.

**10a: Build the service**
- Define `proto/ratelimit.proto`, modelled on the shape of Envoy's rate limit API:
  ```proto
  service RateLimitService {
    rpc ShouldRateLimit(RateLimitRequest) returns (RateLimitResponse);
  }
  message Descriptor   { repeated Entry entries = 1; }   // e.g. [{user_id: u1}, {endpoint: /pay}]
  message Entry        { string key = 1; string value = 2; }
  message RateLimitRequest  { string domain = 1; repeated Descriptor descriptors = 2; uint32 hits_addend = 3; }
  message DescriptorStatus  { Code code = 1; uint32 limit = 2; uint32 remaining = 3; int64 reset_unix = 4; }
  message RateLimitResponse { Code overall_code = 1; repeated DescriptorStatus statuses = 2; }
  enum Code { UNKNOWN = 0; OK = 1; OVER_LIMIT = 2; }
  ```
- The server **reuses the Steps 3–9 library unchanged**: same Redis Lua scripts, same rule cache, same failure modes. Composite limits (Step 4) become **several descriptors in one RPC**, still a single round trip.
- Add gRPC health checking and server reflection, so you can poke it with `grpcurl`.
- Unit-test the service with **bufconn**.

**10b: Call it from go-app**
- go-app gets a switch, `RATELIMIT_MODE=library|grpc`. In gRPC mode the middleware calls the service through a **shared, long-lived connection**: HTTP/2 multiplexing, with no new connection per request.
- **Deadline:** a short client-side timeout (about 20 ms). When it's exceeded, apply the rule's `fail_mode`. This is the failure mode a separate service adds.

**10c: Call it from the edge (stretch goal)**
- Put **Envoy** in front, with its global rate limit filter calling go-ratelimit-svc. That means implementing Envoy's real `envoy.service.ratelimit.v3` proto, which is a good exercise in conforming to someone else's contract.
- Compare Envoy's `failure_mode_deny` setting with our per-rule fail modes.

**Acceptance criteria:**
- The Step 7 tests pass unchanged with `RATELIMIT_MODE=grpc` (exactly 100 allowed across 3 instances).
- A **comparison table from Locust:**

  | Mode | Added P50 | Added P99 | Added P99.9 | Things that can fail |
  |---|---|---|---|---|
  | Library (Step 7) | | | | Redis |
  | gRPC, same host | | | | Redis + svc |
  | gRPC, via Envoy at the edge | | | | Redis + svc + Envoy |
- Kill go-ratelimit-svc while traffic is running: the deadline plus `fail_mode` keeps the app serving.
- In `DESIGN.md`, a verdict: at what point would you choose service mode over the library?

**Interview questions:**
- Library vs sidecar vs central service: what does each cost, and when does each win?
- Why gRPC rather than REST for this call? (HTTP/2 multiplexing, protobuf size and speed, a typed contract.)
- How do deadlines propagate, and what happens when the limiter is slower than the request it protects?
- How does Envoy's descriptor model express hierarchical limits?

### Step 11 (write-up, no code): multi-region and open questions
In `DESIGN.md`:
- **Multi-region:** sticky home region vs independent per-region limits vs async global replication. Pick one and justify it.
- Rate-limiting streaming APIs (WebSocket, gRPC streams), where the unit is bytes.
- Fair limits under shared load.
- **Capacity:** Redis memory for 10M keys under each algorithm, and Redis node count and limiter instance count for 1M checks/sec, using the latency numbers from Steps 7 and 10.

---

## 7. Repo Layout

```
Rate Limiter/
├── REQUIREMENTS.md
├── DESIGN.md                  ← notes per step, benchmark tables, Step 11 write-up
├── lua/                       ← shared Redis scripts (fixed_window, token_bucket, sliding_log, sliding_counter)
├── proto/ratelimit.proto      ← Step 10
├── python/
│   ├── algorithms/            ← Steps 1–2
│   ├── simulation/            ← algorithm comparison plots
│   ├── rules_service/         ← Step 6 (FastAPI)
│   ├── loadtest/              ← Locust files
│   └── tests/
├── go/
│   ├── go.mod
│   ├── limiter/               ← algorithms, Limiter, CompositeLimiter (Steps 3–4)
│   ├── redisstore/            ← Redis algorithms + circuit breaker (Steps 7–9)
│   ├── rules/                 ← rule cache client (Step 6)
│   ├── middleware/            ← HTTP middleware (Step 5)
│   ├── cmd/app/               ← go-app
│   └── cmd/ratelimit-svc/     ← gRPC service (Step 10)
└── deploy/
    ├── docker-compose.yml     ← nginx, go-app ×3, redis, rules service, toxiproxy
    ├── docker-compose.cluster.yml  ← Redis Cluster (Step 9)
    ├── docker-compose.grpc.yml     ← ratelimit-svc + envoy (Step 10)
    ├── nginx.conf
    └── envoy.yaml
```

## 8. Definition of Done

- All tests pass: `pytest` and `go test -race ./...`.
- Steps 7, 8 and 10 are shown working with the 3-instance docker-compose setup.
- The library vs gRPC latency table is filled in with measured numbers.
- `DESIGN.md` answers every interview question above in your own words.
