# Book My Show — Step-by-Step Walkthrough

## Setup (once)

```bash
cd book-my-show

# Download Go dependencies
go mod tidy
```

**What this does:** Reads `go.mod`, downloads `go-redis` and its transitive deps into Go's module cache, writes `go.sum`.

### Start Redis

```bash
# Start Redis in Docker (background)
docker compose up -d

# Verify it's running
docker ps | grep book-my-show-redis
```

**What this does:** Starts Redis 7 on `localhost:6379`. The `volatile-ttl` eviction policy means when memory fills up, Redis evicts the keys with the shortest remaining TTL first — perfect for seat locks where expired holds should go first.

### Stop Redis (when done)

```bash
docker compose down
```

---

## Phase 1: Seat Locking

### The concept

This is the **signature problem** of ticket booking: many users racing for the same seat. Unlike the URL shortener (read-heavy, caching solves it), this is **write contention** — 200 users want to change the same seat from "available" to "mine."

**Solution:** Redis `SET seat:show1:A5 user42 NX EX 300`
- `NX` — only set if key does **not** exist (atomic lock — exactly 1 winner)
- `EX 300` — auto-expire in 300 seconds (handles abandoned sessions)

**Safe release:** A Lua script that checks ownership before deleting — prevents user B from accidentally releasing user A's lock.

### Run it

```bash
go run ./cmd/seat-lock-demo/
```

**Expected runtime:** ~3 seconds (Demo 2 sleeps 3s waiting for TTL to expire).

### What to look for

**Demo 1 — Race Condition (50 goroutines):**
- 50 goroutines fire simultaneously, all trying to lock seat A5
- Exactly 1 wins, 49 lose — this proves `SET NX` atomicity
- These are real parallel goroutines, not simulated threading

**Demo 2 — TTL Expiry:**
- `user_slow` locks seat B3 with a 2-second TTL
- `user_fast` tries immediately → rejected (lock exists)
- After 3 seconds, TTL expires → `user_fast` succeeds
- No cleanup code, no cron — Redis deleted the key automatically

**Demo 3 — Safe Release (Lua script):**
- `user_A` locks seat C7
- `user_B` tries to release it → fails (not the holder)
- `user_A` releases it → succeeds
- This prevents the bug where a late-running failure handler deletes someone else's lock

**Demo 4 — Seat Map:**
- ASCII grid showing locked vs available seats
- Visual confirmation of scattered bookings

### Key files

| File | What it does |
|------|-------------|
| `internal/seatlock/seatlock.go` | Business logic — `SeatLocker` struct with `HoldSeat`, `ReleaseSeat`, `ConfirmSeat`, `PrintSeatMap` |
| `cmd/seat-lock-demo/main.go` | Interactive demo — pick user, hold/release seats, see map |
| `docker-compose.yml` | Redis 7 with `volatile-ttl` eviction |

### Key Redis commands used

| Command | Purpose |
|---------|---------|
| `SET key value NX EX 300` | Atomic lock with TTL (the core primitive) |
| `GET key` | Check who holds a seat |
| `DEL key` | ❌ Unsafe release (don't use alone) |
| `EVAL lua_script` | ✅ Safe release — atomic check-and-delete via Lua |
| `TTL key` | Check remaining lock time |
| `SCAN` | Iterate keys for cleanup |

### Troubleshooting

| Problem | Fix |
|---------|-----|
| `Redis not reachable` | Run `docker compose up -d` and verify with `docker ps` |
| `port 6379 already in use` | Another Redis is running. Stop it: `docker stop <container>` |
| Build errors | Run `go mod tidy` to sync dependencies |

---

## Phase 2: Booking Saga

### The concept

Booking isn't just "grab the seat." It's a multi-step process that can fail at any point. You can't use a single DB transaction because the payment gateway is an external service — you can't hold a DB lock open while Stripe thinks for 3 seconds.

**Solution:** Saga pattern — a state machine where each step has a **compensating action** that undoes it on failure.

```
PENDING → SEATS_LOCKED → PAYMENT_PROCESSING → CONFIRMED
   ↓          ↓                ↓
 FAILED   LOCK_FAILED    PAYMENT_FAILED → SEATS_RELEASED
```

### Run it

```bash
go run ./cmd/booking-flow-demo/
```

### What to look for

**`book` command — Happy path:**
- Enter user ID and seats (e.g. `A5,A6,A7`)
- Watch each seat lock one by one
- Payment processes (simulated 0.5-2s latency)
- State transitions print: PENDING → SEATS_LOCKED → PAYMENT_PROCESSING → CONFIRMED

**`book-fail` command — Payment failure + rollback:**
- Seats lock successfully
- Payment fails (always)
- **Compensating action fires:** each locked seat is released
- State: PAYMENT_FAILED → CANCELLED
- Run `book` immediately after — those same seats are now available again

**`book-random` command — 30% failure rate:**
- Run several times to see both success and failure paths
- Watch how rollback only happens when payment fails

**`concurrent` command — Two users, same seats:**
- Alice and Bob both want seats D3, D4, D5
- Two goroutines race (real parallelism)
- One user locks all 3 seats, the other fails at some seat and rolls back
- Proves all-or-nothing: partial locks are cleaned up

### Key concepts demonstrated

| Concept | Where you see it |
|---------|-----------------|
| State machine | Status transitions printed with emoji |
| Compensating action | Seat release on payment failure |
| All-or-nothing locking | If 3rd seat fails, first 2 are released |
| Idempotency | Same booking ID on retry won't double-lock |
| Race condition handling | `concurrent` command — goroutines, not threads |

### Try this experiment

1. Open **two terminals**, both running `go run ./cmd/booking-flow-demo/`
2. In terminal 1: start `book` as `user_alice`, enter seats `A5,A6`
3. In terminal 2: start `book` as `user_bob`, enter seats `A5,A7`
4. See who wins seat A5. The loser's partial locks roll back.

This simulates real concurrent users on separate servers — both hitting the same Redis.

---

## Running Tests

```bash
# Run all tests with Go's race detector
go test -race ./... -v

# What the race detector does: instruments memory accesses at compile time
# and reports if two goroutines access the same variable without synchronization.
# This catches bugs you'd never find with manual testing.
```

| Test | What it proves |
|------|---------------|
| `TestRaceCondition` | 50 goroutines, exactly 1 winner (SET NX atomicity) |
| `TestTTLExpiry` | Lock auto-releases after TTL |
| `TestSafeRelease` | Wrong user can't release (Lua script) |
