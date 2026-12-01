"""
Step 4: Ticket Server — the centralized approach (Flickr's design).

How it works:
  - One central server holds a counter in a database
  - App servers request a BATCH of IDs (e.g. "give me 1000 IDs")
  - They use those locally until they run out, then ask for more

This is what companies used BEFORE Snowflake. We build it to see why
it's worse — single point of failure, network latency per batch.

Architecture:

  ┌──────────┐     "give me 1000 IDs"      ┌──────────────┐
  │ Mumbai-1 │ ──────────────────────────►  │              │
  └──────────┘     ◄── "1-1000, yours"      │              │
                                            │ Ticket Server│
  ┌──────────┐     "give me 1000 IDs"       │   (SQLite)   │
  │ Mumbai-2 │ ──────────────────────────►  │              │
  └──────────┘     ◄── "1001-2000, yours"   │  next_id:    │
                                            │  counter in  │
  ┌──────────┐     "give me 1000 IDs"       │  ONE database│
  │ Delhi-1  │ ──────────────────────────►  │              │
  └──────────┘     ◄── "2001-3000, yours"   └──────────────┘
                                                   │
       Every arrow = a NETWORK CALL.               │
       If this DB dies ──────────────────────► ALL servers
       that exhausted their batch are STUCK.    can't get IDs

  Compare Snowflake: ZERO arrows. Each server generates locally.

Run: python 03_ticket_server.py
"""
import threading
import time
import sqlite3
import os

DB_PATH = "ticket_server.db"


class TicketServer:
    """
    Central server that hands out ID ranges.

    Think of it like a government office that issues license plate ranges:
      "Factory A, you get plates 1-1000"
      "Factory B, you get plates 1001-2000"

    Each factory uses its range locally without calling back.
    But when the range runs out — back to the queue.
    """

    def __init__(self, db_path=DB_PATH, batch_size=1000):
        self.batch_size = batch_size
        self.db_path = db_path
        self.lock = threading.Lock()

        # Setup: single counter in SQLite.
        # In production, this would be a MySQL/Postgres DB on a dedicated server.
        # We use SQLite to simulate the same pattern locally.
        if os.path.exists(db_path):
            os.remove(db_path)
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE counter (next_id INTEGER)")
        conn.execute("INSERT INTO counter VALUES (1)")
        conn.commit()
        conn.close()

    def get_batch(self):
        """
        Atomically reserve a batch of IDs.
        Returns (start, end) — the caller owns IDs from start to end-1.

        THIS is the bottleneck. In production:
          1. App server opens a network connection to this DB (5-50ms)
          2. Runs SELECT + UPDATE in a transaction (1-5ms)
          3. Gets back its range

        Every batch fetch = one round-trip. Can't be parallelized
        because the counter must be updated atomically (one at a time).

        Flickr's trick: use two ticket servers, one gives odd ranges,
        one gives even ranges. Halves the load but doubles complexity.
        Still a central dependency.
        """
        with self.lock:
            conn = sqlite3.connect(self.db_path)

            # Step 1: Read current counter
            # In SQL: "What's the next available ID?"
            current = conn.execute("SELECT next_id FROM counter").fetchone()[0]
            # fetchone() returns a tuple like (1001,). [0] gets the number.

            # Step 2: Reserve a range by advancing the counter
            # "I'm taking 1001-2000, move the counter to 2001"
            new_next = current + self.batch_size
            conn.execute("UPDATE counter SET next_id = ?", (new_next,))
            # The ? is a parameterized query — prevents SQL injection.
            # (new_next,) is a tuple with one element. The comma matters.
            # Without comma: (2001) = just 2001. With comma: (2001,) = tuple.

            conn.commit()  # Save to disk. Without this, changes are lost.
            conn.close()
            return (current, new_next)


class AppServer:
    """
    An application server that generates IDs using batches from the ticket server.

    It holds a local range and uses it until exhausted, then fetches a new batch.

    The lifecycle of one app server:

      1. First generate_id() call → no IDs yet → call ticket server → get range 1-1000
      2. Next 999 calls → use 2, 3, 4, ... 1000 from local memory (fast!)
      3. 1001st call → range exhausted → call ticket server AGAIN → get range 1001-2000
      4. ... repeat ...

    So for every 1000 IDs, you make ONE network call.
    Bigger batch_size = fewer network calls, but more wasted IDs if server crashes
    (you lose the unused portion of the batch).
    """

    def __init__(self, name, ticket_server):
        self.name = name
        self.ticket_server = ticket_server
        self.current_id = 0   # next ID to hand out
        self.max_id = 0       # end of my reserved range
        self.network_calls = 0

    def generate_id(self):
        if self.current_id >= self.max_id:
            # Range exhausted — must call central server.
            #
            # IN PRODUCTION THIS IS A NETWORK CALL:
            #   response = requests.post("http://ticket-server:8080/batch")
            #   start, end = response.json()["start"], response.json()["end"]
            #
            # Here we call the method directly (simulating localhost).
            # Real latency would be 5-50ms per call.
            start, end = self.ticket_server.get_batch()
            self.current_id = start
            self.max_id = end
            self.network_calls += 1

        id_ = self.current_id
        self.current_id += 1
        return id_


# ==================== DEMO ====================
if __name__ == "__main__":
    server = TicketServer(batch_size=1000)

    # --- Basic usage: 3 app servers sharing one ticket server ---
    print("=== 3 App Servers, 1 Ticket Server ===\n")

    apps = [
        AppServer("Mumbai-1", server),
        AppServer("Mumbai-2", server),
        AppServer("Delhi-1", server),
    ]

    # Each app server generates 2500 IDs.
    # batch_size=1000, so each server needs 3 batches (3 network calls):
    #   Mumbai-1: batch 1-1000, 1001-2000, 2001-3000  (uses 1-2500)
    #   Mumbai-2: batch 3001-4000, 4001-5000, 5001-6000  (uses 3001-5500)
    #   Delhi-1:  batch 6001-7000, 7001-8000, 8001-9000  (uses 6001-8500)
    #
    # Notice the GAPS: Mumbai-1 got 1-3000 but only used 1-2500.
    # IDs 2501-3000 are WASTED. That's the tradeoff of batching.
    all_ids = {}
    for app in apps:
        ids = [app.generate_id() for _ in range(2500)]
        all_ids[app.name] = ids
        print(f"  {app.name}: IDs {ids[0]}-{ids[-1]}, "
              f"network calls: {app.network_calls}")

    # Uniqueness check: flatten all IDs into one list, compare with set
    # set() removes duplicates — if len differs, there were duplicates.
    flat = [id_ for ids in all_ids.values() for id_ in ids]
    dupes = len(flat) - len(set(flat))
    print(f"\n  Total IDs: {len(flat):,}, Duplicates: {dupes}")

    # --- The problem: what if ticket server is down? ---
    print("\n=== The Single Point of Failure Problem ===\n")
    print("  Scenario: Ticket server DB crashes.")
    print("  Mumbai-1 has 200 IDs left in its batch -- keeps working.")
    print("  Mumbai-2 just exhausted its batch -- DEAD. Can't generate IDs.")
    print("  Delhi-1 just exhausted its batch -- DEAD. Can't generate IDs.")
    print("  2 out of 3 servers are blocked. Orders are failing.")
    print("")
    print("  This is called SPOF — Single Point of Failure.")
    print("  One component dying takes down the whole system.")
    print("  Snowflake has NO SPOF — each server is self-contained.")

    # --- Timing: network call overhead ---
    print("\n=== Network Call Overhead ===\n")

    # Benchmark: Snowflake (pure local CPU) vs Ticket Server (DB read/write per batch)
    from snowflake_gen import SnowflakeGenerator
    gen = SnowflakeGenerator(1, 1)

    start = time.perf_counter()
    for _ in range(100_000):
        gen.generate()
    snowflake_time = time.perf_counter() - start
    # time.perf_counter() = highest resolution timer available.
    # Better than time.time() for benchmarks because it won't be
    # affected by NTP adjustments (uses a monotonic clock internally).

    # Ticket server with batch=100 to force 1000 network calls (100K / 100)
    # Smaller batch = more calls to central server = slower.
    # This shows the tradeoff: batch_size is a tuning knob.
    #   batch=10:    10,000 network calls (slow, but less waste on crash)
    #   batch=1000:  100 network calls (fast, but lose up to 999 IDs on crash)
    #   batch=100K:  1 network call (fastest, but crash = lose 100K IDs)
    server2 = TicketServer(batch_size=100)
    app = AppServer("bench", server2)

    start = time.perf_counter()
    for _ in range(100_000):
        app.generate_id()
    ticket_time = time.perf_counter() - start

    print(f"  Snowflake (100K IDs):       {snowflake_time:.3f}s  "
          f"({100_000/snowflake_time:,.0f} IDs/sec), 0 network calls")
    print(f"  Ticket Server (100K IDs):   {ticket_time:.3f}s  "
          f"({100_000/ticket_time:,.0f} IDs/sec), {app.network_calls} network calls")
    print(f"\n  In production, each 'network call' adds 5-50ms of real latency.")
    print(f"  {app.network_calls} calls x 10ms avg = {app.network_calls * 10}ms of blocking time.")

    # --- Comparison table ---
    print("\n=== Ticket Server vs Snowflake ===\n")
    print("  | Property           | Ticket Server      | Snowflake          |")
    print("  |--------------------|--------------------|--------------------|")
    print("  | Central dependency | YES (the DB)       | NO                 |")
    print("  | Network calls      | Every batch        | ZERO               |")
    print("  | Single point fail  | YES                | NO                 |")
    print("  | Sortable IDs       | YES (sequential)   | YES (k-sorted)     |")
    print("  | ID leaks count     | YES (sequential)   | NO (bit fields)    |")
    print("  | Complexity         | Simple             | Moderate           |")
    print("")
    print("  Ticket server's ONE advantage: simpler to build and understand.")
    print("  If you have <100 requests/sec and can tolerate occasional downtime,")
    print("  it's fine. For anything at scale — use Snowflake.")

    # Cleanup
    for f in [DB_PATH]:
        if os.path.exists(f):
            os.remove(f)
