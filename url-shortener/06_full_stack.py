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
