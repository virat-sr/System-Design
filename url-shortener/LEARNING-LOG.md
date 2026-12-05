# URL Shortener — Learning Log

> Personal study tracker. What I nailed, what I need to revise, and notes to study later.

---

## Phase 1: Base62 Encoding
**Date**: 2026-12-03

### What I Got Right ✅
- **Base62 vs base64**: Knew base62 uses `a-z A-Z 0-9` (26+26+10=62). Knew base64 is bad for URLs because of unsafe characters like `/`.
- **High-level caching design** (from earlier discussion): Described the full multi-layer caching flow — CDN edges → Redis → Postgres with LRU eviction, TTL, and write-through on create. Strong instinct.
- **ID generation options**: Recalled Snowflake, ticket server with batch pulls, Redis INCR. Correctly identified UUID downsides (storage, not sortable).
- **302 vs 301 redirect**: Picked 302 correctly — need analytics, can't let browser cache permanently.
- **TOCTOU at DB level**: Knew the DB constraint handles races, no separate app-level locking needed.

### What I Need to Revise 🔄
- **Why not raw Snowflake ID as short code?** Didn't know the answer. Reason: it works but it's 18 chars vs 11 chars. Base62 is compression — more symbols in alphabet = fewer digits for same number. Also leaks sequential ordering (enumerable).
- **Percent-encoding (%2F)**: Didn't know what `%2F` means. It's URL encoding — unsafe characters get encoded as `%` + hex ASCII code. `/` = ASCII 47 = hex `2F` = `%2F`. This is WHY base64 is bad for URLs: `a+b/c=` becomes `a%2Bb%2Fc%3D` (18 chars instead of 6).
- **Left-padding in base62**: Didn't understand the padding logic. `encode(5)` → `"0000005"` (pad to min 7 chars). Purpose: consistent URL length + slightly harder to guess.

### Study Notes 📖

**Base conversion — the core algorithm:**
```
To convert any number to base-N:
  1. divmod(num, N) → gives quotient and remainder
  2. remainder maps to a character in the alphabet
  3. repeat with the quotient until quotient = 0
  4. reverse the result (first remainder = last digit)

Example: 1000 in base62
  1000 ÷ 62 = 16 remainder 8  → '8'
    16 ÷ 62 =  0 remainder 16 → 'g'
  Result: "g8" (reversed from ['8','g'])
  Padded: "00000g8"
```

**URL encoding cheat sheet:**
```
Character   Hex    URL-encoded
/           2F     %2F
+           2B     %2B
=           3D     %3D
(space)     20     %20
```

**Why base62 for URL shorteners:**
- 62 chars, all URL-safe (no encoding needed)
- 7-char code = 62^7 = 3.5 trillion possible URLs
- Denser than decimal: 18-digit number → 11-char code
- Not base64: the `+`, `/`, `=` chars need percent-encoding in URLs

**E5 vs E6 terminology:**
- These are engineer levels (like Meta/Google bands)
- E5 = senior who knows WHAT to build
- E6 = staff who knows WHY and WHEN — pattern-aware, reasons about access patterns

### Code Written
- Wrote `encode()` pseudocode — got the full algorithm right: guard negatives, handle zero, divmod loop, collect remainders, reverse, pad.

### What I Got Right (Updated) ✅
- **encode() algorithm**: Nailed the full flow from pseudocode — non-negative guard, zero edge case, divmod loop with remainder lookup, reverse, left-pad to min length.

### Minor Correction 🔧
- Said "once number less than 0" — should be "once number equals 0". The quotient never goes negative (positive ÷ positive stays ≥ 0). Loop condition is `while num > 0`, not `while num >= 0`.

### What I Got Right (Updated 2) ✅
- **decode() algorithm**: Knew it's multiply-by-base-and-add using `ALPHABET.index(char)`. Got it in one shot.

### Open Questions
- None for Phase 1 — concepts solid, ready for Phase 2

---

## Phase 2: Core Shortener Service
**Date**: 2026-12-03
**Stack**: FastAPI + SQLite + Snowflake ID + Base62

### What I Got Right ✅
- **short_code as PRIMARY KEY**: Knew it's for uniqueness via DB constraint. Also raised the trade-off — what about sorting/analytics? Good instinct.
- **Production columns**: Got `created_at` and `created_by` immediately.
- **Click tracking deferral**: Decided to defer click analytics to V2 — not on the hot path. Right call: "slow analytics OK, don't hamper main service speed."
- **Snowflake collision reasoning**: Worked through that sign+timestamp can be same, and if timestamp is same then sequence matters. Knew the lock is the mechanism that prevents it. Right direction.

### What I Learned 🔄
- **PK trade-off**: `short_code TEXT PRIMARY KEY` is correct because the hot path is `WHERE short_code = ?` (100:1 read:write). Keep `snowflake_id` as a separate column for time-based sorting/analytics, but don't make it the PK.
- **Extra production columns beyond created_at/created_by**:
  - `expires_at` — optional link expiration (NULL = never)
  - `is_active` — soft delete (deactivate without removing from DB)
  - `click_count` — but NOT in this table at scale (every click = write = lock contention). Separate `clicks` table or stream to Kafka/async queue in V2.
- **PRAGMA journal_mode=WAL**: SQLite setting for better concurrent reads. Write-Ahead Logging lets readers not block writers.
- **HttpUrl (Pydantic)**: Validates the input is actually a URL, not random text. Trust boundary validation.
- **Snowflake collision is impossible by construction, not just "unlikely"**:
  - Lock serializes access → same ms gets different sequence numbers
  - Sequence overflow → wait for next ms → different timestamp
  - Only real collision risk: two generators with same (datacenter_id, machine_id) = misconfiguration, not algorithm failure
  - The `try/except IntegrityError` in code is defensive against deployment bugs, not against the algorithm

### Study Notes 📖

**Schema (production):**
```sql
CREATE TABLE urls (
    short_code   TEXT PRIMARY KEY,  -- hot path: resolve queries this
    snowflake_id INTEGER NOT NULL,  -- sortable for analytics
    long_url     TEXT NOT NULL,
    created_by   TEXT,              -- nullable (anonymous users)
    created_at   REAL NOT NULL,
    expires_at   REAL,              -- NULL = never expires
    is_active    INTEGER DEFAULT 1  -- soft delete
);
```

**FastAPI endpoints:**
```
POST /shorten        → creates short URL, returns {short_code, short_url, long_url}
GET  /{code}         → 302 redirect (not 301, preserves analytics for V2)
DELETE /{code}       → soft delete (is_active = 0)
```

**Why 302 not 301?**
- 301 = browser caches forever, never hits server again, lose analytics
- 302 = browser asks every time, can count clicks in V2

### V2 Backlog 🗓️
- [ ] Click tracking (async, separate table, not on hot path)
- [ ] Consider Kafka/Redis streams for click events at scale

### Code Written
- `02_shortener.py` — FastAPI app with POST/GET/DELETE, Pydantic models, SQLite with WAL

### Open Questions
- None — moving to Phase 3

---

## Phase 3: Write-Through Cache (Redis)
**Date**: 2026-12-03
**Stack**: Redis 7 (Docker) + FastAPI + SQLite

### What I Got Right ✅
- **Wanted real Redis, not a dict mock**: Right instinct — Redis teaches connection pooling, TTL, memory policies, pipeline batching. A dict teaches none of that.
- **Knew write-through pattern**: From earlier discussion, already articulated create → write DB + write Redis.

### What I Need to Revise 🔄
- **Cache architecture — middleware vs service layer**: Picked middleware (c), but the production answer is a service class (b). Why? Middleware sees request/response but doesn't know what was created inside the endpoint. Write-through needs to happen INSIDE the create logic, not by parsing the response afterward. Also middleware hits every request (POST, GET, DELETE, health checks) — you'd need path filtering, which is reimplementing routing.
- **Resolve cache miss flow — mixed up create and resolve**:
  - Said "cache miss → write to DB and Redis" — WRONG for resolve
  - Resolve is a READ path: cache miss → READ from DB → backfill Redis
  - Writing to DB only happens in CREATE
  - The two flows are:
    ```
    CREATE:  write DB → write Redis (write-through)
    RESOLVE: check Redis → miss → READ DB → backfill Redis
    ```
- **Redis value structure — over-engineered it**:
  - Proposed: `{longUrl, ttl, createdAt}` as the value
  - Production answer: just the plain string `longUrl`
  - Redis has NATIVE TTL (`SET key value EX seconds`) — don't store TTL in the value
  - `createdAt` belongs in the DB, not the cache. Cache = dumb and fast.

### Study Notes 📖

**Redis as a cache (not a database):**
```
docker-compose.yml settings:
  --maxmemory 50mb              # cap memory
  --maxmemory-policy allkeys-lru  # evict least-recently-used when full
  --save ""                     # no disk persistence (DB is source of truth)
```

**Three Redis commands for URL shortener:**
```
SET <code> <long_url> EX <ttl>   # write-through on create
GET <code>                        # resolve: check cache
DEL <code>                        # deactivate: invalidate cache
```

**Service layer pattern (why not middleware):**
```python
class URLService:
    def __init__(self, db, redis):
        self.db = db
        self.redis = redis

    def create(self, long_url):
        # write DB + SET in Redis (write-through)

    def resolve(self, code):
        # GET from Redis → miss → SELECT from DB → SET in Redis (backfill)
```
Endpoints stay thin (HTTP only). Service owns caching + DB.
When you add sharding later, change the service internals — endpoints don't change.

**Monitoring Redis live:**
```bash
docker exec -it url-shortener-redis redis-cli MONITOR
```
Shows every SET/GET/DEL in real-time. Essential for debugging cache behavior.

**GIL (Global Interpreter Lock) — Python threading explained:**
```
Python threads: only ONE runs Python code at a time (even on 16 cores)

  BUT: GIL is released during I/O (network, disk)

  redis.get("key")     → GIL released while waiting on network
  db.execute("SELECT") → GIL released while waiting on disk
  x = a + b            → GIL held (CPU work)

  Thread 1: [send GET to Redis]---waiting---[got response][process]
  Thread 2:    [send GET to Redis]---waiting---[got response][process]
  Thread 3:       [send GET to Redis]---waiting---[got response][process]
                   ↑ GIL released here, threads overlap during I/O waits

  URL shortener = I/O-bound (Redis + DB) → threads work fine
  Image processing = CPU-bound → GIL kills parallelism → use Go/Rust/multiprocessing
```

**Why lazy showed 3 DB reads not 50 (real Redis vs dict):**
```
Dict (in-process, 0 latency):
  Time 0.000ms: All 50 threads check dict simultaneously → ALL MISS
  Time 0.001ms: Thread 1 backfills (too late, all 50 already missed)
  Result: 50 DB reads

Real Redis (~0.1ms network round-trip):
  Time 0.00ms: Thread 1 → GET → MISS
  Time 0.05ms: Thread 2 → GET → MISS
  Time 0.10ms: Thread 3 → GET → MISS
  Time 0.15ms: Thread 1 finishes DB read → SET in Redis (backfill!)
  Time 0.20ms: Thread 4 → GET → HIT (Thread 1 already backfilled)
  Time 0.25ms: Thread 5-50 → all HIT
  Result: 3 DB reads

  Scaling problem:
    50 threads,  0.2ms cold window → ~3 slip through   → 3 DB reads
    100K threads, 0.2ms cold window → ~3,000 slip through → 3,000 DB reads
    Write-through: 0 regardless of thread count
```

**Why write-through window = 0 for readers:**
```
  User clicks "Shorten":
    create() runs:
      1. INSERT into DB
      2. SET in Redis        ← cache warm NOW
      3. return short code   ← user gets the link

  User shares link on Twitter → people start clicking

  All readers find cache warm because:
    - No one can click a URL they haven't received yet
    - create() finished the SET BEFORE returning the code
    - Window between "URL exists" and "cache has it" = 0 for readers
```

**When Go over Python? (for interviews)**
```
  Python is fine when: I/O-bound (web APIs, DB, Redis, HTTP)
  Go is better when:
    - Millions of concurrent connections (goroutines cheaper than threads)
    - CPU-bound work (no GIL)
    - Sub-millisecond app-layer latency matters
    - Example: Bitly uses Go — billions of redirects/month
```

### What I Got Right (Updated) ✅
- **create() and resolve() logic**: Described both flows correctly on second attempt:
  - create: write DB then SET in Redis (write-through)
  - resolve: GET from Redis, miss → read DB → backfill Redis
- **Good follow-up questions**: Asked why lazy showed only 3 DB reads (not 50), and why write-through window is 0. Both show critical thinking.

### What I Learned (Updated) 🔄
- **Why lazy showed 3 DB reads not 50 with real Redis**: Python's GIL means threads take turns. Thread 1 backfills Redis in ~0.15ms. Only 3 threads got their GET in before the backfill landed. The other 47 arrived after → cache hit. With a dict (in-process, no network), all 50 check simultaneously → all miss.
- **Why write-through window = 0 for readers**: No one can click a URL that hasn't been created yet. create() writes to Redis BEFORE returning the short code to the user. By the time the user shares the link, cache is already warm.
- **GIL (Global Interpreter Lock)**: Python allows only one thread to run Python code at a time. BUT the GIL is released during I/O (network, disk). URL shortener is I/O-bound (Redis, DB), so threads overlap fine during waits. GIL matters for CPU-bound work, not for us.
- **When to use Go over Python**: Millions of concurrent connections, CPU-bound work, sub-ms latency at app layer. Bitly uses Go because billions of redirects/month. For learning system design, Python is correct choice.

### Code Written
- `docker-compose.yml` — Redis 7 with LRU eviction, no persistence
- `03_caching.py` — URLService class, FastAPI endpoints, thundering herd benchmark

### Benchmark Results (Real Redis)
```
Lazy:          3 DB reads out of 50 threads (Redis backfill is fast enough to save 47)
Write-through: 0 DB reads out of 50 threads (cache warm from create)
```
With a dict mock, lazy showed 50 DB reads (zero latency = all threads miss).
With real Redis (~0.1ms round-trip), only 3 threads hit the cold window.
BUT at 100K concurrent readers, those 3 become 3,000. Write-through: still 0.

### Open Questions
- None — moving to Phase 4

---
