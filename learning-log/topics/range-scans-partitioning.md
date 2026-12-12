# Range scans & partitioning strategy

**Area:** Partitioning · **Status:** 🔴 open (retry pending) · **Score history:** 1 · **Last seen:** 2026-12-08

[← all topics](../README.md)

---

## Score history

| Date | Project | Question | Attempt | Score | Level |
|---|---|---|---|---|---|
| 2026-12-08 | Distributed KV | P0-Q1 Scope: what to leave out | 1 | **1** | SDE 1 |

---

## Where I failed

### 2026-12-08 · Distributed KV · P0-Q1, attempt 1
- **What I said:** "Leave out range scan, as we can guess keys and keys can be leaked."
- **What was wrong:** That's a security concern, solved by authentication. It isn't the architectural reason.

---

## The correct idea

_(You're working this out in the retry. It gets filled in after your answer.)_

---

## Brush up

- Gitbook KV page, 5-Minute Summary: "range scans only with range sharding"
- DDIA ch. 6, "Partitioning by Key Range" vs "Partitioning by Hash of Key"

---

## Revision questions

- P0-Q1 (Distributed KV): in the Revision Bank of [Distributed Key Value/learning-log.md](../../Distributed%20Key%20Value/learning-log.md)
