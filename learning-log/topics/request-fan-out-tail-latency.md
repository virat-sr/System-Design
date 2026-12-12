# Request fan-out & tail latency

**Area:** Fundamentals / Performance · **Status:** 🔴 open · **Score history:** 1 · **Last seen:** 2026-12-08

[← all topics](../README.md)

---

## Score history

| Date | Project | Question | Attempt | Score | Level |
|---|---|---|---|---|---|
| 2026-12-08 | Distributed KV | P0-Q1 Scope: what to leave out | 1 | **1** | SDE 1 |

---

## Where I failed

### 2026-12-08 · Distributed KV · P0-Q1, attempt 1
- **What I said:** Gave a separate reason for each feature ("extra lookups", "keys can leak"), but no single principle tying them together.
- **What was missing:** The core rule: in a partitioned store, cost grows with the number of machines a request touches. No numbers.

---

## The correct idea

**One operation = one partition.** Every extra machine a request touches multiplies its latency risk and divides its availability.

- **Tail latency:** if each node is slow 1% of the time, a request that waits on N nodes is slow with probability `1 − 0.99^N`.
  - 10 nodes → 10%
  - 100 nodes → 63%: your P99 (99th-percentile latency) becomes roughly your median.
- **Availability:** a request that needs all N nodes, each 99.9% up, is up `0.999^N`.
  - 10 nodes → 99.0%
  - 100 nodes → 90.5%
- **Coordination:** touching several nodes *atomically* adds round trips and holds locks (see [Distributed transactions / 2PC](distributed-transactions-2pc.md)).

**How to say it:** *"Every partition a request touches multiplies tail latency and divides availability. At 100 partitions, a 1%-slow node makes 63% of requests slow. So the API stays single-partition."*

---

## Brush up

- Dean & Barroso, *"The Tail at Scale"* (CACM 2013, ~8 pages)
- DDIA ch. 1, "Describing Performance" (percentiles)

---

## Revision questions

- P0-Q1 (Distributed KV): in the Revision Bank of [Distributed Key Value/learning-log.md](../../Distributed%20Key%20Value/learning-log.md)
