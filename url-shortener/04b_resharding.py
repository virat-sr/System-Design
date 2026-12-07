"""
04b_resharding.py — Strategy 1: Migrate-Then-Switch (Production Resharding)

THE SCENARIO:
  You have 4 database shards holding 2,000 URLs.
  Traffic grew. You need to add a 5th shard.
  Problem: ~20% of keys now map to the new shard, but their data
  is still on the old shard. How do you migrate without downtime?

THE STRATEGY (what production systems like DynamoDB, Vitess, Cassandra do):

  Phase 1: PREPARE   — spin up new shard, build new ring, DON'T activate yet
  Phase 2: MIGRATE   — copy moved keys from old shard → new shard
  Phase 3: SWITCH    — atomically flip routing to new ring
  Phase 4: CLEANUP   — delete stale copies from old shards

  During all 4 phases, the system keeps serving traffic. Zero downtime.

WHY NOT THE OTHER STRATEGIES?

  Strategy 2 (double-read): 20% of requests hit TWO databases.
    You're adding a shard because you're overloaded — double-reads make it worse.

  Strategy 3 (let Redis hide it): Not a strategy. Cache expires, users get 404s.

Run:  uv run python -X utf8 04b_resharding.py
No Redis needed — this demo is purely about the data/sharding layer.
"""

import importlib
import sqlite3
import os
import tempfile
import time
import shutil

# Import ConsistentHashRing and SCHEMA from our sharding module.
# We use importlib because "04_sharding" starts with a digit (not a valid
# Python identifier for `import`). This runs 04_sharding.py's module-level
# code (creates a FastAPI app, temp SQLite files) — harmless side effects.
_sharding = importlib.import_module("04_sharding")
ConsistentHashRing = _sharding.ConsistentHashRing
SCHEMA = _sharding.SCHEMA


# ============================================================
# Helper: a minimal sharded store we can reshard
# ============================================================
# We don't use ShardedStore from 04_sharding because it doesn't
# support adding shards after creation. This version exposes the
# internals so we can demo each resharding step clearly.

class ReshardableStore:
    """A sharded SQLite store that supports live resharding.

    Unlike ShardedStore (which is fixed at init), this one lets you:
      1. Add a new shard database
      2. Swap in a new hash ring
      3. Migrate rows between shards

    In production, each "shard" is a separate DB server (Postgres, MySQL).
    Here, each shard is a SQLite file — same concept, runs on your laptop.
    """

    def __init__(self, num_shards: int, db_dir: str | None = None):
        self.db_dir = db_dir or tempfile.mkdtemp(prefix="reshard_demo_")

        # Build the initial ring (e.g., 4 shards)
        self.ring = ConsistentHashRing()
        for i in range(num_shards):
            self.ring.add_shard(i)

        # Create one SQLite file per shard
        self.dbs: dict[int, sqlite3.Connection] = {}
        for i in range(num_shards):
            self._create_shard_db(i)

    def _create_shard_db(self, shard_id: int) -> sqlite3.Connection:
        """Create a new shard database file and register it."""
        path = os.path.join(self.db_dir, f"shard_{shard_id}.db")
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(SCHEMA)
        conn.commit()
        self.dbs[shard_id] = conn
        return conn

    def insert(self, short_code: str, long_url: str):
        """Route a key to its shard and insert."""
        shard_id = self.ring.shard_for(short_code)
        self.dbs[shard_id].execute(
            "INSERT INTO urls (short_code, snowflake_id, long_url, created_at) VALUES (?, ?, ?, ?)",
            (short_code, 0, long_url, time.time()),
        )
        self.dbs[shard_id].commit()

    def lookup(self, short_code: str) -> str | None:
        """Route a key to its shard and look it up."""
        shard_id = self.ring.shard_for(short_code)
        row = self.dbs[shard_id].execute(
            "SELECT long_url FROM urls WHERE short_code = ?",
            (short_code,),
        ).fetchone()
        return row[0] if row else None

    def all_rows_in_shard(self, shard_id: int) -> list[tuple[str, str]]:
        """Scan every row in a shard. Returns [(short_code, long_url), ...]

        In production this would be a background scan — paginated, rate-limited,
        so it doesn't overload the shard. Here we just SELECT * since it's SQLite.
        """
        return self.dbs[shard_id].execute(
            "SELECT short_code, long_url FROM urls"
        ).fetchall()

    def distribution(self) -> dict[int, int]:
        """Row count per shard."""
        return {
            sid: conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0]
            for sid, conn in self.dbs.items()
        }

    def cleanup(self):
        for conn in self.dbs.values():
            conn.close()
        shutil.rmtree(self.db_dir, ignore_errors=True)
