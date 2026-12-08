# Book My Show — System Design Plan

> **Language:** Go + Redis (Docker) + SQLite
> **Started:** 2026-12-07 | **Completed:** 2026-12-09

---

## Phase 1: Seat Locking (the hard problem)

### Concepts
- [x] Why this is different from URL shortener (write contention vs read scaling)
- [x] Redis `SET NX EX` — atomic lock with TTL
- [x] Lua script for safe release (only holder can unlock)
- [x] TTL for abandoned sessions
- [x] DB UNIQUE constraint as final safety net

### Code
- [x] `internal/seatlock/seatlock.go` — SeatLocker package (HoldSeat, ReleaseSeat, ConfirmSeat, PrintSeatMap)
- [x] `cmd/seat-lock-demo/main.go` — interactive: pick user, hold/release seats, see map
- [x] `internal/seatlock/seatlock_test.go` — race condition (50 goroutines), TTL expiry, safe release

---

## Phase 2: Booking Saga (state machine + rollback)

### Concepts
- [x] Booking as a state machine: PENDING → SEATS_LOCKED → PAYMENT_PROCESSING → CONFIRMED / FAILED
- [x] Saga pattern — why not a single DB transaction (payment gateway is external)
- [x] Compensating actions on failure (release seats, refund)
- [x] Idempotency keys — retry-safe payment
- [x] The TTL-vs-payment race condition and how to handle it
- [x] Seat categories + pricing (VIP/Premium/Standard)
- [x] Cancellation with timed refund policy (100%/50%/0%)
- [x] DB UNIQUE constraint as interactive demo (force-double command)

### Code
- [x] `internal/domain/models.go` — Movie, Hall, Seat, Show, Booking, SeatCategory, BookingStatus
- [x] `internal/booking/saga.go` — Saga orchestrator (lock → pay → DB confirm / rollback)
- [x] `internal/booking/cancellation.go` — TimedRefundPolicy
- [x] `internal/payment/payment.go` — Gateway interface + MockGateway (Strategy pattern)
- [x] `internal/store/store.go` — SQLite with UNIQUE(show_id, seat_id) safety net
- [x] `cmd/booking-flow-demo/main.go` — interactive: book, book-fail, cancel, race, ttl-demo, force-double, concurrent

---

## Phase 3: Documentation

- [x] `README.md` — full system design (architecture, schema, API, deep dives, trade-offs)
- [x] `WALKTHROUGH.md` — step-by-step run guide
- [x] `LEARNING-LOG.md` — all Q&A, design patterns, references, interview tips
- [x] `REFERENCE-PROJECT-STRUCTURE.md` — Go/Python production structure
- [x] Update `SD-PROGRESS.md`

---

## Key Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Seat lock | Redis SET NX + TTL | Fast, atomic, auto-expires |
| Safe release | Lua script | Atomic check-and-delete, prevents wrong-user release |
| Booking flow | Saga (not 2PC) | Payment gateway is external, can't hold DB txn open |
| Double-booking prevention | Redis NX + DB UNIQUE | Two layers: fast gate + safety net |
| Language | Go | Real parallelism for concurrency demos (no GIL) |
| Payment/Cancellation | Strategy interfaces | Swap mock for real without changing saga code |
| DB | SQLite | Lightweight, demonstrates UNIQUE constraint, no server needed |
