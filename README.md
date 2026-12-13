# System Design — Learning Repo

Learning system design by building. Each topic gets runnable code, not just theory.

## Projects

| Project | What | Language | Infra Needed |
|---------|------|----------|-------------|
| [unique-id-generator](unique-id-generator/) | Snowflake IDs, UUID benchmarks, clock drift | Python + Go | None |
| [url-shortener](url-shortener/) | Base62, caching, consistent hashing, CDN sim | Python | Redis (Docker) |
| [elevator-system](elevator-system/) | Dispatch strategies, concurrency, race detector | Python + Go | None |
| [book-my-show](book-my-show/) | Seat locking (Redis SET NX), booking saga | Go | Redis (Docker) |
| [chess](chess/) | OOP patterns: polymorphism, template method | Python | None |
| [notification-system](notification-system/) | Channels, retry, circuit breaker, rate limiting | Python + Go | None; Redis + Kafka (Docker) for `production.py` |
| [Rate Limiter](Rate%20Limiter/) | Token bucket and strategy interface (in progress) | Python | None |
| [Distributed Key Value](Distributed%20Key%20Value/) | Dynamo-style store: phase plan and learning log (started) | Docs only | None |
| [go-learning](go-learning/) | Go basics: variables, goroutines, closures | Go | None |

## Quick Start

```bash
# No-dependency projects — just run:
cd unique-id-generator && python 02_snowflake.py
cd chess && python test_chess.py
cd elevator-system && uv run python main.py

# Projects needing Redis:
cd book-my-show && docker compose up -d && go run ./cmd/seat-lock-demo/
cd url-shortener && docker compose up -d && python 03_caching.py

# Go examples:
cd go-learning/02_goroutines && go run 02_goroutines.go
cd unique-id-generator/go-stress && go run main.go
```

## Setup

### Python (uv)

[uv](https://docs.astral.sh/uv/) is a fast Python package manager.

```bash
pip install uv          # install uv

# Most projects are stdlib-only — plain python works:
python unique-id-generator/02_snowflake.py

# When a project has deps (url-shortener):
cd url-shortener
uv sync                 # install deps from pyproject.toml
uv run python 03_caching.py
```

### Go

```bash
go run file.go          # compile + run
go test -race ./...     # run tests with race detector
```

## Running Tests

```bash
# Chess — 10 tests (moves, check, checkmate, stalemate, Scholar's mate)
cd chess && python test_chess.py

# Unique ID Generator — Snowflake uniqueness + thread safety
cd unique-id-generator && python test_snowflake.py

# URL Shortener
cd url-shortener && uv run python test_shortener.py

# Rate Limiter: token bucket
cd "Rate Limiter/python" && uv run pytest

# Book My Show — seat lock races + TTL + safe release (needs Redis)
cd book-my-show && go test -race ./... -v

# Go stress test — 1M IDs, 0 duplicates under real parallelism
cd unique-id-generator/go-stress && go run main.go
```

## Restoring After Decompression

If you pulled this from a zip/archive, venvs were removed. Restore per-project:

```bash
cd <project>
uv sync    # recreates .venv from pyproject.toml
```

Go projects need no restoration — `go run` fetches deps automatically.

## Project Structure

```
SD/
├── README.md                 ← you are here
├── SD-PROGRESS.md            ← tracks topics covered
├── CLAUDE.md                 ← repo conventions
├── unique-id-generator/      ← Snowflake IDs
├── url-shortener/            ← Bitly-style shortener
├── elevator-system/          ← Multi-elevator dispatch
├── book-my-show/             ← Ticket booking (Go)
├── chess/                    ← Chess LLD
├── notification-system/      ← Notification infra
├── Rate Limiter/             ← Rate limiter (in progress)
├── Distributed Key Value/    ← Key-value store plan (started)
├── learning-log/             ← Notes on standalone topics
└── go-learning/              ← Go language basics
```
