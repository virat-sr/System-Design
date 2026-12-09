# Book My Show — Learning Log

> System Design Topic #3 | Go + Redis | Dec 2026
> Concepts: Distributed locking, saga pattern, seat booking concurrency

---

## Q&A: Concepts Discussed

### Q1: What makes BookMyShow fundamentally harder than the URL Shortener?

**URL Shortener:** 10,000 people read the same short link simultaneously. Nobody's changing anything. It's a **read problem** — the fix is caching (write-through cache, CDN).

**BookMyShow:** 200 people want to **write** the same row — change seat A5 from "available" to "mine." Only one can win. This is **write contention on a shared resource.**

> **Key insight:** URL shortener = read scaling. BookMyShow = write coordination. Different problem shape → different solution shape.

---

### Q2: How do you pick the winner when 200 users click the same seat?

Three options evaluated:

| Approach | Where the lock lives | Works across servers? | Speed |
|----------|--------------------|-----------------------|-------|
| DB `SELECT FOR UPDATE` | Database row | ✅ Yes | Slow (disk, connections) |
| `sync.Mutex` (app lock) | Server memory | ❌ No (single process only) | Fast but useless at scale |
| Redis `SET NX` | Redis (in-memory, shared) | ✅ Yes | Fast AND distributed |

**Winner: Redis `SET NX`** — it's both fast (in-memory) and shared (all servers talk to it).

**Why not DB row lock?** Under 50K concurrent users → 50K connections waiting on the same row → connection pool exhaustion, disk I/O on every lock acquire/release.

**Why not application mutex?** A `sync.Mutex` only works on ONE server. With 10 booking servers behind a load balancer, each has its own mutex — they don't coordinate. Two users hit different servers → both locks allow the booking → **double-sold seat.**

```
User 1 → Server A → mu.Lock() ✅ → books A5
User 2 → Server B → mu.Lock() ✅ → books A5   ← DOUBLE BOOKING!
```

> **Key insight:** An in-process lock cannot coordinate across multiple server instances. You need a distributed lock — something external that all servers talk to. That's Redis.

---

### Q3: What happens if a user holds a seat and walks away?

**TTL (Time-To-Live)** on the Redis key. The `EX 300` in `SET seat:show1:A5 user42 NX EX 300` means Redis **auto-deletes** the key after 300 seconds. No cleanup code, no cron, no garbage collector. The seat just becomes available again.

```
Redis: SET seat:show1:A5 user42 NX EX 300

NX = only set if key does not exist → atomic, exactly 1 winner
EX 300 = auto-expire in 5 minutes → abandoned sessions release automatically
```

---

### Q4: How long should the TTL be?

**Too short (30s):** User starts typing credit card, hits pay... lock already expired. Payment succeeds but seat was released and grabbed by someone else. Now you charged a user for a seat they don't have. Refund + angry customer.

**Too long (30 min):** User gets distracted, watches YouTube. Seat is blocked for 30 minutes. 50 people who actually want to pay can't book it. Lost revenue.

**What the user actually needs:**
1. Review seat selection (~10 sec)
2. Enter/select payment method (~30-60 sec)
3. Payment gateway processes (~3-5 sec)
4. Network round trips (~1-2 sec)

That's ~60-90 seconds of real activity. Industry standard: **5 minutes (300s)** — the real work takes ~90s, plus buffer for slow typers, flaky mobile networks, OTP delays.

> **Key insight:** A failed payment after lock expiry is worse than a temporarily blocked seat. Cost of refund + angry customer > cost of seat blocked a few extra minutes. That's why systems lean toward longer TTL.

---

### Q5: What if TTL expires DURING payment? (The race condition)

**Scenario:** User holds seat A5 with 300s TTL. Enters payment at second 290. Payment takes 5 seconds. At second 293, TTL expires — Redis deletes the lock. At second 294, another user grabs the seat. At second 295, payment succeeds. Two users now "own" seat A5.

**Solution: Two layers of defense.**

| Layer | What it does | How | Speed |
|-------|-------------|-----|-------|
| Redis `SET NX` | Fast first gate — 199/200 rejected instantly | In-memory, sub-ms |
| DB `UNIQUE(show_id, seat_id)` | Safety net — catches the rare race at confirmation | Disk, slower, but correct |

Before confirming: check Redis — is the seat still locked by THIS user? If TTL expired → reject booking, trigger refund. Even if two users somehow get past the Redis check, the DB `UNIQUE` constraint catches it — second INSERT fails.

> **Key insight:** Redis handles the common case fast. The DB handles the edge case correctly. Both together = no double booking.

---

### Q6: Why can't you use plain `DEL` to release a seat lock?

**Scenario:** user42 holds seat A5. Card declined. Meanwhile, user42's TTL expires, user77 grabs the same seat. Now user42's late-running failure handler calls `DEL seat:show1:A5`. It deletes **user77's** lock, not user42's. user77 is mid-payment, their lock vanishes.

**Fix: Lua atomic check-and-delete:**

```lua
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
else
    return 0
end
```

"Delete this key **only if** the value is still my user ID." Redis executes Lua scripts atomically — nothing can sneak in between the GET and DEL.

| Operation | Command | Safe? |
|-----------|---------|-------|
| Grab seat | `SET key userID NX EX 300` | ✅ Atomic (NX) |
| Release seat | `DEL key` | ❌ Deletes anyone's lock |
| Release seat | Lua: GET + DEL if owner matches | ✅ Atomic (Lua) |

---

### Q7: Capacity estimation — how big is this system?

```
~300 cities × 5 theaters × 5 screens × 4 shows × 100 seats
= ~3M seats available/day

Occupancy ~33% → ~1M bookings/day
Average 2.5 seats/booking → ~400K booking transactions/day

Peak: 60% of bookings in 4 hours (evening)
= 600K ÷ 14,400 sec = ~42 bookings/sec

Redis ops: ~210 write ops/sec at peak ← trivial for Redis (handles 100K+/sec)
Read side: 4,200 seat map requests/sec × 100 seats = 420K GET ops/sec
```

> **Key insight:** The bottleneck is **correctness** (no double-selling), not throughput. 42 writes/sec is small. That's why we spent time on locking, not on sharding.

---

### Q8: What do you cache vs not cache?

| Data | Changes | Cache? | Why |
|------|---------|--------|-----|
| Movie listings, theaters, showtimes | Once a day | ✅ Aggressively (CDN + Redis, TTL hours) | Stale for a few minutes = nobody cares |
| Seat availability | Every second | ❌ Direct Redis reads | Showing "available" for a locked seat = user clicks → rejected → frustrated |

> **Key insight:** Seat availability reads go directly to Redis — which IS already an in-memory store. Redis is your "cache" for seat state. No extra caching layer needed.

---

### Q9: How do you shard (split) the data?

**City is the natural shard key** because every user query starts with "which city are you in?" A user in Mumbai never sees Delhi's theaters.

```
User in Mumbai → Mumbai shard → Mumbai's theaters, shows, seats, bookings
User in Delhi  → Delhi shard  → Delhi's theaters, shows, seats, bookings
```

No cross-shard queries. No distributed joins. Each shard is independent.

| Layer | Shard by | Why |
|-------|----------|-----|
| PostgreSQL | City/region | All queries are city-scoped |
| Redis (seat locks) | Show ID (maps to a city) | All seats for one show on same instance |
| Elasticsearch | City | Search is always "movies in [city]" |

---

## Design Patterns Used

| Pattern | Where (file) | What it does |
|---------|-------------|-------------|
| **Strategy** | `internal/payment/payment.go` — `Gateway` interface | Swap Stripe for MockGateway without changing saga code. DIP: saga depends on interface, not concrete SDK. |
| **Strategy** | `internal/booking/cancellation.go` — `CancellationPolicy` interface | Swap refund rules (timed, flex, none) without touching saga logic. |
| **Saga** | `internal/booking/saga.go` — `Saga.Run()` | Multi-step workflow: lock → pay → confirm. Each step has a compensating action (release, refund, cancel). Can't use DB txn because payment is external. |
| **Compensating Action** | `internal/booking/saga.go` — `releaseSeats()` | Undoes `lockSeats()` on failure. The "undo button" for each saga step. |
| **All-or-Nothing** | `internal/booking/saga.go` — `lockSeats()` | If seat 3 of 3 fails, seats 1 and 2 are rolled back. No partial locks. |
| **State Machine** | `internal/domain/models.go` — `BookingStatus` enum | PENDING → SEATS_LOCKED → PAYMENT → CONFIRMED/CANCELLED. Guard clauses enforce valid transitions. |
| **Distributed Lock** | `internal/seatlock/seatlock.go` — `HoldSeat()` | Redis `SET NX` as a cross-server mutex. Unlike `sync.Mutex`, works across multiple server instances. |
| **TTL / Lease** | `internal/seatlock/seatlock.go` — `HoldSeat()` with `EX` | Auto-expiry prevents indefinite locks from crashed/abandoned clients. |
| **Atomic Script** | `internal/seatlock/seatlock.go` — `ReleaseSeat()` Lua | Check-and-delete in one atomic Redis operation. Prevents the user42/user77 bug. |
| **Repository** | `internal/seatlock/seatlock.go`, `internal/store/store.go` | Wrap Redis/DB details behind clean methods. Callers don't write Redis commands or SQL. |
| **Unit of Work** | `internal/store/store.go` — `ConfirmBooking()` | DB transaction: booking + all seats commit together or not at all. |
| **Database Constraint** | `internal/store/store.go` — `UNIQUE(show_id, seat_id)` | Safety net: even if Redis fails, the DB prevents double-booking. Two-layer defense. |
| **Factory Method** | `internal/domain/models.go` — `NewHall()`, `NewBooking()` | Encapsulate construction logic (seat layout generation, price calculation). |
| **Value Object** | `internal/domain/models.go` — `Movie`, `Seat` | Immutable identity types. A seat is defined by its row + number + category. |
| **Entity** | `internal/domain/models.go` — `Booking`, `Show` | Mutable objects with lifecycle and unique ID. Status changes over time. |
| **Enum via iota** | `internal/domain/models.go` — `SeatCategory`, `BookingStatus` | Type-safe constants. Compiler catches invalid values (unlike string constants). |

---

## Key Redis Commands

| Command | Purpose | Example |
|---------|---------|---------|
| `SET key value NX EX ttl` | Atomic lock with TTL | `SET seat:show1:A5 user42 NX EX 300` |
| `GET key` | Check who holds a seat | `GET seat:show1:A5` → `"user42"` |
| `TTL key` | Remaining lock time | `TTL seat:show1:A5` → `287` |
| `EVAL script` | Lua atomic check-and-delete | Safe release — only holder can unlock |
| `SCAN cursor MATCH pattern` | Iterate keys | Cleanup: `SCAN 0 MATCH seat:show1:*` |

---

## Trade-Offs

| Decision | Chose | Over | Why |
|----------|-------|------|-----|
| Redis `SET NX` for locks | Speed + atomic | DB row locks | Sub-ms, TTL built-in, distributed |
| Saga over 2PC | Availability | Strong consistency | Can't hold DB txn open during Stripe call |
| City-based sharding | Natural partition | User-based | Queries are city-scoped, zero cross-shard joins |
| 5-min lock TTL | User experience | Shorter TTL | Buffer for slow typers, OTP delays |
| Eventual consistency for search | Performance | Strong | Stale listings are acceptable |
| Two-layer defense (Redis + DB UNIQUE) | Correctness | Redis only | Redis handles common case, DB catches edge case |
| Go over Python | Real parallelism | Simulated threading | Goroutines for concurrency demos, race detector catches bugs |

---

## Interview Tips

1. **Open with:** "The interesting problem is seat booking concurrency, not search."
2. **Say `SET NX EX` by name** — shows you know the tool, not just the concept.
3. **Draw the saga state machine** before they ask — interviewers love concurrency diagrams.
4. **Mention the TTL race condition proactively** — "what if payment completes as the lock expires?"
5. **City = shard key** — natural "how do you scale?" answer.
6. **Two layers of defense** (Redis + DB UNIQUE) — shows you think about edge cases.
7. **Know the numbers:** ~42 bookings/sec at peak → bottleneck is correctness, not throughput.

---

## References

- [Redis SET command (NX, EX flags)](https://redis.io/docs/latest/commands/set/) — the core primitive
- [Distributed Locks with Redis — Martin Kleppmann](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) — the classic Redlock debate
- [go-redis client library](https://redis.uptrace.dev/guide/go-redis.html) — the Go Redis client we used
- [Organizing Go Code (2014 talk)](https://go.dev/talks/2014/organizeio.slide#1) — package naming, project structure principles
- [Standard Go Project Layout](https://github.com/golang-standards/project-layout) — modern cmd/ + internal/ convention
- [BookMyShow LLD Reference](https://nishchalnishant.gitbook.io/system-design/06-lld/06-problems/02-frequent-problems/06-design-bookmyshow) — the reference we compared against
- [GFG BookMyShow System Design](https://www.geeksforgeeks.org/design-bookmyshow-a-system-design-interview-question/) — comprehensive HLD reference

---

## Run Commands

```bash
# Setup (once)
cd book-my-show
go mod tidy

# Start Redis
docker compose up -d
docker ps | grep book-my-show-redis   # verify running

# Phase 1: Interactive seat locking
go run ./cmd/seat-lock-demo/
# Commands: hold A5, release A5, check A5, switch (user), flush, quit

# Phase 2: Booking saga with pricing + cancellation
go run ./cmd/booking-flow-demo/
# Commands: book, book-fail, book-random, cancel BK-0001, concurrent, bookings, flush, quit

# Run tests with race detector
go test -race ./... -v

# Stop Redis when done
docker compose down
```

### Multi-terminal experiment (simulates real concurrent users)
```bash
# Terminal 1
go run ./cmd/booking-flow-demo/
# → book as user_alice, seats: A5,A6

# Terminal 2
go run ./cmd/booking-flow-demo/
# → book as user_bob, seats: A5,A7
# → A5 fails (held by alice), A7 not locked (all-or-nothing rollback)
```

---

## Project Structure

```
book-my-show/
├── cmd/                                ← binaries (thin entry points)
│   ├── seat-lock-demo/main.go          ← interactive seat locking
│   └── booking-flow-demo/main.go       ← booking saga + pricing + cancellation
├── internal/                            ← compiler-enforced private
│   ├── domain/models.go                ← Movie, Hall, Seat, Show, Booking, SeatCategory
│   ├── seatlock/seatlock.go            ← Redis SET NX, Lua release, seat map
│   ├── seatlock/seatlock_test.go       ← race condition, TTL, safe release tests
│   ├── booking/saga.go                 ← Saga orchestrator (lock → pay → confirm/rollback)
│   ├── booking/cancellation.go         ← TimedRefundPolicy (100%/50%/0%)
│   └── payment/payment.go             ← Gateway interface + MockGateway
├── docker-compose.yml                  ← Redis 7 (volatile-ttl eviction)
├── go.mod / go.sum
├── PLAN.md                             ← phased learning roadmap
├── README.md                           ← full system design document
├── WALKTHROUGH.md                      ← step-by-step run guide
├── LEARNING-LOG.md                     ← this file (Q&A + references)
└── REFERENCE-PROJECT-STRUCTURE.md      ← Go/Python structure reference
```
