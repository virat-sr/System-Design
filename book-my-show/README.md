# Book My Show (Ticket Booking System)

## What It Does

Online movie/event ticket booking — users search movies by city, pick a showtime, choose seats from a live seat map, pay, and get a ticket.

## Requirements

### Functional
- Search movies by city, genre, language, date
- View theaters and showtimes for a movie
- View seat map with real-time availability
- Select and temporarily hold seats (5-min TTL)
- Book tickets with payment
- Cancel booking (refund flow)
- Send confirmation via email/SMS

### Non-Functional
| Priority | Requirement | Why |
|----------|-------------|-----|
| 1 | **Consistency for bookings** | No double-selling a seat — ever |
| 2 | Low latency for seat map | Sub-200ms, users are comparing seats |
| 3 | High availability for search | Eventual consistency OK here |
| 4 | Handle surge | 100K+ users on Avengers opening night |
| 5 | Durability | Confirmed booking must never be lost |

## Capacity Estimation

```
~300 cities × 5 theaters × 5 screens × 4 shows × 100 seats
= ~3M seats available/day

Occupancy ~33% → ~1M bookings/day
Average 2.5 seats/booking → ~400K booking transactions/day

Peak: 60% of bookings in 4 hours (evening)
= 600K ÷ 14,400 sec = ~42 bookings/sec

Each booking = ~5 Redis ops (lock + confirm per seat)
= ~210 Redis write ops/sec at peak ← trivial for Redis

Read side: 100 browsers per 1 booking
= 4,200 seat map requests/sec × 100 seats
= 420K Redis GET ops/sec ← still within single Redis capacity
```

**Key insight:** The bottleneck is correctness (no double-selling), not throughput.

## Architecture

```
  User (mobile/web)
       │
       ▼
  ┌──────────────┐
  │  API Gateway  │  Rate limit, auth, route by city
  │  + CDN        │  Movie posters, static assets
  └──┬───┬───┬───┘
     │   │   │
     ▼   ▼   ▼
  ┌──────┐ ┌───────────┐ ┌──────────────┐
  │Search│ │  Booking   │ │ Notification │
  │  Svc │ │   Svc      │ │    Svc       │
  │      │ │ (saga      │ │ (async,      │
  │      │ │  orchestr.)│ │  fire+forget)│
  └──┬───┘ └──┬────┬───┘ └──────────────┘
     │        │    │
     ▼        ▼    ▼
  ┌──────┐ ┌─────┐ ┌──────────┐
  │Elast-│ │Redis│ │ Payment  │
  │search│ │Locks│ │ Gateway  │
  └──────┘ └─────┘ └──────────┘
     │        │
     ▼        ▼
  ┌──────────────────┐
  │   PostgreSQL      │
  │  (movies, shows,  │
  │   seats, bookings)│
  └──────────────────┘
```

## Key Design Decisions

| Decision | Choice | Over | Why |
|----------|--------|------|-----|
| Seat lock | Redis `SET NX EX` | DB row lock | Sub-ms, atomic, TTL built-in |
| Safe release | Lua script | Plain `DEL` | Only holder can unlock (prevents user42/user77 bug) |
| Booking flow | Saga pattern | 2PC | Payment gateway is external, can't hold DB txn open |
| Double-booking safety net | DB `UNIQUE(show_id, seat_id)` | App-level check | DB is the final authority |
| Search | Elasticsearch | SQL LIKE | Full-text, filters, fast |
| Seat availability | Direct Redis reads | Cached | Changes every second, can't go stale |
| Movie/theater info | Cache aggressively (CDN + Redis) | Direct DB | Changes once/day, read 1000x/sec |
| Sharding key | City | User ID | Every query is city-scoped, no cross-shard joins |
| Lock TTL | 5 minutes | Shorter/longer | Enough to pay, not long enough to block seats |

## Database Schema

```sql
-- Location hierarchy
cities         (id, name, state, country)
theaters       (id, city_id, name, address)
screens        (id, theater_id, name, total_seats)

-- Content
movies         (id, title, genre, language, duration_min, release_date, rating)

-- Scheduling
shows          (id, movie_id, screen_id, start_time, date, price_regular, price_premium)

-- Physical layout (one row per physical seat in a screen)
seats          (id, screen_id, row_label, seat_number, seat_type)
               -- seat_type: regular | premium | vip

-- Bookings
bookings       (id, user_id, show_id, status, total_amount, created_at, payment_id)
               -- status: pending | confirmed | cancelled

booking_seats  (booking_id, show_id, seat_id)
               -- UNIQUE(show_id, seat_id) ← the double-booking safety net

-- Payment
payments       (id, booking_id, amount, status, idempotency_key, created_at)
               -- idempotency_key: prevents double-charge on retry

users          (id, name, email, phone)
```

**Key indexes:**
- `shows(movie_id, date)` — "showtimes for Avengers on Friday"
- `booking_seats(show_id, seat_id) UNIQUE` — the final double-booking guard
- `bookings(user_id, created_at)` — "my recent bookings"

## API Design

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/cities/{city_id}/movies?date=&genre=&lang=` | Search movies |
| GET | `/movies/{movie_id}/shows?city_id=&date=` | Showtimes |
| GET | `/shows/{show_id}/seats` | Seat map (reads Redis directly) |
| POST | `/shows/{show_id}/hold` `{seat_ids: [...]}` | Temporary hold (Redis SET NX) |
| POST | `/bookings` `{show_id, seat_ids, payment_method}` | Create booking (runs saga) |
| DELETE | `/bookings/{booking_id}` | Cancel + refund |

## Deep Dive: Seat Locking

The signature problem. 200 users click the same seat within 1 second.

```
Redis: SET seat:show1:A5 user42 NX EX 300

NX = only set if key does not exist → atomic, exactly 1 winner
EX 300 = auto-expire in 5 minutes → abandoned sessions release automatically
```

**Two layers of defense:**

| Layer | What | How | Speed |
|-------|------|-----|-------|
| Redis `SET NX` | Fast first gate | 199/200 rejected instantly | Sub-ms |
| DB `UNIQUE` | Safety net | Catches the rare race at confirmation | Slower, but correct |

**Safe release (Lua script):**
```lua
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
else
    return 0
end
```
Atomic check-and-delete — prevents releasing someone else's lock.

**See it in action:** `go run ./cmd/seat-lock-demo/`

## Deep Dive: Booking Saga

```
PENDING → SEATS_LOCKED → PAYMENT_PROCESSING → CONFIRMED
   ↓          ↓                ↓
 FAILED   LOCK_FAILED    PAYMENT_FAILED
                               ↓
                         SEATS_RELEASED (compensating action)
```

Why saga, not a database transaction? Because payment is an **external service** (Stripe). You can't hold a Postgres transaction open for 3 seconds while Stripe thinks. Saga = each step is independent, failure triggers rollback of previous steps.

**Idempotency:** Booking gets a UUID upfront. Payment gateway receives it as `idempotency_key`. If the request is retried (network timeout), the gateway returns the same result — no double charge.

**TTL-vs-payment race:** If TTL expires during payment, the confirmation step checks Redis ownership first. If the lock is gone → reject booking, refund payment.

**See it in action:** `go run ./cmd/booking-flow-demo/`

## Deep Dive: Search & Discovery

- Every query starts with **city** → natural filter, natural shard key
- Elasticsearch index per city with movies, theaters, showtimes
- Filters: genre, language, date, time range
- **Eventually consistent** — a few seconds stale is fine for search
- Movie/theater metadata cached at CDN + Redis (changes once/day)

## Deep Dive: Surge Handling

Avengers opening night — 100K users hit the seat map simultaneously.

| Strategy | What it does |
|----------|-------------|
| Virtual queue | High-demand shows: users enter FIFO queue, admitted in batches |
| Rate limiting | 1 booking attempt per second per user |
| Graceful degradation | Search stays fast even if booking slows (separate services) |
| Redis cluster | Shard seat locks by show_id, dedicated instance for hot shows |

## Scaling

| Layer | Strategy | Why |
|-------|----------|-----|
| Search service | Horizontal, stateless, cached | Read-heavy, no state |
| Booking service | Horizontal, saga state in DB | Stateless between requests |
| Redis | Shard by show_id | All seats for one show on same instance |
| PostgreSQL | Shard by city/region | Queries are city-scoped, no cross-shard joins |
| Notifications | Async via message queue | Don't block booking on email/SMS |

## Trade-Offs

| Decision | Trade-off |
|----------|-----------|
| Redis TTL 5 min | Too short → payment fails after lock expires. Too long → abandoned seats blocked. |
| Saga vs 2PC | Saga: more rollback code, but no coordinator bottleneck. 2PC: simpler but blocks on failure. |
| Seat map: direct Redis | Fresh but more load. Caching would be faster but shows stale availability. |
| Virtual queue | Fair but adds latency for everyone. Without: fastest clicker wins. |
| City sharding | Clean partitioning, but cross-city queries (e.g. "movies in all of Maharashtra") require scatter-gather. |

## Run

```bash
# Start Redis
docker compose up -d

# Phase 1: Interactive seat locking
go run ./cmd/seat-lock-demo/

# Phase 2: Booking saga (hold → pay → confirm/rollback)
go run ./cmd/booking-flow-demo/

# Tests (with Go race detector)
go test -race ./...
```

## Project Structure

```
book-my-show/
├── cmd/                              ← binaries (thin entry points)
│   ├── seat-lock-demo/main.go        ← interactive seat locking
│   └── booking-flow-demo/main.go     ← booking saga demo
├── internal/                          ← compiler-enforced private
│   └── seatlock/
│       ├── seatlock.go               ← business logic
│       └── seatlock_test.go          ← tests
├── docker-compose.yml                ← Redis 7
├── go.mod
├── go.sum
├── PLAN.md                           ← phased learning roadmap
├── WALKTHROUGH.md                    ← step-by-step run guide
└── REFERENCE-PROJECT-STRUCTURE.md    ← Go/Python structure reference
```

## Interview Tips

1. **Start with the hard part:** "The interesting problem here is seat booking concurrency, not search."
2. **Say `SET NX EX` by name** — shows you know the tool, not just the concept.
3. **Draw the saga state machine** before they ask — interviewers love concurrency diagrams.
4. **Bring up the TTL race condition** proactively — "what if payment completes as the lock expires?"
5. **City = shard key** is the natural "how do you scale?" answer.
6. **Two layers of defense** (Redis + DB UNIQUE) — shows you think about edge cases.
7. **Know the numbers:** ~42 bookings/sec at peak, Redis handles it easily → bottleneck is correctness, not throughput.
