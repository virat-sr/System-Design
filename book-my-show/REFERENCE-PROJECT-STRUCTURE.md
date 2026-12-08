# Production Project Structure — Go & Python

## Go

```
project/
├── cmd/                          ← one binary per subfolder
│   ├── booking-service/
│   │   └── main.go               ← thin: parse config → wire deps → start server
│   ├── seat-service/
│   │   └── main.go
│   └── worker/
│       └── main.go               ← background jobs
│
├── internal/                      ← compiler-enforced private (Go 1.4+)
│   ├── seatlock/
│   │   ├── seatlock.go            ← business logic
│   │   └── seatlock_test.go       ← tests next to code
│   ├── booking/
│   │   ├── saga.go
│   │   ├── model.go
│   │   └── saga_test.go
│   ├── payment/
│   │   ├── gateway.go             ← interface
│   │   ├── stripe.go              ← real implementation
│   │   └── mock.go                ← test double
│   └── config/
│       └── config.go              ← env vars, all settings in one place
│
├── pkg/                           ← reusable by other repos (rare, skip if unsure)
│
├── api/                           ← HTTP handlers + routes (thin layer)
│   ├── handler/
│   │   ├── booking.go
│   │   └── seat.go
│   └── router.go
│
├── migrations/
│   ├── 001_create_tables.up.sql
│   └── 001_create_tables.down.sql
│
├── docker-compose.yml
├── Dockerfile
├── Makefile
├── go.mod
└── go.sum
```

### Go Rules

| Rule | Why |
|------|-----|
| `internal/` for all business logic | Compiler prevents outside modules from importing it |
| `cmd/` main.go is thin | Only wires dependencies. No business logic. |
| `pkg/` only if other repos import it | Most teams skip this — `internal/` for everything |
| Short package names, no underscores | `seatlock` not `seat_lock`, `booking` not `booking_service` |
| No stuttering | `seatlock.New()` not `seatlock.NewSeatLocker()` |
| Tests beside code | `seatlock_test.go` next to `seatlock.go` |
| `api/` is a delivery mechanism | Handlers call `internal/`. Swap HTTP for gRPC without touching business code. |

### Go Naming

- Package names: one lowercase word (`seatlock`, `booking`, `config`)
- Exported: `HoldSeat`, `BookingSaga` (uppercase)
- Unexported: `newLocker`, `buildKey` (lowercase)
- Local vars: short (`ctx`, `rdb`, `err`, `ok`)
- Interfaces: verb+er (`Reader`, `Locker`, `PaymentGateway`)

### Sources

- [Organizing Go Code (2014)](https://go.dev/talks/2014/organizeio.slide#1) — naming, package design principles
- [Standard Go Project Layout](https://github.com/golang-standards/project-layout) — modern `cmd/` + `internal/` structure
- `internal/` enforced by compiler since Go 1.4 (not in the 2014 talk)

---

## Python

```
project/
├── src/
│   └── book_my_show/              ← the importable package
│       ├── __init__.py
│       ├── api/                    ← HTTP layer (FastAPI/Flask)
│       │   ├── __init__.py
│       │   ├── routes.py
│       │   ├── booking_handler.py
│       │   └── seat_handler.py
│       ├── core/                   ← business logic (no framework deps)
│       │   ├── __init__.py
│       │   ├── booking_saga.py
│       │   ├── seat_locker.py
│       │   └── models.py
│       ├── infra/                  ← external service adapters
│       │   ├── __init__.py
│       │   ├── redis_client.py
│       │   ├── db.py
│       │   └── payment_gateway.py
│       └── config.py
│
├── tests/
│   ├── conftest.py
│   ├── test_seat_locker.py
│   ├── test_booking_saga.py
│   └── test_api/
│       └── test_booking_routes.py
│
├── migrations/
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── Makefile
└── uv.lock
```

### Python Rules

| Rule | Why |
|------|-----|
| `src/` layout | Prevents importing from project root instead of installed package |
| `core/` has zero framework imports | Business logic doesn't know about FastAPI. Testable without a server. |
| `infra/` wraps external stuff | Redis, DB, Stripe — behind interfaces. Mock in tests. |
| `api/` is thin | Parse request → call `core/` → format response. No logic. |
| Tests mirror `src/` | `test_seat_locker.py` tests `core/seat_locker.py` |

---

## The Universal Pattern

Both languages follow the same architecture:

```
┌─────────────────────────────────────────┐
│  cmd/ or api/        ← Entry + HTTP     │  Thin. Wires things.
├─────────────────────────────────────────┤
│  internal/ or core/  ← Business logic   │  THE code. No framework deps.
├─────────────────────────────────────────┤
│  infra/ or adapters  ← External stuff   │  Redis, DB, payment, email.
├─────────────────────────────────────────┤
│  config              ← Env vars         │  One place for all settings.
└─────────────────────────────────────────┘

Dependencies point inward. api/ → core/ ✅   core/ → api/ ❌
```
