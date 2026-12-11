# Elevator System -- System Design Plan

> **Language:** Python + Go (concurrency)
> **Started:** 2026-12-11 | **Completed:** 2026-12-12

---

## Phase 1: Core Models + State Machine

### Concepts
- [x] Why elevator scheduling is a real CS problem (disk scheduling parallel)
- [x] Direction enum, ElevatorState enum with valid transitions
- [x] State machine -- which transitions are legal and why
- [x] Single elevator model: floor, direction, destinations

### Code
- [x] `models.py` -- enums, Elevator class, state transitions, demo

---

## Phase 2: Scheduling Strategies -- FCFS, SCAN, LOOK

### Concepts
- [x] FCFS -- why naive ordering kills performance
- [x] SCAN -- the disk-head analogy, sweep to extremes
- [x] LOOK -- smarter reversal, only go as far as farthest request
- [x] Step-by-step worked examples with floor numbers
- [x] Travel cost formulas for each strategy

### Code
- [x] `strategies.py` -- SchedulingStrategy protocol, FCFS, SCAN, LOOK implementations
- [x] Single-elevator simulation with each strategy

---

## Phase 3: Multi-Elevator Dispatch

### Concepts
- [x] The dispatch problem: which elevator answers a hall call?
- [x] Dispatch scoring formula (direction alignment + distance)
- [x] IDLE penalty, opposite-direction penalty
- [x] Anti-starvation: age-based urgency boost
- [x] Worked example: scoring 3 elevators for one request

### Code
- [x] `controller.py` -- ElevatorController, SimpleDispatch, PathAwareDispatch

---

## Phase 4: Concurrency (Go)

### Concepts
- [x] Why global lock kills throughput
- [x] Per-elevator mutex
- [x] Snapshot pattern -- deadlock-free dispatch
- [x] Race conditions: map crash, floor skip, ghost destination

### Code
- [x] `concurrency-go/main.go` -- SafeElevator + UnsafeElevator
- [x] go run . (safe) / go run . -nolock (race demo)

---

## Phase 5: Failure Modes + Production Reality

### Concepts
- [x] Erratic bouncing, floor starvation, convoy effect
- [x] Emergency mode -- state guard on add_destination
- [x] Zoning (fixed + dynamic) for convoy effect
- [x] Boarding cap for slow-trip prevention

### Code
- [x] `failures.py` -- ZonedElevator, CappedElevator, emergency, starvation

---

## Phase 6: Interactive Simulation + Documentation

### Code
- [x] `main.py` -- ASCII visualization, tick-by-tick, interactive commands
- [x] `WALKTHROUGH.md`, `LEARNING-LOG.md`
- [x] Update `SD-PROGRESS.md`

---

## Key Design Decisions

| Decision | Choice | Why |
|----------|--------|-----|
| Scheduling | LOOK over SCAN | No empty sweeps to extremes |
| Dispatch | Simple + PathAware | Simple is fast; PathAware catches free pickups |
| Concurrency | Go + per-elevator mutex | Real parallelism, no GIL masking races |
| Starvation | Age-urgency boost | SLA guarantee for distant floors |
| State | Enum state machine | Valid transitions only, emergency guard |
| Strategy swap | Protocol/Strategy pattern | A/B test, runtime swap |
| Convoy | Zoning + boarding cap | Adjacent floors per elevator + fewer stops per trip |
