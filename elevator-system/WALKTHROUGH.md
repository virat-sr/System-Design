# Elevator System -- Walkthrough

## Setup

```bash
cd C:\Dev\learning\SD\elevator-system
uv sync
```

## Run Commands

| Phase | What | Command |
|-------|------|---------|
| 1 | Models + State machine | `uv run python models.py` |
| 2 | FCFS vs SCAN vs LOOK | `uv run python strategies.py` |
| 3 | Multi-elevator dispatch | `uv run python controller.py` |
| 4 | Concurrency (Go) | See below |
| 5 | Failure modes | `uv run python failures.py` |
| 6 | Interactive sim | `uv run python main.py` |

## Phase 4: Concurrency (Go)

Go is used for concurrency because it has real parallelism (no GIL).

```bash
cd concurrency-go

# Safe demo — per-elevator mutex, snapshot pattern
go run .

# No-lock demo — see real race conditions (WILL CRASH)
go run . -nolock

# Go's race detector — catches all races with stack traces
go run -race . -nolock
```
