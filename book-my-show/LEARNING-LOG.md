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
