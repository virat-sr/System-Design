# Distributed transactions / 2PC

**Area:** Transactions & Consistency · **Status:** 🔴 open · **Score history:** 1 · **Last seen:** 2026-12-08

[← all topics](../README.md)

---

## Score history

| Date | Project | Question | Attempt | Score | Level |
|---|---|---|---|---|---|
| 2026-12-08 | Distributed KV | P0-Q1 Scope: what to leave out | 1 | **1** | SDE 1 |

---

## Where I failed

### 2026-12-08 · Distributed KV · P0-Q1, attempt 1
- **What I said:** "Multi-key transaction? Why is it there?"
- **What was missing:** I didn't see why atomic (all-or-nothing) writes across machines are expensive.

---

## The correct idea

**Problem:** move ₹500 from A (Node 1) to B (Node 3). If Node 3 crashes between the two writes, the money vanishes and no single node knows.

**Two-phase commit (2PC):**
```
Phase 1  PREPARE → Node 1, Node 3: lock, write intent to disk, vote YES
         Coordinator logs "COMMIT"            ← the decision point
Phase 2  COMMIT  → Node 1, Node 3: apply, unlock
```

| Cost | Detail |
|---|---|
| Latency | At least 2 round trips plus fsyncs, vs 1 for a single-key put |
| Locks | Held for the whole protocol, so hot keys queue up |
| Availability | Every participant must be up (`0.999^N`) |
| **Blocking** | If the coordinator dies after the votes but before the decision, the participants can't commit or abort, and hold their locks until it returns |

**Real world:**
- Cassandra: single-partition Paxos "lightweight transactions" only (~4 round trips).
- DynamoDB `TransactWriteItems`: ≤ 100 items, **2× write cost**.
- Spanner / CockroachDB: 2PC over consensus groups, so the coordinator can't simply die.

**Escape hatches (the Staff move):**
1. Put related data under one key.
2. Conditional writes (compare-and-set).
3. Sagas with compensating actions.
4. A datastore built for transactions (Spanner, FoundationDB, Postgres).

---

## Brush up

- DDIA ch. 9, "Atomic Commit and Two-Phase Commit" (~10 pages)
- DynamoDB `TransactWriteItems` docs (note the cost model)

---

## Revision questions

- P0-Q1 (Distributed KV): in the Revision Bank of [Distributed Key Value/learning-log.md](../../Distributed%20Key%20Value/learning-log.md)
