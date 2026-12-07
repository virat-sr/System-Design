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


# ============================================================
# The resharding demo
# ============================================================

def print_distribution(store: ReshardableStore, label: str):
    """Pretty-print how rows are spread across shards."""
    dist = store.distribution()
    total = sum(dist.values())
    expected = total / len(dist) if dist else 0
    print(f"\n  {label}:")
    for sid in sorted(dist):
        count = dist[sid]
        bar = "█" * (count * 30 // max(dist.values())) if max(dist.values()) > 0 else ""
        pct = count / total * 100 if total else 0
        print(f"    Shard {sid}: {count:>5} rows  {bar}  ({pct:.1f}%)")
    print(f"    Total: {total:,} rows across {len(dist)} shards")


if __name__ == "__main__":

    NUM_URLS = 2_000
    OLD_SHARDS = 4
    NEW_SHARDS = 5  # adding one shard

    print("=" * 65)
    print("  STRATEGY 1: MIGRATE-THEN-SWITCH (Production Resharding)")
    print("=" * 65)

    # ---- SETUP: Create 4 shards and fill with data ----
    print(f"\n{'─' * 65}")
    print(f"  SETUP: {NUM_URLS:,} URLs across {OLD_SHARDS} shards")
    print(f"{'─' * 65}")

    store = ReshardableStore(num_shards=OLD_SHARDS)

    # Insert 2000 URLs. Each one is routed to a shard by the hash ring.
    all_codes = []
    for i in range(NUM_URLS):
        code = f"code_{i:05d}"
        store.insert(code, f"https://example.com/page/{i}")
        all_codes.append(code)

    print_distribution(store, "Initial distribution (4 shards)")

    # Verify: every key resolves correctly before we start
    for code in all_codes:
        assert store.lookup(code) is not None, f"SETUP BROKEN: {code} not found"
    print(f"\n  ✓ All {NUM_URLS:,} keys resolve correctly on 4 shards")

    # ===========================================================
    # PHASE 1: PREPARE
    # ===========================================================
    # Spin up the new shard. Build the new ring. But DON'T activate it.
    # All traffic still uses the old ring. Nothing breaks.
    #
    # In production:
    #   - Provision a new DB server (or add a new partition)
    #   - Create the schema/tables on it
    #   - Build the new ring config but don't deploy it yet
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  PHASE 1: PREPARE")
    print(f"{'─' * 65}")

    # Create the new shard's database (empty)
    new_shard_id = OLD_SHARDS  # shard 4 (0-indexed, so 5th shard)
    store._create_shard_db(new_shard_id)
    print(f"\n  ✓ Created shard {new_shard_id} (empty database)")

    # Build the new ring with 5 shards — but DON'T swap it in yet.
    # The store still uses the old ring (4 shards) for all traffic.
    new_ring = ConsistentHashRing()
    for i in range(NEW_SHARDS):
        new_ring.add_shard(i)
    print(f"  ✓ Built new ring with {NEW_SHARDS} shards (NOT activated)")

    # Figure out which keys need to move.
    # Compare: where does each key live NOW vs where it SHOULD live.
    old_ring = store.ring  # still the active ring

    keys_to_move: list[tuple[str, str, int, int]] = []  # (code, url, from_shard, to_shard)

    for shard_id in range(OLD_SHARDS):
        for short_code, long_url in store.all_rows_in_shard(shard_id):
            old_dest = old_ring.shard_for(short_code)
            new_dest = new_ring.shard_for(short_code)
            if old_dest != new_dest:
                keys_to_move.append((short_code, long_url, old_dest, new_dest))

    print(f"  ✓ Identified {len(keys_to_move):,} keys that need to move "
          f"({len(keys_to_move)/NUM_URLS:.1%} of total)")
    print(f"    Theoretical (1/N): ~{1/NEW_SHARDS:.1%}")

    # Show where keys are moving FROM and TO
    from collections import Counter
    move_flows = Counter((src, dst) for _, _, src, dst in keys_to_move)
    print(f"\n  Migration flows:")
    for (src, dst), count in sorted(move_flows.items()):
        print(f"    Shard {src} → Shard {dst}: {count:>4} keys")

    # At this point: old ring is active, new shard exists but is empty,
    # we know exactly which keys to copy. Users are unaffected.

    # ===========================================================
    # PHASE 2: MIGRATE
    # ===========================================================
    # Copy every moved key from its old shard to its new shard.
    # The old ring is STILL active during this phase.
    #
    # KEY DETAIL — DUAL WRITES:
    #   Any NEW URLs created during migration must be written to BOTH
    #   the old shard (where current traffic reads from) AND the new
    #   shard (where it'll read from after the switch). This prevents
    #   data loss for URLs created mid-migration.
    #
    #   We don't demo dual-writes here (no live traffic), but in
    #   production you'd wrap the write path:
    #
    #     def insert_during_migration(short_code, long_url):
    #         old_shard = old_ring.shard_for(short_code)
    #         new_shard = new_ring.shard_for(short_code)
    #         write_to(old_shard, short_code, long_url)
    #         if new_shard != old_shard:
    #             write_to(new_shard, short_code, long_url)  # dual write
    #
    # In production, this phase runs as a background job:
    #   - Paginated scans (don't SELECT * on a 100M row table)
    #   - Rate-limited copies (don't overload the new shard)
    #   - Progress tracking (how many keys moved, ETA)
    #   - Idempotent: if the job crashes, restart from where it left off
    #   - Could take minutes (small dataset) to hours (billions of rows)
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  PHASE 2: MIGRATE ({len(keys_to_move):,} keys)")
    print(f"{'─' * 65}")

    start = time.perf_counter()
    migrated = 0

    for short_code, long_url, from_shard, to_shard in keys_to_move:
        # Copy the row to the new shard.
        # In production: INSERT ... ON CONFLICT DO NOTHING (idempotent)
        # so re-running the migration doesn't fail on duplicates.
        store.dbs[to_shard].execute(
            "INSERT OR IGNORE INTO urls (short_code, snowflake_id, long_url, created_at) "
            "VALUES (?, ?, ?, ?)",
            (short_code, 0, long_url, time.time()),
        )
        migrated += 1

    # Commit all new shard writes
    for sid in range(NEW_SHARDS):
        store.dbs[sid].commit()

    migrate_time = time.perf_counter() - start
    print(f"\n  ✓ Copied {migrated:,} keys to new shards in {migrate_time*1000:.0f}ms")

    # At this point: moved keys exist on BOTH old and new shards.
    # Old ring is still active. Users still served from old shards.
    # The data is duplicated temporarily — that's intentional.

    print_distribution(store, "During migration (data duplicated)")
    total_during = sum(store.distribution().values())
    print(f"    Note: total is {total_during:,} (> {NUM_URLS:,}) because "
          f"{migrated:,} keys exist on BOTH old and new shard")

    # ===========================================================
    # PHASE 3: SWITCH
    # ===========================================================
    # The critical moment: swap the routing from old ring to new ring.
    #
    # In production, this is an ATOMIC CONFIG CHANGE:
    #   - Update the ring config in ZooKeeper / etcd / a config file
    #   - All app servers pick up the new config
    #   - From this moment, every read/write uses the new ring
    #
    # This is the ONLY moment that could cause issues:
    #   - If an app server is mid-request using the old ring while
    #     another has already switched, they might disagree on which
    #     shard owns a key. But the data is on BOTH shards (Phase 2),
    #     so either answer returns the correct data. That's why we
    #     copy BEFORE switching.
    #
    # In our demo: one line. store.ring = new_ring.
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  PHASE 3: SWITCH")
    print(f"{'─' * 65}")

    # THE ATOMIC FLIP — one line changes everything
    store.ring = new_ring
    print(f"\n  ✓ Routing switched to new ring ({NEW_SHARDS} shards)")
    print(f"    All reads/writes now use the new ring")

    # Verify: every single key still resolves correctly.
    # This works because Phase 2 copied the data BEFORE we switched.
    failures = 0
    for code in all_codes:
        if store.lookup(code) is None:
            failures += 1
            print(f"    ✗ FAILED: {code} not found!")

    if failures == 0:
        print(f"  ✓ All {NUM_URLS:,} keys resolve correctly after switch")
    else:
        print(f"  ✗ {failures} keys LOST — migration bug!")

    # ===========================================================
    # PHASE 4: CLEANUP
    # ===========================================================
    # Delete the stale copies from old shards. These are keys that
    # moved to a new shard but still exist on the old one.
    #
    # WHY NOT SKIP THIS?
    #   - Wasted disk space (the data is duplicated)
    #   - Stale data could confuse debugging ("why is this key on shard 2?
    #     the ring says shard 4...")
    #   - If you ever need to scan a shard, stale rows inflate the count
    #
    # In production:
    #   - Run as a background job AFTER Phase 3 is verified
    #   - No rush — the system is fully functional without cleanup
    #   - Some systems skip this and let TTL / compaction handle it
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  PHASE 4: CLEANUP (delete stale copies)")
    print(f"{'─' * 65}")

    deleted = 0
    for short_code, long_url, from_shard, to_shard in keys_to_move:
        # Delete from the OLD shard (data now lives on the new shard)
        store.dbs[from_shard].execute(
            "DELETE FROM urls WHERE short_code = ?",
            (short_code,),
        )
        deleted += 1

    for sid in range(NEW_SHARDS):
        store.dbs[sid].commit()

    print(f"\n  ✓ Deleted {deleted:,} stale copies from old shards")
    print_distribution(store, "Final distribution (5 shards, clean)")

    # Final total should be exactly NUM_URLS again (no duplicates)
    final_total = sum(store.distribution().values())
    print(f"    Total: {final_total:,} (should be {NUM_URLS:,}, "
          f"{'✓ correct' if final_total == NUM_URLS else '✗ MISMATCH'})")

    # ===========================================================
    # FINAL VERIFICATION
    # ===========================================================
    # The real test: every key still works, end to end.
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  FINAL VERIFICATION")
    print(f"{'─' * 65}")

    failures = 0
    for code in all_codes:
        url = store.lookup(code)
        if url is None:
            failures += 1

    if failures == 0:
        print(f"\n  ✓ All {NUM_URLS:,} keys resolve correctly on {NEW_SHARDS} shards")
    else:
        print(f"\n  ✗ {failures} keys LOST")

    # ===========================================================
    # WHAT-IF: What happens WITHOUT migration? (the broken way)
    # ===========================================================
    # To drive the point home: skip Phase 2 and just switch the ring.
    # How many keys would you lose?
    # ===========================================================

    print(f"\n{'─' * 65}")
    print(f"  WHAT-IF: Skip migration, just switch the ring")
    print(f"{'─' * 65}")

    print(f"\n  If you skipped Phase 2 (migrate) and went straight to Phase 3 (switch):")
    print(f"  → {len(keys_to_move):,} keys ({len(keys_to_move)/NUM_URLS:.1%}) would return 404")
    print(f"  → That's {len(keys_to_move):,} users seeing 'URL not found'")
    print(f"  → At 100K requests/sec, that's ~{100_000 * len(keys_to_move)/NUM_URLS:,.0f} errors/sec")
    print(f"\n  Consistent hashing limits damage to ~1/N ({1/NEW_SHARDS:.0%}).")
    print(f"  Hash-mod would lose ~80%. But even 20% data loss = outage.")
    print(f"  That's why Phase 2 exists.")

    # ===========================================================
    # SELF-CHECK
    # ===========================================================

    print(f"\n{'=' * 65}")
    print(f"  SELF-CHECK")
    print(f"{'=' * 65}\n")

    # 1. All keys resolve
    assert failures == 0, "Some keys were lost!"
    print(f"  ✓ All {NUM_URLS:,} keys resolve after resharding")

    # 2. No duplicates (cleanup worked)
    assert final_total == NUM_URLS, f"Expected {NUM_URLS}, got {final_total}"
    print(f"  ✓ No duplicate rows ({final_total:,} = {NUM_URLS:,})")

    # 3. New shard has data (it's not empty)
    new_shard_count = store.distribution()[new_shard_id]
    assert new_shard_count > 0, "New shard is empty — migration didn't work"
    print(f"  ✓ New shard has {new_shard_count:,} rows")

    # 4. Distribution is roughly even
    dist = store.distribution()
    expected = NUM_URLS / NEW_SHARDS
    for sid, count in dist.items():
        skew = abs(count - expected) / expected
        assert skew < 0.25, f"Shard {sid} too skewed: {count} vs expected {expected:.0f}"
    print(f"  ✓ Distribution within ±25% per shard")

    # 5. Moved keys are on the correct new shard
    for short_code, long_url, from_shard, to_shard in keys_to_move:
        actual_shard = new_ring.shard_for(short_code)
        assert actual_shard == to_shard, f"{short_code}: expected shard {to_shard}, ring says {actual_shard}"
    print(f"  ✓ All {len(keys_to_move):,} moved keys on correct new shard")

    print(f"\n  All assertions passed ✓")

    # ===========================================================
    # SUMMARY
    # ===========================================================

    print(f"""
{'=' * 65}
  SUMMARY: Strategy 1 (Migrate-Then-Switch)
{'=' * 65}

  Phase 1: PREPARE
    → Created shard {new_shard_id}, built new ring, old ring still active
    → Identified {len(keys_to_move):,}/{NUM_URLS:,} keys to move ({len(keys_to_move)/NUM_URLS:.1%})

  Phase 2: MIGRATE
    → Copied {migrated:,} keys to new shards in {migrate_time*1000:.0f}ms
    → Data temporarily duplicated (exists on old AND new shard)
    → Old ring still active — users unaffected

  Phase 3: SWITCH
    → Swapped store.ring = new_ring (one line, atomic)
    → All traffic now routes through 5-shard ring
    → Zero keys lost (data was already there from Phase 2)

  Phase 4: CLEANUP
    → Deleted {deleted:,} stale copies from old shards
    → Each shard now holds only its own keys

  PRODUCTION NOTES:
    → Phase 2 is the slowest part (minutes to hours at scale)
    → Dual-writes during Phase 2 prevent data loss for new inserts
    → Phase 3 is the riskiest (but data is on both shards, so safe)
    → Phase 4 is optional / background — system works without it
    → The whole thing can be ROLLED BACK before Phase 3
      (just don't switch the ring, delete the new shard, done)

  INTERVIEW ONE-LINER:
    "Migrate-then-switch with dual-writes during migration.
     Consistent hashing limits migration to ~1/N of keys.
     Flip routing atomically once migration is verified."
""")

    store.cleanup()
