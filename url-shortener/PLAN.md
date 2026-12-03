# URL Shortener — Step-by-Step System Design

> Reference: https://nishchalnishant.gitbook.io/system-design

---

## Phase 1: Base62 Encoding (The "Shortening" Trick)

### Step 1 — Understand base conversion
- [ ] Why base62 not base64? (URL-safe characters: no +/=)
- [ ] Calculate capacity: 62^7 = 3.5 trillion codes
- [ ] Walk through a manual conversion: 1000 → base62

### Step 2 — Code it
- [ ] **Code it**: `encode(num) → str` using repeated divmod
- [ ] **Code it**: `decode(str) → int` for the reverse
- [ ] **Test it**: round-trip 10,000 Snowflake IDs

> **Deliverable**: `01_base62.py` + `base62.py` (reusable module)

---

## Phase 2: Core Shortener Service

### Step 3 — Build create + resolve
- [ ] Schema: `short_code TEXT PRIMARY KEY, long_url TEXT, created_at REAL`
- [ ] `create(long_url)`: Snowflake ID → base62 → INSERT → return code
- [ ] `resolve(short_code)`: SELECT → return long URL
- [ ] Discuss: why no deduplication? (privacy — different users, different codes)
- [ ] Discuss: TOCTOU — the DB PRIMARY KEY IS the lock (no app-level locking)

### Step 4 — Benchmark
- [ ] Create + resolve 1,000 URLs, measure throughput
- [ ] Notice: every resolve hits the DB. What happens when a link goes viral?

> **Deliverable**: `02_shortener.py`

---

## Phase 3: Write-Through Cache ⭐ (The E5/E6 Differentiator)

### Step 5 — Build LRU cache
- [ ] `LRUCache` using `collections.OrderedDict`
- [ ] Track hits, misses, hit rate

### Step 6 — Compare lazy vs write-through
- [ ] **Lazy**: resolve() checks cache → miss → DB → backfill
- [ ] **Write-through**: create() writes DB AND cache; resolve() always hits
- [ ] The difference: ONE extra line in create()

### Step 7 — Thundering herd benchmark
- [ ] Create a URL, spawn 50 threads resolving it simultaneously
- [ ] Lazy: N threads miss cache, N DB reads (the stampede)
- [ ] Write-through: all threads hit cache, 0 DB reads
- [ ] Answer: why is write-through correct for THIS workload? (bimodal access pattern)
- [ ] Answer: when is lazy caching better? (long-tail reads, unpredictable access)

> **Deliverable**: `03_caching.py`

---

## Phase 4: Sharding

### Step 8 — Hash-mod sharding
- [ ] `ShardedURLStore` with N SQLite files as shards
- [ ] `hash(code) % N` routing — verify even distribution
- [ ] Answer: what happens when N changes? (resharding disaster)

### Step 9 — Consistent hashing
- [ ] Build a hash ring with virtual nodes (~30 lines)
- [ ] Add a shard → measure: only ~1/N keys move (vs ~75% with hash-mod)
- [ ] Discuss: does the cache layer need to know about shards? (no — orthogonal concerns)

> **Deliverable**: `04_sharding.py`

---

## Phase 5: CDN Simulation

### Step 10 — Edge node with TTL
- [ ] `EdgeNode`: independent cache per geographic region
- [ ] TTL-based expiry using `time.monotonic()`

### Step 11 — Multi-edge traffic simulation
- [ ] Zipfian distribution: 20% of URLs get 80% of traffic
- [ ] 100K requests across 4 edge nodes
- [ ] Measure: CDN hit rate >90%, origin sees <10%

### Step 12 — Cache invalidation trade-off
- [ ] Delete a URL at origin → edges still serve stale data until TTL
- [ ] Discuss: short TTL vs purge API vs accept staleness
- [ ] For URL shortener: long TTL is safe (redirects are effectively immutable)

> **Deliverable**: `05_cdn_sim.py`

---

## Phase 6: Full Stack + Interview Prep

### Step 13 — Wire all layers
- [ ] CDN edges → write-through cache → consistent-hash shard router → SQLite shards
- [ ] Load test: 50K requests, 99% reads / 1% writes, Zipfian traffic
- [ ] Verify layered filtering: CDN ~95%, cache ~4%, DB <1%

### Step 14 — Back-of-envelope math
- [ ] At 12K RPS: CDN absorbs 11,400, cache 480, DB 120
- [ ] → Single Postgres read replica handles it

### Step 15 — Interview ladder
- [ ] Junior: how does short → long mapping work?
- [ ] Mid: how handle 10K creates/sec? (Snowflake, sharding)
- [ ] Senior: link goes viral, walk through layers (write-through is key)
- [ ] E6: when would you NOT use write-through? (long-tail access patterns)

> **Deliverable**: `06_full_stack.py`

---

## Comparison Cheat Sheet

| Approach | Caching | Herd Resistant | Extra Code |
|----------|---------|----------------|------------|
| No cache | ❌ | ❌ | 0 |
| Lazy (read-aside) | ✅ | ❌ | ~10 lines |
| Write-through | ✅ | ✅ | ~1 line more |
| + CDN edges | ✅✅ | ✅ | ~30 lines |

---

## How to use this doc

1. Go phase by phase, don't skip ahead
2. Every `[ ]` checkbox is something you do — discuss, code, or draw
3. Every **Code it** produces a file in this folder
4. Every **Answer** — say it out loud or write it down before we discuss
5. When stuck → ask me, I'll hint first, then pair-code if needed

**Start with Phase 1, Step 1. Tell me when ready.**
