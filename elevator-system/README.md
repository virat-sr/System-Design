# Elevator System (LLD + Concurrency)

Multi-elevator dispatch with scheduling strategies. Python for logic, Go for real concurrency demos.

## Run

```bash
cd elevator-system

# Phase 1 — State machine (IDLE → MOVING_UP → DOOR_OPEN → ...)
uv run python models.py

# Phase 2 — Scheduling: FCFS vs SCAN vs LOOK side-by-side
uv run python strategies.py

# Phase 3 — Multi-elevator dispatch (nearest-idle assignment)
uv run python controller.py

# Phase 5 — Failure modes (door jam, overload, emergency)
uv run python failures.py

# Phase 6 — Interactive sim: press buttons, watch elevators move
uv run python main.py
```

### Go Concurrency (Phase 4)

```bash
cd concurrency-go

# Safe demo — per-elevator mutex, snapshot pattern
go run .

# No-lock demo — see real race conditions (WILL crash)
go run . -nolock

# Go race detector — catches races with stack traces
go run -race . -nolock
```

## What Each File Does

| File | What | Key Concept |
|------|------|-------------|
| `models.py` | ElevatorState enum, Elevator, Request | State machine + enums |
| `strategies.py` | FCFS, SCAN, LOOK scheduling | Strategy pattern — same interface, different algorithms |
| `controller.py` | Multi-elevator dispatcher | Nearest-idle assignment, request queue |
| `failures.py` | Door jam, overload, emergency stop | Failure simulation + graceful degradation |
| `main.py` | Interactive terminal sim | Tie it all together |
| `concurrency-go/main.go` | Go version with real parallelism | Mutex, goroutines, race detector, snapshot reads |

## What It Demonstrates

- **SCAN vs LOOK vs FCFS**: SCAN goes to end of range; LOOK reverses at last request → fewer wasted trips
- **Go race detector**: Shows exactly what breaks without locks (data races on floor/direction)
- **Snapshot pattern**: Copy elevator state before reading → no lock held during display
