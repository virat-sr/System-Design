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
