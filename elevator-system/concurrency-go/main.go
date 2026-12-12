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

// ====================================================================
// main
// ====================================================================

func main() {
	nolock := flag.Bool("nolock", false, "run without locks to demonstrate race conditions")
	flag.Parse()

	if *nolock {
		runUnsafe()
	} else {
		runSafe()
	}
}

// ====================================================================
// UNSAFE DEMO
// ====================================================================

func runUnsafe() {
	fmt.Println("=== UNSAFE ELEVATOR (no locks) -- Go ===")
	fmt.Println()
	fmt.Println("Race conditions with REAL parallelism (no GIL to save you).")
	fmt.Println("Run with 'go run -race . -unsafe' to see Go's detector catch them.")
	fmt.Println()

	// --- Race 1: Floor skipping ---
	fmt.Println("--- Race 1: Floor skipping (5 goroutines, 1 elevator) ---")
	fmt.Println()

	var totalSkips int64
	var totalOvershoots int64

	for run := 0; run < 500; run++ {
		e := NewUnsafe(0, 20, 0)
		e.Dests[15] = true

		var mu sync.Mutex
		history := []int{}

		var wg sync.WaitGroup
		for g := 0; g < 5; g++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for i := 0; i < 20; i++ {
					e.MoveStep()
					mu.Lock()
					history = append(history, e.Floor)
					mu.Unlock()
				}
			}()
		}
		wg.Wait()

		for i := 1; i < len(history); i++ {
			if abs(history[i]-history[i-1]) > 1 {
				atomic.AddInt64(&totalSkips, 1)
			}
			if history[i] >= 20 || history[i] < 0 {
				atomic.AddInt64(&totalOvershoots, 1)
			}
		}
	}

	fmt.Printf("  Floor skips:  %d (across 500 runs)\n", totalSkips)
	fmt.Printf("  Overshoots:   %d (past building boundary)\n", totalOvershoots)
	if totalSkips > 0 || totalOvershoots > 0 {
		fmt.Println("  CONFIRMED: Real races detected!")
		fmt.Println()
		fmt.Println("  What happened:")
		fmt.Println("    Goroutine A: tmp = floor  (reads 5)")
		fmt.Println("    Goroutine B: tmp = floor  (also reads 5)")
		fmt.Println("    Goroutine A: floor = 5+1  (writes 6)")
		fmt.Println("    Goroutine B: floor = 5+1  (ALSO writes 6, should be 7)")
		fmt.Println("    Floor 7 skipped. Passenger waiting there: stranded.")
	} else {
		fmt.Println("  Timing-dependent. Run with -race flag to prove races exist.")
	}
	fmt.Println()

	// --- Race 2: Ghost destination ---
	fmt.Println("--- Race 2: Ghost destination (add during move) ---")
	fmt.Println()

	var ghostCount int64

	for run := 0; run < 500; run++ {
		e := NewUnsafe(0, 20, 0)
		e.Dests[5] = true

		var wg sync.WaitGroup

		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := 0; i < 20; i++ {
				e.MoveStep()
				time.Sleep(10 * time.Microsecond)
			}
		}()

		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := 0; i < 100; i++ {
				e.Dests[5] = true // keep re-adding floor 5
			}
		}()

		wg.Wait()

		if e.Floor > 5 && e.Dests[5] {
			atomic.AddInt64(&ghostCount, 1)
		}
	}

	fmt.Printf("  Ghost destinations: %d/500 runs\n", ghostCount)
	if ghostCount > 0 {
		fmt.Println("  CONFIRMED: Floor re-added after elevator passed it.")
		fmt.Println("  Elevator will U-turn back to serve nobody.")
	}
	fmt.Println()

	// --- Race 3: Concurrent map access ---
	fmt.Println("--- Race 3: Concurrent map read+write ---")
	fmt.Println()
	fmt.Println("  Run: go run -race . -unsafe")
	fmt.Println("  Go's race detector will report: WARNING: DATA RACE")
	fmt.Println("  Without -race, this often crashes with:")
	fmt.Println("    fatal error: concurrent map writes")
	fmt.Println("  (a runtime-level kill, not a recoverable panic)")
}

// ====================================================================
// SAFE DEMO
// ====================================================================

func runSafe() {
	fmt.Println("=== SAFE ELEVATOR (per-elevator mutex) -- Go ===")
	fmt.Println()

	// --- Test 1: 100 goroutines dispatching concurrently ---
	fmt.Println("--- Test 1: 100 goroutines dispatching to 3 elevators ---")
	fmt.Println()

	elevators := []*SafeElevator{
		NewSafe(0, 20, 0),
		NewSafe(1, 20, 10),
		NewSafe(2, 20, 19),
	}

	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func(floor int) {
			defer wg.Done()
			// Dispatch via snapshot -- no lock contention across elevators
			best := elevators[0]
			bestDist := math.MaxInt
			for _, e := range elevators {
				f, _ := e.Snapshot()
				if abs(f-floor) < bestDist {
					bestDist = abs(f - floor)
					best = e
				}
			}
			best.AddDestination(floor % 20)
		}(i)
	}

	start := time.Now()
	wg.Wait()
	elapsed := time.Since(start)

	fmt.Printf("  100 dispatches in %v\n", elapsed)
	for _, e := range elevators {
		e.mu.Lock()
		fmt.Printf("  Elevator %d: floor=%d, %d destinations\n", e.ID, e.Floor, len(e.Dests))
		e.mu.Unlock()
	}
	fmt.Println()

	// --- Test 2: Move + dispatch simultaneously ---
	fmt.Println("--- Test 2: 50 movers + 50 adders on same elevator ---")
	fmt.Println()

	e := NewSafe(0, 20, 0)
	e.AddDestination(15)

	var wg2 sync.WaitGroup
	for i := 0; i < 50; i++ {
		wg2.Add(1)
		go func() {
			defer wg2.Done()
			for j := 0; j < 20; j++ {
				e.MoveStep()
				time.Sleep(time.Microsecond)
			}
		}()
	}
	for i := 0; i < 50; i++ {
		wg2.Add(1)
		go func(f int) {
			defer wg2.Done()
			for j := 0; j < 20; j++ {
				e.AddDestination((f + j) % 20)
				time.Sleep(time.Microsecond)
			}
		}(i)
	}
	wg2.Wait()

	fmt.Println("  0 crashes. 100 goroutines x 20 ops = 2000 concurrent operations.")
	fmt.Println()

	// --- Test 3: Floor-skip check ---
	fmt.Println("--- Test 3: Floor-skip check (5 goroutines moving 1 elevator) ---")
	fmt.Println()

	e2 := NewSafe(0, 30, 0)
	e2.AddDestination(20)

	var history []int

	var wg3 sync.WaitGroup
	for i := 0; i < 5; i++ {
		wg3.Add(1)
		go func() {
			defer wg3.Done()
			for j := 0; j < 15; j++ {
				e2.MoveStep()
				e2.mu.Lock()
				history = append(history, e2.Floor)
				e2.mu.Unlock()
			}
		}()
	}
	wg3.Wait()

	skips := 0
	for i := 1; i < len(history); i++ {
		if abs(history[i]-history[i-1]) > 1 {
			skips++
		}
	}

	show := 20
	if len(history) < show {
		show = len(history)
	}
	fmt.Printf("  Floor history (first %d): %v\n", show, history[:show])
	fmt.Printf("  Skips: %d\n", skips)
	if skips == 0 {
		fmt.Println("  CONFIRMED: Per-elevator mutex prevents all floor skips.")
	}
	fmt.Println()
	fmt.Println("Verify with Go's race detector: go run -race .")
}
