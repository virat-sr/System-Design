# Distributed Key-Value Store: Learning Log

What you said, how it was judged, and what we concluded, session by session.
Scores use the rubric in the `sd-mentor` skill: 0 wrong · 1 knows the term (SDE1) · 2 happy path (SDE2) · 3 trade-offs + failures + numbers (SDE3) · 4 + when not to, cost, ops (Staff).

---

## Revision Bank

Questions come back on their review date. Next review: score 0–1 → +1 day, 2 → +3 days, 3 → +7 days, 4 → +21 days.

| ID | Question | Level | Last score | Last asked | Next review |
|---|---|---|---|---|---|
| P0-Q1 | Which features would you leave out of a partitioned KV store (range scan, multi-key transaction, secondary index), and what would each cost to build? | 🔵→🟠 | 1 (attempt 1) | 2026-12-08 | 2026-12-09 |

---

## Gaps to close

Tracked by topic, across all projects, in [learning-log/](../learning-log/README.md), one file per topic with scores.

---

## Sessions

### Session 1 — 2026-12-03 — Kick-off, Phase 0 starts

**Set up:** phase plan written ([plan.md](plan.md)); `sd-mentor` skill created for all projects; languages open (Go, Python, Java as needed).

**Phase 0 questions:** asked one at a time (5 planned: scope, availability, estimation, CAP, Staff framing question).

**Your answers:**

*P0-Q1 Scope, attempt 1 (2026-12-08):* "I'll leave out secondary key, as extra lookups will be required, and leave out range scan as we can guess and keys can be leaked. Multi-key transaction? Why is it there?"

**Verdict:**

*P0-Q1, attempt 1: score 1 (SDE1).*
- Secondary index: right to drop it; "extra lookups" is the right instinct, but the mechanism was missing. The index is partitioned differently from the data, so either reads hit every node (local index) or every write touches 2+ machines (global index).
- Range scan: right to drop it, wrong reason. Key-guessing/leaking is an auth problem, not an architecture one. The real reason: hashing scatters neighbouring keys across all nodes, so a scan hits every node, and range partitioning (the fix) creates hot spots.
- Multi-key transaction: not recognised as a candidate to drop. Explained: it needs two-phase commit (2PC) across machines, which holds locks, adds round trips, and blocks if the coordinator crashes.

**Conclusions:** _(pending)_
