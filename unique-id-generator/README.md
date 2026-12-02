# Unique ID Generator (Snowflake)

Snowflake ID generator built from first principles. Benchmarks UUID vs sequential, implements the 64-bit layout, compares to Flickr's ticket server, simulates clock drift.

## Run

```bash
cd unique-id-generator

# Step 1 — UUID vs sequential: B-tree fragmentation benchmark (50K inserts)
python 01_uuid_vs_sequential.py

# Step 2 — Snowflake: 64-bit ID [1 sign][41 ts][5 dc][5 machine][12 seq]
python 02_snowflake.py

# Step 3 — Ticket server: centralized counter (Flickr-style), SPOF demo
python 03_ticket_server.py

# Step 4 — Clock drift: NTP backward jump, VM pause, refusal behavior
python 05_clock_drift_sim.py

# Tests
python test_snowflake.py
```

### Go Stress Test

```bash
cd go-stress

# 10 goroutines × 100K IDs — proves mutex safety + cross-machine uniqueness
go run main.go
```

## What Each File Does

| File | What | Key Takeaway |
|------|------|-------------|
| `01_uuid_vs_sequential.py` | 50K SQLite inserts: UUID v4 vs sequential | UUID = B-tree fragmentation, 6-7× more storage |
| `02_snowflake.py` | Snowflake generator + decompose + thread safety test | 64-bit, sortable, no coordination needed |
| `03_ticket_server.py` | Centralized ticket server with batch allocation | Shows SPOF problem, wasted IDs on crash |
| `05_clock_drift_sim.py` | MockClock injection, 4 drift scenarios | Snowflake refuses IDs during backward drift |
| `snowflake_gen.py` | Importable Snowflake module | Used by other files |
| `test_snowflake.py` | Unit tests | Uniqueness, bit layout, thread safety |
| `go-stress/main.go` | Real parallelism: 1M IDs, 0 duplicates | Proves mutex works under true concurrency |

## What Tests Cover

- Uniqueness across 10K sequential IDs
- Bit layout decomposition (timestamp, datacenter, machine, sequence)
- Thread safety: 4 threads × 10K IDs, zero duplicates
- Go: 10 goroutines × 100K IDs on single generator + 4 machines × 250K IDs

## No Dependencies

Pure stdlib (Python uses `sqlite3`, `threading`; Go uses stdlib only).
