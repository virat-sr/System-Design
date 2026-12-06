"""
Phase 4: Sharding — Distributing the URL Store

The URLService from Phase 3 used one DB connection.
Now we make the storage layer swappable:

  SingleStore   — one SQLite file (what we had before)
  ShardedStore  — N SQLite files, routed by consistent hashing

URLService doesn't know or care which one it's using.
Redis cache sits ABOVE the store — it doesn't know about shards.

  Endpoint (FastAPI)
     |
  URLService
     |            |
  Redis Cache    Store (SingleStore OR ShardedStore)
                   |
              Shard Router (consistent hashing)
                 / | \ \
              DB0 DB1 DB2 DB3

Switch between them with one line:
  store = SingleStore("urls.db")            # single DB
  store = ShardedStore(num_shards=4)        # sharded

Run server:    uv run uvicorn 04_sharding:app --reload
Run benchmark: uv run python -X utf8 04_sharding.py
Redis must be running: docker compose up -d
"""
import sqlite3
import time
import threading
import hashlib
import bisect
import os
import tempfile
import shutil

import redis
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl

from base62 import encode
from snowflake_gen import SnowflakeGenerator


# ============================================================
# Consistent Hash Ring
# ============================================================

class ConsistentHashRing:
    """Consistent hashing ring with virtual nodes.

    WHY NOT hash % N?
      hash("abc") % 4 = shard 2
      hash("abc") % 5 = shard 3  ← DIFFERENT! ~80% of keys move when N changes.

    HOW THIS WORKS:
      Imagine a circle numbered 0 → 2^128.
      Place each shard at multiple points (virtual nodes) on the circle.
      To find which shard owns a key: hash the key, walk clockwise, first
      shard you hit owns it.

      Adding shard 5 only steals keys from its clockwise neighbor.
      Everyone else keeps their keys. Only ~1/N keys move.

    WHY VIRTUAL NODES?
      4 shards = 4 points on a circle = uneven arcs (one shard might own 60%).
      4 shards × 150 virtual nodes = 600 points = arcs even out (~25% each).
    """

    def __init__(self, num_virtual: int = 150):
        # How many points each shard gets on the circle.
        # More points = smoother distribution, but more memory.
        # 150 is a common production default.
        self.num_virtual = num_virtual

        # The circle, stored as a sorted list of hash positions.
        # Sorted because we need to binary-search for "next point clockwise".
        self.ring: list[int] = []

        # Maps each point on the circle back to which shard owns it.
        # ring position (int) -> shard_id (int)
        self.ring_map: dict[int, int] = {}

    def add_shard(self, shard_id: int):
        """Place this shard at `num_virtual` points around the circle."""
        for i in range(self.num_virtual):
            # Each virtual node gets a unique name → unique hash → unique position.
            # We include BOTH shard_id AND i in the name. If we only hashed
            # shard_id, all 150 virtual nodes would land on the SAME point
            # (same input → same hash). The 'i' makes each one different.
            key_name = f"shard-{shard_id}-vnode-{i}"
            h = int(hashlib.md5(key_name.encode()).hexdigest(), 16)

            # Insert into sorted list. bisect.insort keeps self.ring sorted
            # after every insert — O(log n) to find position, O(n) to shift.
            # We only do this at startup (not per request), so it's fine.
            bisect.insort(self.ring, h)

            # Remember: this point on the circle belongs to shard_id
            self.ring_map[h] = shard_id

    def shard_for(self, key: str) -> int:
        """Given a URL short_code, find which shard stores it.

        Algorithm: "walk clockwise on the circle"
          1. Hash the key to get a position on the circle
          2. Find the first shard-point that is >= that position (clockwise)
          3. That shard owns this key

        This runs on EVERY read and write, so it must be fast.
        bisect gives us O(log n) binary search instead of scanning all 600 points.
        """
        if not self.ring:
            raise RuntimeError("No shards in the ring")

        # Step 1: Hash the key to a position on the circle
        h = int(hashlib.md5(key.encode()).hexdigest(), 16)

        # Step 2: Binary search — find the first ring point AFTER h.
        # bisect_right returns the index where h would be inserted to keep
        # the list sorted. That index points to the next shard clockwise.
        idx = bisect.bisect_right(self.ring, h)

        # Step 3: If h is larger than ALL points on the ring, we've gone
        # past the "end" of the circle. Wrap around to index 0 — that's
        # what makes it a *circle* instead of a line.
        # Physically: the key is between the last shard-point and midnight
        # on the circle, so it belongs to the first shard-point after midnight.
        if idx == len(self.ring):
            idx = 0  # wrap around — the circle has no end

        # Look up which shard_id owns the point we landed on
        return self.ring_map[self.ring[idx]]


# ============================================================
# Store interface — SingleStore and ShardedStore
# ============================================================

SCHEMA = """
    CREATE TABLE IF NOT EXISTS urls (
        short_code   TEXT PRIMARY KEY,
        snowflake_id INTEGER NOT NULL,
        long_url     TEXT NOT NULL,
        created_by   TEXT,
        created_at   REAL NOT NULL,
        expires_at   REAL,
        is_active    INTEGER DEFAULT 1
    )
"""


class SingleStore:
    """One SQLite database. Simple, no sharding.

    This is the "before" — everything in one DB file.
    Works fine until writes exceed what one DB can handle.
    """

    def __init__(self, db_path: str = "urls.db"):
        # check_same_thread=False: SQLite normally only allows the thread
        # that created the connection to use it. We disable that because
        # FastAPI/uvicorn uses multiple threads. Our threading.Lock below
        # handles safety instead.
        self.db = sqlite3.connect(db_path, check_same_thread=False)

        # WAL = Write-Ahead Logging. Allows readers and ONE writer to
        # work simultaneously (readers don't block writer, writer doesn't
        # block readers). Default SQLite mode blocks everything.
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(SCHEMA)
        self.db.commit()

        # This lock protects the SQLite connection from concurrent writes.
        # It's a LOCAL in-process lock (not a distributed lock).
        # Same idea as the Snowflake generator's lock.
        self.lock = threading.Lock()

        # Track how many times we hit the DB (vs Redis cache)
        self.read_count = 0

    def insert(self, short_code: str, snowflake_id: int, long_url: str,
               created_by: str | None, created_at: float, expires_at: float | None):
        with self.lock:
            self.db.execute(
                """INSERT INTO urls (short_code, snowflake_id, long_url, created_by, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (short_code, snowflake_id, long_url, created_by, created_at, expires_at),
            )
            self.db.commit()

    def lookup(self, short_code: str) -> tuple | None:
        """Returns (long_url, is_active, expires_at) or None."""
        with self.lock:
            self.read_count += 1
            return self.db.execute(
                "SELECT long_url, is_active, expires_at FROM urls WHERE short_code = ?",
                (short_code,),
            ).fetchone()

    def deactivate(self, short_code: str) -> bool:
        with self.lock:
            result = self.db.execute(
                "UPDATE urls SET is_active = 0 WHERE short_code = ? AND is_active = 1",
                (short_code,),
            )
            self.db.commit()
            return result.rowcount > 0

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM urls").fetchone()[0]

    def cleanup(self):
        self.db.close()


class ShardedStore:
    """N SQLite databases, routed by consistent hashing.

    This is the "after" — data split across multiple DB files.
    Each shard is an independent SQLite DB that handles a subset of keys.

    In production these would be separate Postgres/MySQL servers on
    different machines. We use SQLite files to simulate the concept
    without needing multiple DB servers.

    KEY DESIGN: ShardedStore has the SAME methods as SingleStore
    (insert, lookup, deactivate, count, cleanup). URLService calls
    them identically — it doesn't know or care if data is in 1 DB
    or 4. That's the swappability.
    """

    def __init__(self, num_shards: int = 4, db_dir: str | None = None):
        self.num_shards = num_shards
        # Each shard gets its own .db file in a temp directory
        self.db_dir = db_dir or tempfile.mkdtemp(prefix="url_shards_")
        self.lock = threading.Lock()
        self.read_count = 0

        # Build the consistent hash ring and register all shards.
        # After this, ring.shard_for("any_key") returns 0, 1, 2, or 3.
        self.ring = ConsistentHashRing()
        for i in range(num_shards):
            self.ring.add_shard(i)

        # Create one SQLite database per shard.
        # In production: each of these is a separate DB server.
        self.dbs: dict[int, sqlite3.Connection] = {}
        for i in range(num_shards):
            path = os.path.join(self.db_dir, f"shard_{i}.db")
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(SCHEMA)
            conn.commit()
            self.dbs[i] = conn

    def _get_shard(self, short_code: str) -> sqlite3.Connection:
        """Route a key to its shard. This is the ONLY place sharding logic lives.

        Every read and write calls this first:
          short_code → hash ring → shard_id → database connection

        The caller never picks a shard — the ring decides deterministically.
        Same key always maps to the same shard (unless shards are added/removed).
        """
        shard_id = self.ring.shard_for(short_code)
        return self.dbs[shard_id]

    def insert(self, short_code: str, snowflake_id: int, long_url: str,
               created_by: str | None, created_at: float, expires_at: float | None):
        # Step 1: Ask the ring which shard owns this short_code
        db = self._get_shard(short_code)
        # Step 2: Write to ONLY that shard (not all of them)
        with self.lock:
            db.execute(
                """INSERT INTO urls (short_code, snowflake_id, long_url, created_by, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (short_code, snowflake_id, long_url, created_by, created_at, expires_at),
            )
            db.commit()

    def lookup(self, short_code: str) -> tuple | None:
        # Same key → same hash → same shard → finds the data.
        # If we routed to a DIFFERENT shard, the data wouldn't be there.
        # That's why consistent hashing matters for resharding — it
        # minimizes how many keys end up on the "wrong" shard.
        db = self._get_shard(short_code)
        with self.lock:
            self.read_count += 1
            return db.execute(
                "SELECT long_url, is_active, expires_at FROM urls WHERE short_code = ?",
                (short_code,),
            ).fetchone()

    def deactivate(self, short_code: str) -> bool:
        db = self._get_shard(short_code)
        with self.lock:
            result = db.execute(
                "UPDATE urls SET is_active = 0 WHERE short_code = ? AND is_active = 1",
                (short_code,),
            )
            db.commit()
            return result.rowcount > 0

    def distribution(self) -> dict[int, int]:
        """Count of URLs per shard — used to check if distribution is even."""
        return {
            i: conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0]
            for i, conn in self.dbs.items()
        }

    def count(self) -> int:
        # Total = sum across ALL shards. No single shard has the full count.
        return sum(self.distribution().values())

    def cleanup(self):
        for conn in self.dbs.values():
            conn.close()
        shutil.rmtree(self.db_dir, ignore_errors=True)


# ============================================================
# URLService — same as Phase 3, but takes a Store
# ============================================================

CACHE_TTL = 3600  # 1 hour — default time a URL stays in Redis

class URLService:
    """The business logic layer. Owns cache + storage.

    THIS CLASS DOES NOT KNOW ABOUT SHARDING.
    It calls self.store.insert() and self.store.lookup().
    Whether that store is SingleStore (1 DB) or ShardedStore (4 DBs)
    is invisible here. That's the whole point of the swappable design.

    Request flow:
      create:   generate ID → store.insert() → redis.set()
      resolve:  redis.get() → (miss?) → store.lookup() → redis.set()
      deactivate: store.deactivate() → redis.delete()
    """

    def __init__(self, store, redis_client: redis.Redis):
        # 'store' can be SingleStore or ShardedStore — same interface
        self.store = store
        self.redis = redis_client
        self.id_gen = SnowflakeGenerator(datacenter_id=0, machine_id=1)

    def create(self, long_url: str, created_by: str | None = None,
               expires_in: int | None = None) -> str:
        # 1. Generate a globally unique ID (Snowflake — from Phase 2)
        snowflake_id = self.id_gen.generate()
        # 2. Encode it as a short string (base62 — from Phase 1)
        short_code = encode(snowflake_id)
        now = time.time()
        expires_at = now + expires_in if expires_in else None

        # 3. Persist to database.
        #    If store is ShardedStore, this internally does:
        #      short_code → hash ring → shard_id → write to that shard's DB
        #    If store is SingleStore, it just writes to the one DB.
        #    WE DON'T CARE WHICH. Same method call either way.
        self.store.insert(short_code, snowflake_id, long_url, created_by, now, expires_at)

        # 4. Write-through cache: put in Redis immediately so the first
        #    resolve() hits cache, not DB. (Learned in Phase 3)
        ttl = expires_in if expires_in else CACHE_TTL
        self.redis.set(short_code, long_url, ex=ttl)

        return short_code

    def resolve(self, short_code: str) -> str | None:
        # LAYER 1: Check Redis first (sub-millisecond, in-memory)
        cached = self.redis.get(short_code)
        if cached is not None:
            return cached.decode()

        # LAYER 2: Cache miss — go to database.
        # If ShardedStore: routes to the correct shard automatically.
        # Redis doesn't know about shards. It just caches key→value.
        row = self.store.lookup(short_code)
        if not row:
            return None

        long_url, is_active, expires_at = row
        if not is_active:
            return None
        if expires_at and time.time() > expires_at:
            return None

        # Backfill: put it in Redis so next request is a cache hit
        self.redis.set(short_code, long_url, ex=CACHE_TTL)
        return long_url

    def deactivate(self, short_code: str) -> bool:
        # Delete from DB and cache. Order matters:
        # DB first (source of truth), then cache (derived).
        result = self.store.deactivate(short_code)
        self.redis.delete(short_code)
        return result


# ============================================================
# FastAPI app — switch store with one line
# ============================================================

# --- SWITCH HERE ---
# store = SingleStore("urls.db")            # single DB
store = ShardedStore(num_shards=4)           # sharded (4 SQLite files)
# -------------------

redis_client = redis.Redis(host="localhost", port=6379, db=0)
service = URLService(store, redis_client)

app = FastAPI(title="URL Shortener (sharded)", version="0.3.0")


class ShortenRequest(BaseModel):
    url: HttpUrl
    created_by: str | None = None
    expires_in_seconds: int | None = None

class ShortenResponse(BaseModel):
    short_code: str
    short_url: str
    long_url: str


@app.post("/shorten", response_model=ShortenResponse)
def shorten(req: ShortenRequest):
    short_code = service.create(
        str(req.url), req.created_by, req.expires_in_seconds
    )
    return ShortenResponse(
        short_code=short_code,
        short_url=f"http://localhost:8000/{short_code}",
        long_url=str(req.url),
    )


@app.get("/{code}")
def resolve(code: str):
    long_url = service.resolve(code)
    if not long_url:
        raise HTTPException(status_code=404, detail="Short URL not found")
    return RedirectResponse(url=long_url, status_code=302)


@app.delete("/{code}")
def deactivate(code: str):
    if not service.deactivate(code):
        raise HTTPException(status_code=404, detail="Not found or already inactive")
    return {"status": "deactivated", "short_code": code}


@app.get("/stats/cache")
def cache_stats():
    info = redis_client.info("memory")
    result = {
        "cache_hits": int(redis_client.info("stats")["keyspace_hits"]),
        "cache_misses": int(redis_client.info("stats")["keyspace_misses"]),
        "redis_memory": info["used_memory_human"],
        "redis_keys": redis_client.dbsize(),
        "store_type": type(store).__name__,
        "db_reads": store.read_count,
    }
    if isinstance(store, ShardedStore):
        result["shard_distribution"] = store.distribution()
    return result


# ==================== DEMO ====================
# Run with: uv run python -X utf8 04_sharding.py
# This benchmarks SingleStore vs ShardedStore and proves consistent
# hashing moves fewer keys than hash-mod when adding a shard.

if __name__ == "__main__":

    redis_client.flushdb()  # Start clean

    NUM_URLS = 2_000
    NUM_SHARDS = 4

    print("=" * 60)
    print("  SHARDING DEMO: SingleStore vs ShardedStore")
    print("=" * 60)

    # ---- PART 1: Benchmark SingleStore (baseline) ----
    # All 2000 URLs go into ONE SQLite file. This is the bottleneck we're solving.
    print(f"\n--- SingleStore: {NUM_URLS:,} URLs ---\n")
    single = SingleStore("test_single.db")
    single_svc = URLService(single, redis_client)
    redis_client.flushdb()

    start = time.perf_counter()
    codes = []
    for i in range(NUM_URLS):
        code = single_svc.create(f"https://example.com/page/{i}")
        codes.append(code)
    single_time = time.perf_counter() - start

    print(f"  Created {NUM_URLS:,} URLs in {single_time*1000:.0f}ms")
    print(f"  Store type: {type(single).__name__}")

    # Resolve all — flush Redis first so EVERY resolve hits the DB
    start = time.perf_counter()
    redis_client.flushdb()
    for code in codes:
        single_svc.resolve(code)
    single_resolve = time.perf_counter() - start
    print(f"  Resolved {NUM_URLS:,} in {single_resolve*1000:.0f}ms (all DB reads, cache flushed)")

    single.cleanup()
    os.remove("test_single.db")

    # ---- PART 2: Benchmark ShardedStore ----
    # Same 2000 URLs, but split across 4 SQLite files via consistent hashing.
    # In production: 4 separate DB servers, each handling ~500 URLs.
    print(f"\n--- ShardedStore: {NUM_URLS:,} URLs across {NUM_SHARDS} shards ---\n")
    sharded = ShardedStore(num_shards=NUM_SHARDS)
    shard_svc = URLService(sharded, redis_client)
    redis_client.flushdb()

    start = time.perf_counter()
    codes = []
    for i in range(NUM_URLS):
        code = shard_svc.create(f"https://example.com/page/{i}")
        codes.append(code)
    shard_time = time.perf_counter() - start

    print(f"  Created {NUM_URLS:,} URLs in {shard_time*1000:.0f}ms")
    print(f"  Store type: {type(sharded).__name__}")

    # Show how evenly URLs are distributed across shards.
    # With 150 virtual nodes, each shard should get ~25% (±a few %).
    # Without virtual nodes, one shard might get 60% — hotspot.
    dist = sharded.distribution()
    expected = NUM_URLS // NUM_SHARDS
    for shard_id, count in sorted(dist.items()):
        bar = "#" * (count * 40 // max(dist.values()))
        deviation = abs(count - expected) / expected * 100
        print(f"  Shard {shard_id}: {count:>5} URLs  {bar}  (+/-{deviation:.1f}%)")

    # Resolve all
    start = time.perf_counter()
    redis_client.flushdb()
    for code in codes:
        shard_svc.resolve(code)
    shard_resolve = time.perf_counter() - start
    print(f"\n  Resolved {NUM_URLS:,} in {shard_resolve*1000:.0f}ms (all DB reads, cache flushed)")

    # ---- PART 3: Resharding — the whole reason consistent hashing exists ----
    # Scenario: you have 4 shards and need to add a 5th (traffic grew).
    # Question: how many existing URLs now map to a DIFFERENT shard?
    #
    # With hash % N:  hash("abc") % 4 ≠ hash("abc") % 5 for ~80% of keys.
    #   Those 80% are now on the "wrong" shard → cache miss storm → DB overload.
    #
    # With consistent hashing: only ~1/N (~20%) of keys move.
    #   The new shard only "steals" from its clockwise neighbor.
    print(f"\n--- Resharding: {NUM_SHARDS} -> {NUM_SHARDS + 1} shards ---\n")

    # Simulate: build two rings (before and after adding shard 4)
    ring_before = ConsistentHashRing()
    for i in range(NUM_SHARDS):
        ring_before.add_shard(i)

    ring_after = ConsistentHashRing()
    for i in range(NUM_SHARDS + 1):
        ring_after.add_shard(i)

    # Count how many keys changed shard assignment
    moved = sum(1 for c in codes if ring_before.shard_for(c) != ring_after.shard_for(c))
    print(f"  Consistent hashing: {moved:,}/{NUM_URLS:,} keys moved ({moved/NUM_URLS:.1%})")
    print(f"  Theoretical (1/N):  ~{NUM_URLS/(NUM_SHARDS+1):.0f} ({1/(NUM_SHARDS+1):.1%})")

    # Compare: naive hash-mod moves WAY more keys
    moved_mod = sum(
        1 for c in codes
        if int(hashlib.md5(c.encode()).hexdigest(), 16) % NUM_SHARDS !=
           int(hashlib.md5(c.encode()).hexdigest(), 16) % (NUM_SHARDS + 1)
    )
    print(f"  Hash-mod:           {moved_mod:,}/{NUM_URLS:,} keys moved ({moved_mod/NUM_URLS:.1%})")

    # --- Swappability proof ---
    print(f"""
{'=' * 60}
  SWAPPABILITY: One-line switch
{'=' * 60}

  store = SingleStore("urls.db")       # <- single DB
  store = ShardedStore(num_shards=4)   # <- sharded

  URLService, Redis cache, FastAPI endpoints: ZERO changes.
  Cache doesn't know about shards. Endpoints don't know about storage.
""")

    # --- Self-check ---
    print("=== Self-Check ===\n")
    for shard_id, count in dist.items():
        assert abs(count - expected) / expected < 0.20, f"Shard {shard_id} too skewed"
    print(f"  Pass: Distribution within +/-20% per shard")
    assert moved < moved_mod, "Consistent hashing should move fewer keys"
    print(f"  Pass: Consistent hashing moved fewer keys ({moved} < {moved_mod})")
    assert sharded.count() == NUM_URLS, "Total count should match"
    print(f"  Pass: Total URLs across shards = {NUM_URLS:,}")
    print("  All assertions passed")

    sharded.cleanup()
    redis_client.flushdb()
