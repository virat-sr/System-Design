# Secondary indexes in partitioned stores

**Area:** Partitioning · **Status:** 🔴 open · **Score history:** 1 · **Last seen:** 2026-12-08

[← all topics](../README.md)

---

## Score history

| Date | Project | Question | Attempt | Score | Level |
|---|---|---|---|---|---|
| 2026-12-08 | Distributed KV | P0-Q1 Scope: what to leave out | 1 | **1** | SDE 1 |

---

## Where I failed

### 2026-12-08 · Distributed KV · P0-Q1, attempt 1
- **What I said:** "Leave it out, as extra lookups will be required."
- **What was wrong / missing:** The instinct was right, but the mechanism was missing. I didn't know local vs global indexes, or what each one costs.

---

## The correct idea

The data is partitioned by one key (`user_id`), and the index is on another field (`email`). So the index has to live somewhere, and both choices hurt.

| | **Local index** (document-partitioned) | **Global index** (term-partitioned) |
|---|---|---|
| Where it lives | Each node indexes only its own rows | The index is partitioned by the indexed field |
| Write | Cheap: one node | Touches **2 nodes** (row + index entry) |
| Read by index | **Scatter-gather** to every node | One hop to the index node, one hop to the data |
| Catch | Fan-out penalty ([fan-out](request-fan-out-tail-latency.md)) | Sync update needs 2PC; async update means a **stale** index |
| Real world | Cassandra secondary indexes (docs warn against them on big clusters) | DynamoDB GSIs: async, eventually consistent, can **throttle base-table writes** |

**Failure mode to name:** with a global async index, if the index node is down, updates back up. You either block writes or let the index drift, so you must monitor **index lag**.

---

## Brush up

- DDIA ch. 6, "Partitioning and Secondary Indexes" (~6 pages)
- AWS docs: DynamoDB Global Secondary Indexes, throttling considerations

---

## Revision questions

- P0-Q1 (Distributed KV): in the Revision Bank of [Distributed Key Value/learning-log.md](../../Distributed%20Key%20Value/learning-log.md)
