# Learning Log

The scorecard for all projects. There's **one file per topic** in [`topics/`](topics/), each with its score history, where you failed, the correct idea and what to read.
(Each project's own `learning-log.md` is the session-by-session record of the conversation.)

**Score per answer:** 0 wrong · 1 knows the term (SDE1) · 2 happy path (SDE2) · 3 trade-offs + failure modes + numbers (SDE3) · 4 + when not to, cost, ops (Staff)
**Topic status:** 🔴 open (failed, not yet fixed) · 🟡 improving (better on retry, not yet solid) · 🟢 closed (scored 3+ in two separate sessions)

**To revise a topic:** open its file, read **The correct idea** and **Brush up**, then run `/sd-mentor revise <topic>`.

---

## Scoreboard

| Metric | Value |
|---|---|
| Answers scored | 1 |
| Average score | 1.0 / 4 |
| Current level signal | SDE 1 (target: SDE 3 → Staff) |
| Open weak topics | 4 |

---

## Topics

| Topic | Area | Status | Score history | Last seen |
|---|---|---|---|---|
| [Request fan-out & tail latency](topics/request-fan-out-tail-latency.md) | Fundamentals / Performance | 🔴 | 1 | 2026-12-08 |
| [Secondary indexes in partitioned stores](topics/secondary-indexes.md) | Partitioning | 🔴 | 1 | 2026-12-08 |
| [Range scans & partitioning strategy](topics/range-scans-partitioning.md) | Partitioning | 🔴 | 1 | 2026-12-08 |
| [Distributed transactions / 2PC](topics/distributed-transactions-2pc.md) | Transactions & Consistency | 🔴 | 1 | 2026-12-08 |

---

## Every answer

| Date | Project | Question | Topic(s) | Attempt | Score | Level |
|---|---|---|---|---|---|---|
| 2026-12-08 | Distributed KV | P0-Q1 Scope: what to leave out | Fan-out, secondary indexes, range scans, 2PC | 1 | **1** | SDE 1 |
