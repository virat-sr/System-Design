# Elevator System -- Learning Log

> System Design Topic #4 | Python | Dec 2026
> Concepts: Scheduling algorithms, state machines, strategy pattern, dispatch scoring, concurrency

---

## Q&A Scorecard

| # | Topic | Question | Result | Notes |
|---|-------|----------|--------|-------|
| Q1 | Core concept | Why is elevator scheduling a CS problem? Disk parallel? | ~partial | Said process/memory scheduling. Correct category (resource scheduling) but missed the physical-position parallel to disk head seek. **Key: cost is proportional to physical distance, not equal for all.** |
| Q2 | Sweep principle | Elevator at 5 UP, dests={8,12}, new req floor 3 DOWN. Reverse or finish sweep? | pass | Correctly said finish UP sweep first, then come down. |
| Q3 | State machine | Which transitions are valid? MOVING_UP -> MOVING_DOWN? EMERGENCY? | pass | Got both: EMERGENCY from anywhere, no direct UP<->DOWN. |
| Q4 | Data structure | Why set for destinations, not queue? | ~partial | Said "no duplicates" which is correct but missed the bigger reason: **sorted order enables sweep scheduling**. Queue preserves insertion order = FCFS bouncing. |
| Q5 | SCAN vs LOOK | LOOK reversed at floor 8. SCAN would add how many extra floors? | pass | Correctly said 2 (8->9 and 9->8). |
| Q6 | Request types | Hall call vs cabin call -- why does the distinction matter? | ~partial | Said "hall call direction can vary." Close but flipped: **hall call carries direction (floor+UP/DOWN), cabin call is just a floor number**. Direction matters for dispatch scoring. |
| Q7 | FCFS waste | Trace FCFS path for floor 7 UP, dests=[12,3,9,1] | pass | Correctly described the zig-zag problem. Described LOOK path instead of tracing FCFS numbers, but identified the core issue. |
| Q8 | SCAN path | SCAN from floor 7 UP, dests={12,3,9,1}, 15-floor building | ~partial | Said 12->14->9->3->1->0. Missed that 9 is served BEFORE 12 on the UP sweep (9 < 12, elevator passes 9 first). **SCAN serves floors in sweep order, not arrival order.** |
| Q9 | Design pattern | What pattern lets you swap algorithms at runtime? | pass | Correctly identified Strategy pattern, referenced Book My Show. |
| Q10 | SCAN vs LOOK code | What's the difference when no destinations ahead? | pass | SCAN goes to top/bottom extreme. LOOK follows what's in the set. |
| Q11 | Dispatch intuition | 3 elevators, floor 8 UP -- which one? | pass | Good reasoning. Considered both distance and direction. Identified A as best pick, discussed C as alternative. |
| Q12 | IDLE penalty | Why +1 for IDLE elevators? | pass | Said startup cost -- getting from idle to moving state. |
| Q13 | Worked example | PathAware extra cost for floor 19 (A at 10, UP, dests={14,18}) | ~partial | Calculated total path (9) instead of **extra** cost (1). PathAware = new_travel - old_travel, not total travel. |
| Q14 | Anti-starvation | Understanding base, urgency, when it matters | pass | Understood more-negative-wins. Clarified that base = distance score before urgency. |
| Q15 | PathAware floor 2 | Extra cost for floor 2 from elevator A | ~partial | Said 2*20 penalty. Correct about direction penalty but missed the sweep cost (16 floors to reverse down). **Two components: sweep cost + direction penalty.** |
| Q16 | Race conditions | Two threads on same elevator -- what goes wrong? | pass | Identified concurrent access to destinations causing issues between operations. |
| Q17 | Global vs per-elevator lock | Why not one big lock? | pass | Said operations between elevators need independent securing. Key: unnecessary waiting -- E2 blocks while E1 moves even though they're independent. |
| Q18 | Dispatch deadlock | Per-elevator locks during dispatch scoring? | ~partial | Intuited contention but missed specific deadlock scenario: Thread A holds lock_A wants lock_B, Thread B holds lock_B wants lock_A. **Fix: snapshot pattern -- copy state briefly, score without locks.** |
| Q19 | RLock vs Lock | Why reentrant? | skipped | Moved to Go. Answer: if move_step (holding lock) calls add_destination (wants lock), regular Lock deadlocks on itself. RLock allows re-entry. |
| Q20 | Convoy effect | 200 people at floor 1, all going UP | pass | Suggested time-based priority for rush hours. Combined with zoning = production solution. |
| Q21 | Zoning tradeoffs | Which fix for production? | pass | Identified both zoning and boarding cap are needed. |
| Q22 | Fixed zoning downside | What if zones have uneven load? | pass | Said idle elevators in empty zones while other zones are overwhelmed. Fix: dynamic zoning. |

---

## Revision Cheat Sheet (Struggled Topics)

### 1. Disk scheduling parallel
Elevator = disk head. Both have **physical position**. Cost = movement distance. CPU scheduling is different -- switching between processes has equal cost regardless of "where" they are.

### 2. Sorted set, not queue
Queue = insertion order = FCFS bouncing. Set = sorted = sweep scheduling. The sort order IS the scheduling.

### 3. SCAN serves in sweep order
SCAN doesn't care about arrival order. Floor 9 is served before floor 12 when going UP because the elevator physically passes 9 first.

### 4. Hall call = floor + direction
Hall call: (floor, UP/DOWN) -- used by dispatch to match elevator direction.
Cabin call: just a floor number -- person is already inside.

### 5. PathAware = EXTRA cost, not total
`extra = travel_with_request - travel_without_request`
Floor between existing stops = 0 extra. Floor requiring reversal = huge extra.

### 6. PathAware score has two parts
1. **Sweep cost**: how many extra floors the elevator must physically travel
2. **Direction penalty**: 2 * total_floors if elevator arrives going wrong direction

### 7. Snapshot pattern for dispatch
Don't hold multiple elevator locks during scoring. Briefly lock each elevator, copy its state, unlock. Score the copies (no locks held). Lock only the winner to add destination. No two locks held simultaneously = no deadlock.

### 8. Dynamic zoning > fixed zoning
Fixed zoning wastes elevators in empty zones. Production systems activate/shift zones based on time of day + real-time request counts.

---

## Key Formulas

### Simple Dispatch Scoring
```
Same direction, ahead:     score = distance
IDLE:                       score = distance + 1
Opposite / already passed: score = distance + 2 * total_floors
```

### Anti-Starvation
```
age = current_tick - request.created_tick
urgency = max(0, (age - threshold) * weight)
final_score = base_score - urgency
```

### PathAware Dispatch
```
current_cost = sweep_cost(elevator.floor, direction, existing_destinations)
new_cost     = sweep_cost(elevator.floor, direction, existing_destinations + request.floor)
extra        = new_cost - current_cost + direction_penalty + idle_penalty
```

### LOOK Reversal
```
if direction == UP and no destination > current_floor: reverse
if direction == DOWN and no destination < current_floor: reverse
if no destinations: IDLE
```

---

## Design Patterns Used

| Pattern | Where | Why |
|---------|-------|-----|
| Strategy | SchedulingStrategy protocol (FCFS/SCAN/LOOK), DispatchStrategy (Simple/PathAware) | Swap algorithms at runtime without changing controller |
| State Machine | ElevatorState enum + VALID_TRANSITIONS | Prevent illegal transitions (no UP->DOWN direct) |
| Snapshot | ThreadSafeElevator.snapshot() | Deadlock-free dispatch scoring |
| Template Method | ZonedElevator/CappedElevator override add_destination | Extend behavior without changing base |

## Interview Tips

- **Open with the disk scheduling parallel** -- shows OS fundamentals knowledge
- **Draw the state machine first** -- interviewers love seeing valid transitions
- **LOOK > SCAN** -- explain why in one sentence: "no empty sweeps to extremes"
- **Dispatch scoring formula** -- write it on the board, walk through one example
- **Anti-starvation** -- mention unprompted, shows production thinking
- **Per-elevator lock, not global** -- immediate credibility on concurrency
- **Snapshot pattern** -- "how do you avoid deadlock in dispatch?" is a common follow-up
- **Convoy effect + zoning** -- shows you think about failure modes, not just happy path

## Commands for Quick Revision

```bash
cd C:\Dev\learning\SD\elevator-system

# Phase 1: State machine
uv run python models.py

# Phase 2: FCFS vs SCAN vs LOOK with numbers
uv run python strategies.py

# Phase 3: Dispatch scoring (Simple + PathAware)
uv run python controller.py

# Phase 4: Concurrency (Go)
cd concurrency-go && go run .          # safe
cd concurrency-go && go run . -nolock  # race conditions

# Phase 5: Failure modes
uv run python failures.py

# Phase 6: Interactive sim
uv run python main.py
```

## References
- Disk scheduling algorithms (FCFS, SCAN, LOOK): OS textbook parallel
- Strategy pattern: GoF -- swap algorithm at runtime without changing client
- State machine: valid transitions prevent illegal states (no UP->DOWN direct)
- Otis Compass / ThyssenKrupp TWIN: real-world dynamic zoning systems
- Go race detector: `go run -race .` for production race condition detection
