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
