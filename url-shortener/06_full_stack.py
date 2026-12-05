"""
Phase 6: Full Stack — All Layers Wired Together + Load Test

The complete URL shortener architecture:

  Client
    │
    ▼
  CDN Edge (TTL cache, 4 edge nodes)
    │ miss (~5%)
    ▼
  Write-Through Cache (LRU, in-memory)
    │ miss (<1%)
    ▼
  Shard Router (consistent hashing)
    │
    ├── shard_0.db
    ├── shard_1.db
    ├── shard_2.db
    └── shard_3.db

Each layer filters traffic. Under 12K RPS:
  CDN absorbs ~95%  → 11,400 handled at edge
  Cache absorbs ~4% → 480 handled by LRU
  DB sees <1%       → ~120 actual DB queries

This is why a single Postgres read replica can back a service doing millions of redirects.

Run: python 06_full_stack.py
"""
import time
import random
import threading
import sqlite3
import hashlib
import bisect
import os
import tempfile
import shutil
from collections import OrderedDict

from base62 import encode
from snowflake_gen import SnowflakeGenerator


# ============================================================
# Layer 1: LRU Cache (from Phase 3)
# ============================================================

class LRUCache:
    def __init__(self, capacity=10_000):
        self.capacity = capacity
        self.cache: OrderedDict[str, str] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key in self.cache:
                self.hits += 1
                self.cache.move_to_end(key)
                return self.cache[key]
            self.misses += 1
            return None

    def put(self, key, value):
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
            self.cache[key] = value
            if len(self.cache) > self.capacity:
                self.cache.popitem(last=False)

    def hit_rate(self):
        t = self.hits + self.misses
        return self.hits / t if t else 0.0


# ============================================================
# Layer 2: Consistent Hash Ring (from Phase 4)
# ============================================================

class ConsistentHashRing:
    def __init__(self, num_virtual=150):
        self.num_virtual = num_virtual
        self.ring = []
        self.ring_map = {}

    def add_shard(self, shard_id):
        for i in range(self.num_virtual):
            h = int(hashlib.md5(f"shard-{shard_id}-vnode-{i}".encode()).hexdigest(), 16)
            bisect.insort(self.ring, h)
            self.ring_map[h] = shard_id

    def shard_for(self, key):
        h = int(hashlib.md5(key.encode()).hexdigest(), 16)
        idx = bisect.bisect_right(self.ring, h)
        if idx == len(self.ring):
            idx = 0
        return self.ring_map[self.ring[idx]]


# ============================================================
# Layer 3: Edge Node (from Phase 5)
# ============================================================

class EdgeNode:
    def __init__(self, name, ttl=300.0):
        self.name = name
        self.ttl = ttl
        self.cache = {}
        self.hits = 0
        self.misses = 0
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key in self.cache:
                val, exp = self.cache[key]
                if time.monotonic() < exp:
                    self.hits += 1
                    return val
                del self.cache[key]
            self.misses += 1
            return None

    def put(self, key, value):
        with self.lock:
            self.cache[key] = (value, time.monotonic() + self.ttl)

    def hit_rate(self):
        t = self.hits + self.misses
        return self.hits / t if t else 0.0


# ============================================================
# Full System: All layers composed
# ============================================================

class URLShortenerSystem:
    """Complete URL shortener with CDN → Cache → Sharded DB."""

    def __init__(self, num_shards=4, num_edges=4, cache_capacity=10_000, cdn_ttl=300.0):
        self.id_gen = SnowflakeGenerator(datacenter_id=0, machine_id=1)
        self.db_dir = tempfile.mkdtemp(prefix="fullstack_shards_")

        # Sharded DB layer
        self.ring = ConsistentHashRing()
        self.dbs = {}
        for i in range(num_shards):
            self.ring.add_shard(i)
            path = os.path.join(self.db_dir, f"shard_{i}.db")
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS urls (
                    short_code TEXT PRIMARY KEY,
                    long_url TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
            """)
            conn.commit()
            self.dbs[i] = conn
        self.db_lock = threading.Lock()
        self.db_reads = 0

        # Write-through cache layer
        self.cache = LRUCache(cache_capacity)

        # CDN edge layer
        self.edges = [
            EdgeNode(name, cdn_ttl)
            for name in [f"edge-{r}" for r in
                        ["us-east", "us-west", "eu-west", "ap-south"][:num_edges]]
        ]

    def create(self, long_url: str) -> str:
        """Create short URL: DB write + write-through cache."""
        code = encode(self.id_gen.generate())
        shard = self.ring.shard_for(code)
        with self.db_lock:
            self.dbs[shard].execute(
                "INSERT INTO urls (short_code, long_url, created_at) VALUES (?, ?, ?)",
                (code, long_url, time.time()),
            )
            self.dbs[shard].commit()
        # Write-through: warm the cache immediately
        self.cache.put(code, long_url)
        return code

    def resolve(self, short_code: str, edge_index: int | None = None) -> str | None:
        """Full redirect path: CDN edge → cache → sharded DB."""
        # Layer 1: CDN edge
        if edge_index is None:
            edge_index = random.randint(0, len(self.edges) - 1)
        edge = self.edges[edge_index]
        result = edge.get(short_code)
        if result is not None:
            return result

        # Layer 2: Write-through cache
        result = self.cache.get(short_code)
        if result is not None:
            edge.put(short_code, result)  # Backfill edge
            return result

        # Layer 3: Sharded DB
        shard = self.ring.shard_for(short_code)
        with self.db_lock:
            self.db_reads += 1
            row = self.dbs[shard].execute(
                "SELECT long_url FROM urls WHERE short_code = ?", (short_code,)
            ).fetchone()
        if row:
            self.cache.put(short_code, row[0])
            edge.put(short_code, row[0])
            return row[0]
        return None

    def stats(self):
        edge_hits = sum(e.hits for e in self.edges)
        edge_misses = sum(e.misses for e in self.edges)
        return {
            "cdn_hits": edge_hits,
            "cdn_misses": edge_misses,
            "cdn_hit_rate": edge_hits / (edge_hits + edge_misses) if (edge_hits + edge_misses) else 0,
            "cache_hits": self.cache.hits,
            "cache_misses": self.cache.misses,
            "cache_hit_rate": self.cache.hit_rate(),
            "db_reads": self.db_reads,
        }

    def cleanup(self):
        for conn in self.dbs.values():
            conn.close()
        shutil.rmtree(self.db_dir, ignore_errors=True)


# ==================== DEMO ====================
if __name__ == "__main__":

    random.seed(42)
    NUM_URLS = 500
    NUM_REQUESTS = 50_000  # Simulated redirects
    WRITE_RATIO = 0.01     # 1% writes, 99% reads

    print("=" * 65)
    print("  FULL STACK URL SHORTENER — ALL LAYERS")
    print("=" * 65)

    print("""
  Architecture:
    Client → CDN Edge (4 POPs) → Write-Through Cache → Sharded DB (4 shards)

  Workload:
    {num_urls} URLs, {num_req:,} requests, {wr:.0%} writes / {rd:.0%} reads
    Traffic: Zipfian (hot URLs get most traffic)
""".format(num_urls=NUM_URLS, num_req=NUM_REQUESTS,
           wr=WRITE_RATIO, rd=1-WRITE_RATIO))

    system = URLShortenerSystem(num_shards=4, num_edges=4)

    # --- Seed URLs ---
    codes = []
    for i in range(NUM_URLS):
        code = system.create(f"https://example.com/article/{i}")
        codes.append(code)

    # --- Zipfian traffic ---
    # Quick Zipfian: weight by 1/rank
    weights = [1.0 / (i + 1) ** 1.1 for i in range(NUM_URLS)]
    total_w = sum(weights)
    cum = []
    c = 0.0
    for w in weights:
        c += w / total_w
        cum.append(c)

    print("--- Running load test... ---\n")
    start = time.perf_counter()

    num_writes = 0
    num_reads = 0
    for _ in range(NUM_REQUESTS):
        if random.random() < WRITE_RATIO:
            # Write: create a new URL
            code = system.create(f"https://example.com/new/{random.randint(0, 999999)}")
            codes.append(code)
            num_writes += 1
        else:
            # Read: resolve a random URL (Zipfian-weighted)
            r = random.random()
            lo, hi = 0, len(cum) - 1
            while lo < hi:
                mid = (lo + hi) // 2
                if cum[mid] < r:
                    lo = mid + 1
                else:
                    hi = mid
            system.resolve(codes[lo])
            num_reads += 1

    elapsed = time.perf_counter() - start
    s = system.stats()

    # --- Results ---
    total_resolve = s["cdn_hits"] + s["cdn_misses"]
    cdn_pct = s["cdn_hits"] / total_resolve * 100 if total_resolve else 0
    cache_of_remainder = s["cache_hits"] / s["cdn_misses"] * 100 if s["cdn_misses"] else 0
    db_pct = s["db_reads"] / total_resolve * 100 if total_resolve else 0

    print(f"  Completed {NUM_REQUESTS:,} requests in {elapsed:.2f}s "
          f"({NUM_REQUESTS/elapsed:,.0f} req/s)\n")

    print(f"  {'Layer':<25} {'Handled':>10} {'% of Total':>12}")
    print(f"  {'─' * 48}")
    print(f"  {'CDN Edge (hit)':<25} {s['cdn_hits']:>10,} {cdn_pct:>11.1f}%")
    print(f"  {'Write-Through Cache':<25} {s['cache_hits']:>10,} "
          f"{s['cache_hits']/total_resolve*100 if total_resolve else 0:>11.1f}%")
    print(f"  {'Sharded DB':<25} {s['db_reads']:>10,} {db_pct:>11.1f}%")
    print(f"  {'─' * 48}")
    print(f"  {'Total resolves':<25} {total_resolve:>10,}")
    print(f"  {'Writes':<25} {num_writes:>10,}")

    # --- Back of envelope ---
    print(f"""
  ┌───────────────────────────────────────────────┐
  │  BACK-OF-ENVELOPE: What if this were 12K RPS? │
  ├───────────────────────────────────────────────┤
  │  CDN absorbs {cdn_pct:.0f}%:    ~{12000 * cdn_pct / 100:,.0f} req/s at edge       │
  │  Cache absorbs {s['cache_hits']/total_resolve*100 if total_resolve else 0:.1f}%: ~{12000 * (s['cache_hits']/total_resolve) if total_resolve else 0:,.0f} req/s in memory      │
  │  DB sees {db_pct:.1f}%:     ~{12000 * db_pct / 100:,.0f} req/s actual queries    │
  │                                               │
  │  → Single Postgres replica handles it easily. │
  └───────────────────────────────────────────────┘
""")

    # --- Per-edge breakdown ---
    print("  Per-edge stats:")
    for edge in system.edges:
        total = edge.hits + edge.misses
        print(f"    {edge.name:>12}: {total:>6} reqs | hit rate: {edge.hit_rate():.1%}")

    # --- Interview questions ---
    print(f"""
{'=' * 65}
  INTERVIEW QUESTION LADDER
{'=' * 65}

  Junior: "How does a short URL map to a long URL?"
    → Base62-encode a Snowflake ID, store mapping in DB, SELECT on redirect.

  Mid: "How do you handle 10,000 creates/sec?"
    → Snowflake IDs (no coordination), sharded DB, write-through cache.

  Senior: "A link goes viral. 100K reads/sec. Walk me through the layers."
    → CDN absorbs 95%, write-through cache catches 4%, DB sees <1%.
       Write-through is key: cache is warm from create(), no cold-miss stampede.

  E6 distinguisher: "When would you NOT use write-through?"
    → When reads are long-tail/unpredictable (search engine cache).
       Write-through wastes cache space on keys that are never read.
       It's correct HERE because every short URL WILL be read, usually
       within seconds. The access pattern dictates the caching strategy.
""")

    # --- Self-check ---
    print("=== Self-Check ===\n")
    assert s["cdn_hits"] > 0, "CDN should have hits"
    assert cdn_pct > 85, f"CDN hit rate too low: {cdn_pct:.1f}%"
    print(f"  ✓ CDN hit rate: {cdn_pct:.1f}% (>85%)")

    assert s["cache_hits"] > 0, "Cache should have hits"
    print(f"  ✓ Write-through cache served {s['cache_hits']:,} requests")

    assert s["db_reads"] < total_resolve * 0.05, "DB should see <5% of traffic"
    print(f"  ✓ DB saw only {db_pct:.1f}% of traffic (<5%)")

    assert num_reads + num_writes == NUM_REQUESTS
    print(f"  ✓ All {NUM_REQUESTS:,} requests accounted for")

    system.cleanup()
    print("  ✓ All assertions passed\n")
    print("  Done. The lazy path to a URL shortener that handles millions of redirects. 🎯")
