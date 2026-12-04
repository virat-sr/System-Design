"""
Phase 3: Write-Through Cache with Redis

Two flows:
  CREATE (write-through):
    1. Generate Snowflake ID → base62 encode
    2. Write to DB (source of truth)
    3. SET in Redis with TTL (cache is warm immediately)

  RESOLVE (read path):
    1. GET from Redis → hit? return immediately
    2. Cache miss → SELECT from DB
    3. Backfill Redis (SET with TTL) so next read hits cache
    4. Return long URL

The E5/E6 signal:
  Step 3 in CREATE is what prevents the thundering herd.
  Without it, the first N readers after creation ALL miss cache and hit DB.
  With it, cache is warm from the moment create() returns.

Run server:   uv run uvicorn 03_caching:app --reload
Run benchmark: uv run python -X utf8 03_caching.py
Redis must be running: docker compose up -d
"""
import sqlite3
import time
import threading

import redis
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl

from base62 import encode
from snowflake_gen import SnowflakeGenerator


# ============================================================
# URL Service — owns DB + Redis, endpoints stay thin
# ============================================================

CACHE_TTL = 3600  # 1 hour in seconds

class URLService:
    def __init__(self, db: sqlite3.Connection, redis_client: redis.Redis):
        self.db = db
        self.redis = redis_client
        self.id_gen = SnowflakeGenerator(datacenter_id=0, machine_id=1)
        self.db_lock = threading.Lock()
        # Counters for benchmarking
        self.db_reads = 0
        self.cache_hits = 0
        self.cache_misses = 0

    def create(self, long_url: str, created_by: str | None = None,
               expires_in: int | None = None) -> str:
        """Write-through: DB first, then Redis."""
        snowflake_id = self.id_gen.generate()
        short_code = encode(snowflake_id)
        now = time.time()
        expires_at = now + expires_in if expires_in else None

        with self.db_lock:
            self.db.execute(
                """INSERT INTO urls (short_code, snowflake_id, long_url, created_by, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (short_code, snowflake_id, long_url, created_by, now, expires_at),
            )
            self.db.commit()

        # Write-through: warm the cache immediately
        # This one line is the E5/E6 differentiator
        ttl = expires_in if expires_in else CACHE_TTL
        self.redis.set(short_code, long_url, ex=ttl)

        return short_code

    def resolve(self, short_code: str) -> str | None:
        """Redis first, then DB. Backfill on miss."""
        # Step 1: Check Redis
        cached = self.redis.get(short_code)
        if cached is not None:
            self.cache_hits += 1
            return cached.decode()  # redis returns bytes

        # Step 2: Cache miss — read from DB
        self.cache_misses += 1
        with self.db_lock:
            self.db_reads += 1
            row = self.db.execute(
                "SELECT long_url, is_active, expires_at FROM urls WHERE short_code = ?",
                (short_code,),
            ).fetchone()

        if not row:
            return None

        long_url, is_active, expires_at = row

        if not is_active:
            return None

        if expires_at and time.time() > expires_at:
            return None

        # Step 3: Backfill Redis so next read hits cache
        self.redis.set(short_code, long_url, ex=CACHE_TTL)

        return long_url

    def deactivate(self, short_code: str) -> bool:
        """Soft-delete: DB + invalidate cache."""
        with self.db_lock:
            result = self.db.execute(
                "UPDATE urls SET is_active = 0 WHERE short_code = ? AND is_active = 1",
                (short_code,),
            )
            self.db.commit()

        # Remove from cache so stale data isn't served
        self.redis.delete(short_code)

        return result.rowcount > 0

    def reset_stats(self):
        self.db_reads = 0
        self.cache_hits = 0
        self.cache_misses = 0


# ============================================================
# Database setup
# ============================================================

def init_db(path: str = "urls.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS urls (
            short_code   TEXT PRIMARY KEY,
            snowflake_id INTEGER NOT NULL,
            long_url     TEXT NOT NULL,
            created_by   TEXT,
            created_at   REAL NOT NULL,
            expires_at   REAL,
            is_active    INTEGER DEFAULT 1
        )
    """)
    conn.commit()
    return conn


# ============================================================
# FastAPI app — thin endpoints, service does the work
# ============================================================

db = init_db()
redis_client = redis.Redis(host="localhost", port=6379, db=0)
service = URLService(db, redis_client)

app = FastAPI(title="URL Shortener (with Redis cache)", version="0.2.0")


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
    """Check cache performance — useful during benchmarking."""
    info = redis_client.info("memory")
    return {
        "cache_hits": service.cache_hits,
        "cache_misses": service.cache_misses,
        "db_reads": service.db_reads,
        "hit_rate": f"{service.cache_hits / max(1, service.cache_hits + service.cache_misses):.1%}",
        "redis_memory_used": info["used_memory_human"],
        "redis_keys": redis_client.dbsize(),
    }


# ==================== THUNDERING HERD BENCHMARK ====================
if __name__ == "__main__":
    import os

    print("=" * 60)
    print("  THUNDERING HERD BENCHMARK: Lazy vs Write-Through")
    print("  Using REAL Redis (not a dict)")
    print("=" * 60)

    # Setup: separate test DB, flush Redis
    test_db = init_db("test_cache.db")
    redis_client.flushdb()

    NUM_THREADS = 50

    # ---- LAZY MODE ----
    # Simulate lazy by creating WITHOUT writing to Redis
    print(f"\n--- Lazy Cache (read-aside) --- {NUM_THREADS} concurrent readers ---\n")

    lazy_service = URLService(test_db, redis_client)
    # Create a URL but skip the Redis SET (simulating lazy)
    sid = lazy_service.id_gen.generate()
    code_lazy = encode(sid)
    with lazy_service.db_lock:
        test_db.execute(
            "INSERT INTO urls (short_code, snowflake_id, long_url, created_at) VALUES (?, ?, ?, ?)",
            (code_lazy, sid, "https://example.com/viral-lazy", time.time()),
        )
        test_db.commit()
    # Cache is COLD — no Redis SET

    barrier = threading.Barrier(NUM_THREADS)
    results_lazy = []
    lock = threading.Lock()

    def lazy_worker():
        barrier.wait()
        result = lazy_service.resolve(code_lazy)
        with lock:
            results_lazy.append(result)

    threads = [threading.Thread(target=lazy_worker) for _ in range(NUM_THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print(f"  Threads:      {NUM_THREADS}")
    print(f"  DB reads:     {lazy_service.db_reads}")
    print(f"  Cache hits:   {lazy_service.cache_hits}")
    print(f"  Cache misses: {lazy_service.cache_misses}")
    print(f"  All resolved: {all(r is not None for r in results_lazy)}")

    lazy_db_reads = lazy_service.db_reads

    # ---- WRITE-THROUGH MODE ----
    print(f"\n--- Write-Through Cache --- {NUM_THREADS} concurrent readers ---\n")

    redis_client.flushdb()
    wt_service = URLService(test_db, redis_client)
    # Create using the service — this writes to DB AND Redis
    code_wt = wt_service.create("https://example.com/viral-writethrough")
    wt_service.reset_stats()  # reset counters after create

    barrier = threading.Barrier(NUM_THREADS)
    results_wt = []

    def wt_worker():
        barrier.wait()
        result = wt_service.resolve(code_wt)
        with lock:
            results_wt.append(result)

    threads = [threading.Thread(target=wt_worker) for _ in range(NUM_THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print(f"  Threads:      {NUM_THREADS}")
    print(f"  DB reads:     {wt_service.db_reads}")
    print(f"  Cache hits:   {wt_service.cache_hits}")
    print(f"  Cache misses: {wt_service.cache_misses}")
    print(f"  All resolved: {all(r is not None for r in results_wt)}")

    wt_db_reads = wt_service.db_reads

    # ---- COMPARISON ----
    print(f"""
{'=' * 60}
  COMPARISON
{'=' * 60}

  Metric                      Lazy    Write-Through
  ------------------------------------------------
  DB reads                  {lazy_db_reads:>6}    {wt_db_reads:>6}
  Cache hits                {lazy_service.cache_hits:>6}    {wt_service.cache_hits:>6}
  Cache misses              {lazy_service.cache_misses:>6}    {wt_service.cache_misses:>6}

  The difference: ONE redis.set() call in create().
  Lazy: {lazy_db_reads} threads hit the DB (thundering herd).
  Write-through: {wt_db_reads} threads hit the DB (cache was warm).
""")

    # ---- REDIS PROOF ----
    print("--- Redis Proof ---\n")
    # Show the key is actually in Redis
    cached_value = redis_client.get(code_wt)
    ttl_remaining = redis_client.ttl(code_wt)
    print(f"  Key in Redis: {code_wt}")
    print(f"  Value: {cached_value.decode() if cached_value else 'MISSING'}")
    print(f"  TTL remaining: {ttl_remaining}s")
    info = redis_client.info("memory")
    print(f"  Redis memory: {info['used_memory_human']}")
    print(f"  Redis keys: {redis_client.dbsize()}")

    # ---- SELF-CHECK ----
    print("\n=== Self-Check ===\n")
    assert wt_db_reads == 0, f"Write-through had {wt_db_reads} DB reads, expected 0"
    print(f"  Pass: Write-through: 0 DB reads under {NUM_THREADS}-thread herd")
    assert lazy_db_reads >= 1, "Lazy should have at least 1 DB read"
    print(f"  Pass: Lazy: {lazy_db_reads} DB reads under {NUM_THREADS}-thread herd")
    assert all(r is not None for r in results_wt), "All write-through resolves should succeed"
    print(f"  Pass: All {NUM_THREADS} threads resolved successfully")
    assert cached_value is not None, "Write-through key should be in Redis"
    print(f"  Pass: Key verified in Redis with TTL={ttl_remaining}s")
    print("  All assertions passed")

    # Cleanup
    test_db.close()
    os.remove("test_cache.db")
    redis_client.flushdb()
