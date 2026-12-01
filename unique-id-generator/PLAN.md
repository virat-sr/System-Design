# Unique ID Generator — Step-by-Step System Design

> Reference: https://nishchalnishant.gitbook.io/system-design/.../unique-id-generator

---

## Phase 1: Understand the Problem (Why does this exist?)

### Step 1 — Define requirements
- [ ] Write down functional requirements (what the system must do)
- [ ] Write down non-functional requirements (scale, latency, availability)
- [ ] Answer: how many IDs/second? how many machines? what size (bits)?
- [ ] Answer: do IDs need to be sortable? why does that matter for databases?

### Step 2 — Feel the pain of naive approaches
- [ ] **Code it**: generate 10,000 UUIDs (v4), insert into SQLite, measure insert time
- [ ] **Code it**: generate 10,000 sequential IDs, insert into SQLite, measure insert time
- [ ] **Compare**: B-tree page splits (random vs sequential). See the difference yourself
- [ ] **Discuss**: why random IDs kill database write performance at scale

> **Deliverable**: `01_uuid_vs_sequential.py` — benchmark script with printed results

---

## Phase 2: Survey All Approaches (Know the landscape)

### Step 3 — Database AUTO_INCREMENT
- [ ] Draw diagram: single DB handing out IDs to N app servers
- [ ] List pros: simple, perfectly sequential
- [ ] List cons: single point of failure, write bottleneck, leaks row count
- [ ] Answer: what happens when this DB goes down?

### Step 4 — Ticket Server (Flickr's approach)
- [ ] Draw diagram: ticket DB + app servers fetching ID batches
- [ ] Answer: how is this different from auto-increment? (hint: batching)
- [ ] Answer: still a single point of failure — how would you add redundancy?
- [ ] **Code it**: simple ticket server that hands out ID ranges

> **Deliverable**: `02_ticket_server.py` — HTTP server that hands out ID batches

### Step 5 — UUID v4 and v7
- [ ] Understand UUID v4: 128-bit random, no coordination, not sortable
- [ ] Understand UUID v7 (RFC 9562): 128-bit, timestamp in high bits, sortable
- [ ] Answer: when would you pick UUID v7 over Snowflake? (cross-system portability)
- [ ] **Code it**: generate both, sort them, see v7 sorts by time and v4 doesn't

> **Deliverable**: `03_uuid_v4_vs_v7.py`

---

## Phase 3: Deep Dive — Snowflake (The main event)

### Step 6 — Understand the bit layout
- [ ] Draw the 64-bit layout on paper or in draw.io:
      ```
      [1 sign][41 timestamp][5 datacenter][5 machine][12 sequence]
      ```
- [ ] Calculate: 41 bits of ms = how many years? (≈69 years from epoch)
- [ ] Calculate: 12 bits of sequence = how many IDs per ms per machine? (4096)
- [ ] Calculate: 5+5 bits = how many datacenters × machines? (32 × 32 = 1024)
- [ ] Answer: why is timestamp in the HIGH bits? (k-sortability → B-tree right-edge inserts)

### Step 7 — Code the Snowflake generator
- [ ] **Code it**: Python Snowflake class with:
      - Custom epoch (don't waste bits on years before your system existed)
      - Thread-safe sequence counter
      - Bitwise composition of the 64-bit ID
      - `generate()` returns one ID
- [ ] **Test it**: generate 10,000 IDs, verify all unique, verify sorted
- [ ] **Extract parts**: given an ID, decompose back into timestamp, dc, machine, sequence

> **Deliverable**: `04_snowflake.py` — full implementation with tests

### Step 8 — Handle the hard parts
- [ ] **Clock drift**: what if system clock jumps backward? (NTP adjustment)
      - Code detection: compare current_ms vs last_ms
      - Code response: throw error? spin-wait? advance sequence?
- [ ] **Sequence overflow**: what if >4096 IDs in same ms on same machine?
      - Code it: block until next millisecond
- [ ] **Machine ID assignment**: how does each server know its ID?
      - Discuss: ZooKeeper/etcd registration at startup
      - Code it: simple file-based machine ID for demo

> **Deliverable**: `05_snowflake_hardened.py` — handles clock drift + overflow

---

## Phase 4: Concurrency Stress Test (Prove it works)

### Step 9 — Multi-threaded stress test
- [ ] **Code it in Go**: Snowflake generator with goroutines
      - 10 goroutines, each generating 100K IDs
      - Verify: zero duplicates across all 1M IDs
      - Measure: IDs/second throughput
- [ ] Answer: why Go for this test? (real OS threads, not GIL)

> **Deliverable**: `06_snowflake_stress.go` — concurrent stress test

### Step 10 — Simulate a distributed cluster
- [ ] **Code it**: Python multiprocessing — 4 "machines" each with different machine_id
      - Each generates 100K IDs in parallel
      - Merge all IDs, verify global uniqueness
      - Verify IDs are roughly time-sorted across machines

> **Deliverable**: `07_distributed_sim.py`

---

## Phase 5: Failure Modes (What breaks in production)

### Step 11 — Clock drift simulation
- [ ] **Code it**: mock time that jumps backward by 5ms mid-generation
- [ ] See: what happens to your Snowflake generator?
- [ ] Fix: implement CLOCK_MONOTONIC discussion + fallback strategy
- [ ] Draw diagram: NTP clock jump → detection → recovery flow

> **Deliverable**: `08_clock_drift_sim.py`

### Step 12 — Epoch exhaustion
- [ ] Calculate: when does your Snowflake epoch run out?
- [ ] Discuss: migration strategies (new epoch, wider timestamp, hybrid)
- [ ] Answer: how does Twitter/X handle this in 2026?

---

## Phase 6: Architecture Diagram (Full picture)

### Step 13 — Draw the complete system
- [ ] Draw in draw.io:
      - App servers → Snowflake generator (local, no network call)
      - ZooKeeper cluster → machine ID assignment at startup
      - Database layer showing sorted inserts (B-tree right edge)
      - Failure scenarios: clock drift, machine ID conflict, sequence overflow
- [ ] Label every arrow with: what data flows, latency, failure mode

> **Deliverable**: `architecture.drawio` — full system diagram

---

## Phase 7: Interview Readiness

### Step 14 — Answer these cold
- [ ] **Junior**: Why 64-bit not 128-bit? Why sort IDs?
- [ ] **Mid**: Explain the bit layout. How handle sequence overflow? Machine ID assignment?
- [ ] **Senior**: Clock backward scenarios. Scale to 1024 machines. 41-bit epoch migration.
      Compare Snowflake vs ULID vs UUID v7 — when would you pick each?
- [ ] **Bonus**: design a Snowflake variant for a system that needs >4096 IDs/ms/machine
      (steal bits from datacenter? use multiple generators per machine?)

---

## Comparison Cheat Sheet

| Approach | Bits | Sorted | Coordination | SPOF | IDs/sec/node |
|----------|------|--------|-------------|------|-------------|
| AUTO_INCREMENT | 64 | ✅ | Every write | ✅ | ~10K |
| Ticket Server | 64 | ✅ | Per batch | ✅* | ~50K |
| UUID v4 | 128 | ❌ | None | ❌ | Unlimited |
| UUID v7 | 128 | ✅ | None | ❌ | Unlimited |
| **Snowflake** | **64** | **✅** | **None** | **❌** | **4M** |

*Ticket server SPOF mitigated with 2 servers (odd/even)

---

## How to use this doc

1. Go phase by phase, don't skip ahead
2. Every `[ ]` checkbox is something you do — discuss, code, or draw
3. Every **Code it** produces a file in this folder
4. Every **Answer** — say it out loud or write it down before we discuss
5. When stuck → ask me, I'll hint first, then pair-code if needed

**Start with Phase 1, Step 1. Tell me when ready.**
