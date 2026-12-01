"""
Step 2: Feel the pain — UUID vs Sequential IDs in a real database.

Run: python 01_uuid_vs_sequential.py

What you'll see: random UUIDs cause slower inserts because the database
B-tree has to shuffle pages around. Sequential IDs always append at the end.
"""
import sqlite3
import uuid
import time
import os

DB_PATH = "benchmark.db"
NUM_ROWS = 50_000


def setup_db():
    """Create two tables: one for UUIDs, one for sequential IDs."""
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # UUID table — id is a random string, indexed
    c.execute("CREATE TABLE uuid_table (id TEXT PRIMARY KEY, data TEXT)")
    # Sequential table — id is an auto-incrementing integer, indexed
    c.execute("CREATE TABLE seq_table (id INTEGER PRIMARY KEY, data TEXT)")
    conn.commit()
    return conn


def bench_uuid_inserts(conn, n):
    """Insert n rows with random UUID v4 as primary key."""
    c = conn.cursor()
    start = time.perf_counter()
    for i in range(n):
        c.execute("INSERT INTO uuid_table VALUES (?, ?)",
                  (str(uuid.uuid4()), f"order_{i}"))
    conn.commit()
    return time.perf_counter() - start


def bench_sequential_inserts(conn, n):
    """Insert n rows with sequential integer as primary key."""
    c = conn.cursor()
    start = time.perf_counter()
    for i in range(n):
        c.execute("INSERT INTO seq_table VALUES (?, ?)",
                  (i, f"order_{i}"))
    conn.commit()
    return time.perf_counter() - start


def bench_lookups(conn, table, ids, label):
    """Lookup 1000 random IDs and measure time."""
    c = conn.cursor()
    sample = ids[:1000]
    start = time.perf_counter()
    for id_val in sample:
        c.execute(f"SELECT * FROM {table} WHERE id = ?", (id_val,))
        c.fetchone()
    elapsed = time.perf_counter() - start
    return elapsed


if __name__ == "__main__":
    print(f"Benchmarking {NUM_ROWS:,} inserts...\n")

    conn = setup_db()

    # --- Inserts ---
    uuid_time = bench_uuid_inserts(conn, NUM_ROWS)
    seq_time = bench_sequential_inserts(conn, NUM_ROWS)

    print(f"UUID v4 inserts:    {uuid_time:.3f}s  ({NUM_ROWS/uuid_time:,.0f} rows/sec)")
    print(f"Sequential inserts: {seq_time:.3f}s  ({NUM_ROWS/seq_time:,.0f} rows/sec)")
    print(f"Sequential is {uuid_time/seq_time:.1f}x faster\n")

    # --- DB size ---
    uuid_size = conn.execute(
        "SELECT SUM(length(id)) FROM uuid_table").fetchone()[0]
    seq_size = conn.execute(
        "SELECT SUM(length(id)) FROM seq_table").fetchone()[0]
    print(f"UUID storage (IDs only): {uuid_size/1024:.0f} KB")
    print(f"Sequential storage:      {seq_size/1024:.0f} KB")
    print(f"UUID uses {uuid_size/seq_size:.1f}x more space for IDs\n")

    # --- Lookups ---
    uuids = [row[0] for row in conn.execute("SELECT id FROM uuid_table").fetchall()]
    seqs = [row[0] for row in conn.execute("SELECT id FROM seq_table").fetchall()]

    uuid_lookup = bench_lookups(conn, "uuid_table", uuids, "UUID")
    seq_lookup = bench_lookups(conn, "seq_table", seqs, "Sequential")

    print(f"UUID lookups (1000):    {uuid_lookup:.4f}s")
    print(f"Sequential lookups:     {seq_lookup:.4f}s")

    conn.close()
    os.remove(DB_PATH)
    print("\nDone. Notice the insert speed difference -- that's B-tree fragmentation at work.")
