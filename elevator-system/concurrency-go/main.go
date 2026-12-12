// Phase 4: Concurrency in Go — real parallelism, real race conditions.
//
// Run:
//   go run .              -- safe demo (per-elevator mutex)
//   go run . -nolock      -- no-lock demo (floor skips, crashes)
//   go run -race .        -- Go's race detector on safe code (should report 0 races)
//   go run -race . -nolock -- Go's race detector catches all races
//
// Note: concurrent map write (the most dramatic crash) is shown via
// Go's -race flag. Without -race, Go's runtime often catches it as
// "fatal error: concurrent map writes" and kills the process.
package main

import (
	"flag"
	"fmt"
	"math"
	"sync"
	"sync/atomic"
	"time"
)

// -- Enums -----------------------------------------------------------

type Direction int

const (
	UP Direction = iota
	DOWN
)

func (d Direction) String() string {
	if d == UP {
		return "UP"
	}
	return "DOWN"
}

type ElevatorState int

const (
	IDLE ElevatorState = iota
	MOVING_UP
	MOVING_DOWN
)

func (s ElevatorState) String() string {
	switch s {
	case IDLE:
		return "IDLE"
	case MOVING_UP:
		return "MOVING_UP"
	case MOVING_DOWN:
		return "MOVING_DOWN"
	}
	return "?"
}

func abs(x int) int {
	if x < 0 {
		return -x
	}
	return x
}

// ====================================================================
// UNSAFE ELEVATOR — no locks
// ====================================================================

type UnsafeElevator struct {
	ID    int
	Floor int
	Total int
	State ElevatorState
	Dests map[int]bool
}

func NewUnsafe(id, total, start int) *UnsafeElevator {
	return &UnsafeElevator{
		ID: id, Floor: start, Total: total,
		State: IDLE, Dests: make(map[int]bool),
	}
}

func (e *UnsafeElevator) AddDestination(floor int) {
	e.Dests[floor] = true // NO LOCK
}

func (e *UnsafeElevator) MoveStep() {
	if e.State == IDLE {
		if len(e.Dests) == 0 {
			return
		}
		nearest, best := -1, math.MaxInt
		for d := range e.Dests {
			if abs(d-e.Floor) < best {
				best = abs(d - e.Floor)
				nearest = d
			}
		}
		if nearest > e.Floor {
			e.State = MOVING_UP
		} else {
			e.State = MOVING_DOWN
		}
	}

	if e.State == MOVING_UP {
		// RACE: read floor, context switch, write floor+1
		tmp := e.Floor
		e.Floor = tmp + 1 // another goroutine can read tmp too
	} else if e.State == MOVING_DOWN {
		tmp := e.Floor
		e.Floor = tmp - 1
	}

	delete(e.Dests, e.Floor)

	if e.State == MOVING_UP {
		any := false
		for d := range e.Dests {
			if d > e.Floor {
				any = true
				break
			}
		}
		if !any {
			e.State = IDLE
		}
	} else if e.State == MOVING_DOWN {
		any := false
		for d := range e.Dests {
			if d < e.Floor {
				any = true
				break
			}
		}
		if !any {
			e.State = IDLE
		}
	}
}

// ====================================================================
// SAFE ELEVATOR — per-elevator mutex
// ====================================================================

type SafeElevator struct {
	ID    int
	Floor int
	Total int
	State ElevatorState
	Dests map[int]bool
	mu    sync.Mutex // per-elevator lock
}

func NewSafe(id, total, start int) *SafeElevator {
	return &SafeElevator{
		ID: id, Floor: start, Total: total,
		State: IDLE, Dests: make(map[int]bool),
	}
}

func (e *SafeElevator) AddDestination(floor int) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.Dests[floor] = true
}

func (e *SafeElevator) MoveStep() int {
	e.mu.Lock()
	defer e.mu.Unlock()

	if e.State == IDLE {
		if len(e.Dests) == 0 {
			return -1
		}
		nearest, best := -1, math.MaxInt
		for d := range e.Dests {
			if abs(d-e.Floor) < best {
				best = abs(d - e.Floor)
				nearest = d
			}
		}
		if nearest > e.Floor {
			e.State = MOVING_UP
		} else {
			e.State = MOVING_DOWN
		}
	}

	if e.State == MOVING_UP {
		e.Floor++
	} else if e.State == MOVING_DOWN {
		e.Floor--
	}

	stopped := -1
	if e.Dests[e.Floor] {
		delete(e.Dests, e.Floor)
		stopped = e.Floor
	}

	if e.State == MOVING_UP {
		any := false
		for d := range e.Dests {
			if d > e.Floor {
				any = true
				break
			}
		}
		if !any {
			e.State = IDLE
		}
	} else if e.State == MOVING_DOWN {
		any := false
		for d := range e.Dests {
			if d < e.Floor {
				any = true
				break
			}
		}
		if !any {
			e.State = IDLE
		}
	}

	return stopped
}

// Snapshot: brief lock, copy, unlock. No lock held during scoring.
func (e *SafeElevator) Snapshot() (int, ElevatorState) {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.Floor, e.State
}
