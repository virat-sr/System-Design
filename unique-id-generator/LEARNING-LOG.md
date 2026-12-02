# Unique ID Generator — Learning Log

## Phase 1, Step 1: Define Requirements

### What you said ✅

**Functional:**
- ID should be a string, sortable
- Sometimes it can be a number too

**Non-functional:**
- 10,000 IDs/second
- Any server can create ID independently (no central dependency)

**Killer constraint:**
- "I don't know" — honest, good starting point

---

### What you missed / should have also said

**Functional — gaps:**
- **Numeric is preferred over string.** Why? Databases compare numbers faster than strings.
  Sorting `12345 vs 12346` is one CPU instruction. Sorting `"abc123" vs "abd456"` is
  character-by-character. At millions of rows, this adds up.
- **64-bit number specifically.** Every database has a `BIGINT` type (64 bits). It fits in a
  single CPU register. 128-bit UUIDs need two registers. Indexes on BIGINT are smaller → more
  fit in RAM → faster queries.
- **IDs should be roughly time-ordered (k-sortable).** Not perfectly sequential, but if ID_A
  was created before ID_B, then ID_A < ID_B *most of the time*. This matters for database
  writes (explained below).
- **IDs should not leak sensitive info.** If your competitor sees order ID `10042`, they know
  you've had ~10,000 orders. Sequential auto-increment leaks business data.

**Non-functional — gaps:**
- **Availability over consistency.** If one data center is down, the others MUST keep
  generating IDs. You can't have an order fail because the "ID service" is unreachable.
  This means: NO central server handing out IDs.
- **Low latency: sub-millisecond.** ID generation should be a local operation — just math
  and bit shifting, no network call. If generating an ID takes 50ms (network round-trip to
  some central server), every order is 50ms slower.
- **Globally unique across ALL servers, ALL data centers, forever.** Not just unique within
  one server. Not just unique today. Unique across your entire system for the lifetime of
  the system.

**Killer constraint — the answer:**
> Two servers in Mumbai, same millisecond. How to guarantee different IDs?

**You embed the server's identity INTO the ID itself.**

Think of it like a license plate:
- Timestamp alone = "manufactured in June 2026" — millions of cars share that
- Timestamp + factory number = "June 2026, Factory #7" — still could be duplicates
- Timestamp + factory number + serial within that factory = **guaranteed unique**

That's exactly what Snowflake does:
```
ID = [timestamp] + [which datacenter] + [which machine] + [sequence number]
```

Two servers at the same millisecond → different machine bits → different IDs. Automatically.
No phone call between servers needed.

---

### Key terms introduced

| Term | Plain English |
|------|--------------|
| **k-sortable** | "mostly sorted by time" — ID created earlier has smaller value *almost always* |
| **BIGINT** | 64-bit integer, biggest standard number type in databases (holds up to 9.2 quintillion) |
| **sub-millisecond** | less than 0.001 seconds — means "basically instant" |
| **availability over consistency** | "keep working even if part of the system is down" (we'll cover CAP theorem later) |

---

### Score: 6/10
You got the core right: sortable, independent generation, reasonable throughput number.
Missed: why 64-bit, why numeric over string, availability requirement, and the machine-identity
trick that makes the whole thing work.

---

## 🔁 Re-test Round 1 (testing gaps from Step 1)

**Questions asked:**
1. Swiggy has 100M orders in Postgres. You need to pick the ID column type: `VARCHAR(36)` for UUID strings or `BIGINT` for 64-bit numbers. Which one and why? (Think storage, indexing, comparison speed)
2. Your competitor is scraping your public order tracking page. They see order IDs: `1001, 1002, 1003...`. What's the problem? How does Snowflake avoid it?
3. The Delhi data center lost power. Mumbai and Bangalore are fine. Should order placement fail because IDs can't be generated? What NFR does this test?
4. Server A and Server B are both in Mumbai datacenter. At exactly 10:30:00.500, both need to generate an ID. No network between them. Walk me through what bits go into each ID and why they won't collide.

**Your answers:**

**A1** ✅ — BIGINT, 8 bytes vs 36 bytes, faster, sortable. Solid.
**A2** ✅ partial — Got the leakage: competitors can predict next ID. Correctly recalled
  the full bit layout (1+41+5+5+12). **Gap**: "I don't understand sequence and timestamp much."
**A3** ✅ partial — "Should not fail, should get rerouted." Correct instinct.
  **Gap**: didn't name the NFR. The word is **availability** — the system stays up even
  when parts fail. This is the "A" in the CAP theorem (covered later).
**A4** ✅ partial — Correctly said machine_id and datacenter_id differ, timestamp is same.
  **Wrong**: said "sequence would also be different."
  Actually sequence is the **SAME** (both = 0). It's their FIRST ID that millisecond.
  The whole point: machine_id alone is enough. Sequence only matters when the SAME
  machine generates multiple IDs in the SAME millisecond.

---

**What you should have said:**

**A1 ideal**: "BIGINT. 8 bytes vs 36 bytes = 4.5x less storage. At 100M rows with 3 indexes,
that's (36-8) × 100M × 3 = ~8 GB saved just on indexes. Plus number comparison is a single
CPU instruction vs character-by-character for strings. And BIGINT is natively sortable —
no casting needed for time-range queries."

**A2 ideal**: "Competitors see 1001 → 1002 → they know my total order count AND my growth
rate. They can estimate revenue. Snowflake avoids this because the ID encodes timestamp +
datacenter + machine + sequence in bit fields — you can't just +1 to guess the next one.
The bit layout makes IDs look non-sequential to outsiders even though they're internally
time-ordered."

**A3 ideal**: "No. The NFR is **high availability**. ID generation must be a LOCAL operation
on each server — just CPU math, no network dependency. If Delhi dies, Mumbai machines still
have their own machine_id and their own clock. They generate IDs independently. Zero impact."

**A4 ideal**: "Same timestamp (41 bits identical), same datacenter_id = 1 (5 bits identical),
different machine_id: 7 vs 12 (5 bits different), same sequence = 0 (12 bits identical —
it's the first ID of this ms for both). The IDs differ because machine_id is physically
different. That's by design — the machine_id bits exist precisely to prevent this collision."

---

### Re-test Score: 7.5/10

**Improvement: 6 → 7.5.** Bit layout is sticking. Storage reasoning is solid.
**Still fuzzy**: timestamp vs sequence (explained below), naming NFRs by their proper terms.

---

## 📘 Concept Clarification: Timestamp vs Sequence (requested)

### Timestamp (41 bits) — WHEN was this ID created?

Think of it as a **clock reading in milliseconds**.

Normal time: `2026-11-27 10:30:00.500`
Snowflake stores: `milliseconds since our custom starting point`

Example with a custom epoch of Jan 1, 2020:
```
Real time:    2026-11-27 10:30:00.500
Epoch start:  2020-01-01 00:00:00.000
Stored value: 217,641,000,500  (milliseconds between them)
```

**Why 41 bits?** 2^41 = 2,199,023,255,552 milliseconds ≈ **69.7 years** from your epoch.
If you start your epoch at 2020, your IDs work until ~2089. After that, you need a new system.

**Why not just use Unix timestamp?** Unix epoch is Jan 1, 1970. That wastes 50 years of
bit space on time before your system existed. Custom epoch = more runway.

### Sequence (12 bits) — WHICH ID within this millisecond on THIS machine?

This is the part you were fuzzy on. Here's the real scenario:

**Swiggy IPL night. Mumbai Server #7 is getting hammered.**

```
10:30:00.500 → Order comes in  → timestamp=X, sequence=0  → ID generated
10:30:00.500 → Another order!  → timestamp=X, sequence=1  → different ID, same ms
10:30:00.500 → Another!        → timestamp=X, sequence=2  → different ID, same ms
...
10:30:00.500 → 4096th order    → timestamp=X, sequence=4095 → last one this ms
10:30:00.500 → 4097th order??  → WAIT until 10:30:00.501, then sequence=0 again
```

**Sequence is a counter that resets every millisecond.** It answers:
"If the same machine, in the same millisecond, needs to create MULTIPLE IDs — how do
we make each one unique?"

12 bits = 4096 values (0 to 4095). So one machine can generate up to **4096 IDs per
millisecond** before it has to wait for the next millisecond.

### How they work together — the full picture

```
Server #7, Mumbai, 10:30:00.500, 1st ID:
  [timestamp=217641000500] [dc=1] [machine=7] [sequence=0]

Server #7, Mumbai, 10:30:00.500, 2nd ID:
  [timestamp=217641000500] [dc=1] [machine=7] [sequence=1]  ← only sequence changed

Server #7, Mumbai, 10:30:00.501, 1st ID:
  [timestamp=217641000501] [dc=1] [machine=7] [sequence=0]  ← new ms, sequence reset

Server #12, Mumbai, 10:30:00.500, 1st ID:
  [timestamp=217641000500] [dc=1] [machine=12] [sequence=0] ← same time, diff machine
```

**No two rows above have the same combination. That's the guarantee.**

---
