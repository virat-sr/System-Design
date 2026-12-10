# Distributed Key-Value Store: Phase Plan

We design and build a Dynamo/Cassandra-style distributed key-value store, one phase at a time.
Each phase runs the same loop: **frame → grill → judge → conclude → read → decide → implement → verify → log**
(see the `sd-mentor` skill). Your answers and my verdicts go in [learning-log.md](learning-log.md).

**Primary reference:** [Design a Distributed Key-Value Store (gitbook)](https://nishchalnishant.gitbook.io/system-design/module-root-status-unread-tags-root-system-design-summary/05-hld-problems/01-easy/key-value-store)
**Deeper references:** DDIA (Kleppmann) ch. 3, 5, 6, 8, 9 · [Dynamo paper (2007)](https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf) · [Raft paper](https://raft.github.io/raft.pdf) · Cassandra & RocksDB source and docs · Alex Xu Vol 1 ch. 6.

> The gitbook labels this problem "Easy". It is easy only at the whiteboard-summary level. Building it, and defending each choice under failure, is SDE3/Staff territory. That gap is exactly what we're training.

---

## Map to the gitbook page

📖 = covered on the gitbook page · ➕ = goes beyond it (source given in the phase)

| Phase | Gitbook section | Coverage |
|---|---|---|
| 0 Requirements | Problem Statement, Functional + Non-Functional Requirements, API Design; "range scans only with range sharding" (5-Minute Summary) | 📖 core · ➕ why multi-key txns / secondary indexes are excluded (DDIA ch. 6, 9) |
| 1 WAL | 5-Minute Summary: "Commit log → MemTable" (one line) | ➕ mostly beyond (DDIA ch. 3, Bitcask) |
| 2 LSM tree | 5-Minute Summary: MemTable, SSTable, Bloom filter, compaction, tombstones, TTL sweeper | 📖 named · ➕ how they work |
| 3 API | API Design (client SDK, consistency levels, internal gRPC) | 📖 |
| 4 Consistent hashing | Deep Dive 1: ring, ~150 vnodes, mod-N remapping | 📖 |
| 5 Quorum | Replication and consistency levels (N=3, W/R options) | 📖 · ➕ why R+W>N ≠ linearizable, sloppy quorum |
| 6 Conflicts | Deep Dive 2: LWW vs vector clocks, read repair | 📖 |
| 7 Membership | Deep Dive 3: gossip, phi-accrual (φ>8), hinted handoff | 📖 |
| 8 Anti-entropy | Deep Dive 3: Merkle trees; read repair | 📖 · ➕ tombstone resurrection |
| 9 Raft / CP | "AP (Cassandra) vs CP (ZooKeeper)" one line | ➕ beyond |
| 10 Testing | — | ➕ beyond |
| 11 Staff review | Staff-signal callouts, interviewer questions by level | 📖 · ➕ multi-region, cost, ops |

---

## Status

| # | Phase | Main language | Status |
|---|---|---|---|
| 0 | Requirements, estimation, API, CAP stance | — (docs) | ⏳ in progress |
| 1 | Single-node store + write-ahead log (crash safety) | Go | ⬜ |
| 2 | Storage engine: LSM tree (memtable, SSTable, bloom filter, compaction, tombstones, TTL) | Go | ⬜ |
| 3 | Network API + client SDK | Go (gRPC) | ⬜ |
| 4 | Partitioning: consistent hashing + virtual nodes, rebalancing | Python sim → Go | ⬜ |
| 5 | Replication + tunable quorum (N, R, W) | Go | ⬜ |
| 6 | Versioning & conflicts: LWW vs vector clocks | Python model → Go | ⬜ |
| 7 | Membership & failure detection: gossip, phi-accrual, hinted handoff | Go (+ read Cassandra's Java) | ⬜ |
| 8 | Anti-entropy: read repair, Merkle trees | Go | ⬜ |
| 9 | CP mode: Raft-replicated partitions, compare with Dynamo-style AP | Go | ⬜ |
| 10 | Proving correctness: fault injection, linearizability checking, load tests | Go + Python | ⬜ |
| 11 | Staff write-up: multi-region, capacity & cost, operations, evolution | — (docs) | ⬜ |

Legend: ⬜ not started · ⏳ in progress · ✅ done

---

## Phase 0: Requirements, estimation, API, CAP stance

**Goal.** Know exactly what we're building and the numbers that drive every later choice, before touching code.

**You'll be grilled on**
- 🔵 Functional requirements: which operations, and which are explicitly *out* of scope (range scans? transactions? secondary indexes?) and why.
- 🔵 Non-functional requirements: data size, read/write QPS, value size, latency P99, availability target. What does 99.99% mean in minutes per year?
- 🟣 Back-of-envelope: number of nodes needed for 10 TB × 3 replicas; per-node QPS; network bandwidth.
- 🟣 CAP and PACELC: when the network splits, do we stay available or consistent? What about when it doesn't split (latency vs consistency)?
- 🟠 Who are the clients, and would a different requirement (e.g. "bank balances") flip the whole design?

**Read:** gitbook KV page (Problem, Requirements, API sections) · DDIA ch. 1 (reliability, scalability) and ch. 9 intro (CAP critique) · gitbook "Capacity Estimation" + "Numbers Every Engineer Should Know".

**Output:** a filled-in `REQUIREMENTS.md` (FR, NFR, estimates, API, CAP stance, out-of-scope list).

**Acceptance:** you can state and defend every number and the CAP choice in 3 minutes, out loud.

---

## Phase 1: Single-node store + write-ahead log

**Goal.** A process that stores keys in memory and **survives a crash** without losing acknowledged writes.

**Grill:** what does "durable" mean? What does `fsync` cost, and what do we lose without it? Group commit? What if the process dies mid-write of a log record (torn write → checksums)? How long does recovery take with a 50 GB log (→ snapshots/checkpoints)?

**Read:** DDIA ch. 3 (hash indexes, Bitcask) · Bitcask paper (5 pages) · Postgres WAL docs (intro).

**Build (Go):** `Put/Get/Delete` over a map; append-only log with length + CRC32 per record; replay on start; an fsync policy option (every write / every N ms) with a benchmark comparing them.

**Acceptance:** kill -9 test: every write acknowledged before the kill is present after restart; a corrupted tail record is detected and skipped.

---

## Phase 2: Storage engine: LSM tree

**Goal.** Data bigger than RAM, fast writes, acceptable reads.

**Grill:** B-tree vs LSM tree (write amplification, read amplification, space amplification). Why is an SSTable sorted? How does a bloom filter cut disk reads, and what is its false-positive rate formula? Size-tiered vs leveled compaction. How is a delete represented (tombstone), and when can a tombstone be dropped safely (link to Phase 8 — resurrection bug)? How is TTL done?

**Read:** DDIA ch. 3 (SSTables and LSM-trees, B-trees) · RocksDB wiki: "Leveled Compaction" · gitbook "Index structures" + "Bloom filters".

**Build (Go):** memtable (sorted structure), flush to immutable SSTable files with a sparse index, per-file bloom filter, simple size-tiered compaction, tombstones, TTL check on read + in compaction. The WAL from Phase 1 now protects the memtable.

**Acceptance:** 10× more data than the memtable limit; reads correct after flushes, compactions and restarts; benchmark reads with bloom filter on vs off.

---

## Phase 3: Network API + client SDK

**Goal.** Clients talk to a node over the network.

**Grill:** why binary protocol / gRPC over REST here? Timeouts, retries and idempotency of `put`. Request size limits (1 MB values). Connection pooling. What should the client do when a node is slow vs dead?

**Build (Go):** gRPC service `Get/Put/Delete` with a `consistency` field; client SDK with timeouts, retries with backoff + jitter.

**Acceptance:** integration test over a real socket; a slow node does not hang the client past its deadline.

---

## Phase 4: Partitioning: consistent hashing

**Goal.** Spread keys over many nodes; add/remove nodes moving as little data as possible.

**Grill:** why does `hash(key) % N` fail when N changes (how many keys move)? How does the ring fix it? Why virtual nodes, and how many? What's the load imbalance with 10 nodes and 1 vnode vs 256? Hash vs range partitioning (what do we lose: range scans)? Hot keys: what does consistent hashing *not* solve? How is data actually streamed to a new node without stopping writes?

**Read:** gitbook "Consistent Hashing" · Dynamo paper §4.2 and §6.2 (partitioning strategies) · DDIA ch. 6.

**Build:** Python simulation first: plot key distribution and moved-keys % for mod-N vs ring vs ring+vnodes. Then Go: ring with vnodes, `PreferenceList(key, N)`, node routing.

**Acceptance:** simulation shows ~1/N keys move on add; Go ring passes property tests (stable, balanced within X%).

---

## Phase 5: Replication + tunable quorum

**Goal.** Each key on N nodes; client chooses consistency per request.

**Grill:** what does R + W > N guarantee, and what does it **not** guarantee (it is not linearizability — why?)? Latency of W=1 vs W=2 vs W=3 (tail latency of the slowest of k). Sloppy quorum: what is it, and how does it break the R + W > N guarantee? Coordinator choice: client-side vs any node. What happens to a write that reached 1 of 3 replicas and then the coordinator crashed?

**Read:** Dynamo paper §4.5–4.6 · DDIA ch. 5 "Leaderless replication" · gitbook "Replication".

**Build (Go):** coordinator fans out to the preference list in parallel, waits for W acks / R responses, returns the freshest; configurable N, R, W; 3–5 local nodes.

**Acceptance:** with N=3, W=2, R=2 and any one node stopped, reads and writes succeed and reads see the latest acknowledged write.

---

## Phase 6: Versioning & conflict resolution

**Goal.** Decide what happens when two clients write the same key concurrently on different replicas.

**Grill:** last-write-wins: how can it lose data (clock skew)? Vector clocks: compare two clocks, detect "concurrent". Who resolves siblings: server or client (shopping-cart example)? How do vector clocks grow, and how does Dynamo truncate them (and what does that risk)? Where do CRDTs fit? Why did Cassandra pick LWW and DynamoDB drop client-side vector clocks?

**Read:** Dynamo paper §4.4 · DDIA ch. 5 "Detecting concurrent writes" · gitbook "Consistency & Conflicts".

**Build:** Python model of vector clocks with scenario tests; then Go: versioned values, sibling return on concurrent writes, client merge + write-back. LWW as a configurable alternative.

**Acceptance:** a concurrency test produces siblings with vector clocks and loses data with LWW under clock skew; both explained in the log.

---

## Phase 7: Membership & failure detection

**Goal.** Nodes find out who is alive without a central master, and writes survive temporary failures.

**Grill:** heartbeat to a master vs gossip (single point of failure, message count O(N²) vs O(N log N)). How long until all nodes hear about a change? Phi-accrual detector: why "suspicion level" beats a fixed timeout; what φ = 8 means. Temporary vs permanent failure — why treat them differently? Hinted handoff: where do hints live, what if the hint-holder also dies? Seed nodes.

**Read:** Dynamo paper §4.6, §4.8 · Phi accrual paper (Hayashibara et al., first 4 pages) · Cassandra source: `FailureDetector.java`, `Gossiper.java` (Java — we read it together).

**Build (Go):** gossip of membership/heartbeat versions over UDP or gRPC; phi-accrual detector; hinted handoff with a replay loop.

**Acceptance:** kill a node: others mark it down within the target time; writes during the outage are delivered via hints after it returns.

---

## Phase 8: Anti-entropy: read repair & Merkle trees

**Goal.** Replicas that drifted apart converge, even for keys nobody reads.

**Grill:** read repair: synchronous vs asynchronous, and what it misses (cold keys). Merkle trees: how comparing two trees finds differences in O(log n) instead of shipping all data. Why per key-range trees and what happens on rebalancing? The tombstone resurrection problem: why tombstones must outlive the repair interval (`gc_grace_seconds`).

**Read:** Dynamo paper §4.7 · Cassandra docs: "Repair" and `gc_grace_seconds`.

**Build (Go):** read repair in the coordinator; per-range Merkle tree; a repair job that syncs two replicas.

**Acceptance:** diverge two replicas (write while one is cut off, no hints); repair brings them equal; a deleted key does not come back.

---

## Phase 9: CP mode with Raft

**Goal.** Understand the other side of CAP by building it: strongly consistent (linearizable) partitions.

**Grill:** linearizable vs eventual, with an example where eventual breaks a user (lock, counter, uniqueness). Leader election, log replication, commit index. What happens during a partition to the minority side? Cost: latency, availability. When would you offer both (DynamoDB strongly consistent reads, Cassandra LWT/Paxos)?

**Read:** Raft paper (§5) · [Raft visualization](https://thesecretlivesofdata.com/raft/) · DDIA ch. 9 · etcd raft docs.

**Build (Go):** a partition replicated with `hashicorp/raft` (or `etcd/raft`) behind the same API; per-request choice of AP or CP. (Stretch: write a minimal Raft yourself.)

**Acceptance:** in a minority partition, CP mode rejects writes while AP mode accepts them; both behaviours explained.

---

## Phase 10: Proving correctness

**Goal.** Show, not claim, that the system behaves as promised.

**Grill:** what is a linearizability checker and how does it work (Jepsen, Porcupine)? What faults to inject (crash, partition, clock skew, slow disk)? Which metrics prove the NFRs (P99, error rate, staleness)?

**Read:** Jepsen analyses (pick one: Cassandra or etcd) · Porcupine README.

**Build:** Go fault-injection harness (Toxiproxy or iptables in Docker) + Porcupine history checker; Python load generator recording P50/P99/P99.9; staleness measurements for different R/W.

**Acceptance:** report showing which configs pass the linearizability check and which don't, and why that matches theory.

---

## Phase 11: Staff write-up

**Goal.** Defend the system as a Staff engineer would in a design review.

**Topics:** multi-region (per-region quorum, cross-region replication, conflict handling); capacity plan and cost per GB/month; operational runbook (adding nodes, replacing disks, repair schedules); observability; upgrades and data migrations; what we would build vs buy (DynamoDB, Cassandra, ScyllaDB, FoundationDB) and why.

**Output:** `DESIGN-REVIEW.md` + a 15-minute mock interview, scored with the rubric.

---

## Design decisions (ADR log)

Filled in as phases conclude. Format: **Decision** · alternatives · why · phase.

_(none yet)_
