/*
Step 9: Go Stress Test — prove Snowflake works under REAL parallelism.

Why Go and not Python?
  Python's GIL = only one thread runs at a time. It's faking parallelism.
  Go goroutines = real OS threads, truly running simultaneously on multiple CPU cores.
  If our Snowflake has a concurrency bug, Go will find it. Python might not.

Run: go run main.go
*/
package main

import (
	"fmt"
	"sync"
	"sync/atomic"
	"time"
)

const (
	customEpoch    = 1577836800000
	timestampBits  = 41
	dcBits         = 5
	machineBits    = 5
	sequenceBits   = 12
	maxSequence    = (1 << sequenceBits) - 1 // 4095
	machineShift   = sequenceBits                          // 12
	dcShift        = sequenceBits + machineBits             // 17
	timestampShift = sequenceBits + machineBits + dcBits    // 22
)

// Snowflake generator — one per machine.
//
// Unlike Python where you just say `class Foo:`, Go uses a struct.
// Fields are typed explicitly. sync.Mutex is zero-initialized (unlocked).
// No __init__ needed — zero values are usable.
type Snowflake struct {
	mu            sync.Mutex // Python: self.lock = threading.Lock()
	datacenterID  int64
	machineID     int64
	sequence      int64
	lastTimestamp int64
}

// Constructor. Go doesn't have __init__, you write a plain function that
// returns a pointer (&Snowflake{...}).
// *Snowflake = "pointer to Snowflake" = Python's normal object reference.
func NewSnowflake(dc, machine int64) *Snowflake {
	return &Snowflake{
		datacenterID:  dc,
		machineID:     machine,
		lastTimestamp: -1,
	}
}

func nowMs() int64 {
	return time.Now().UnixMilli() // Python: int(time.time() * 1000)
}

// (s *Snowflake) = "this method belongs to Snowflake, s = self"
// Returns (int64, error) — Go has no exceptions. Functions return errors
// explicitly. Caller checks: if err != nil { handle it }
func (s *Snowflake) Generate() (int64, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	// defer = "run this when function exits, no matter what"
	// Same as Python's `with self.lock:` — guarantees unlock even on error.

	now := nowMs() - customEpoch
	// := creates a NEW variable. = reassigns an EXISTING one.
	// Using := on an existing var = compile error. Python's = does both.

	if now < s.lastTimestamp {
		// Return 0 and an error. Caller decides what to do.
		// Python equivalent: raise RuntimeError(...)
		return 0, fmt.Errorf("clock moved backward by %dms", s.lastTimestamp-now)
	}

	if now == s.lastTimestamp {
		s.sequence = (s.sequence + 1) & maxSequence
		if s.sequence == 0 {
			// Go has NO while keyword. `for condition {}` = while loop.
			for now <= s.lastTimestamp {
				now = nowMs() - customEpoch
			}
		}
	} else {
		s.sequence = 0
	}

	s.lastTimestamp = now

	id := (now << timestampShift) |
		(s.datacenterID << dcShift) |
		(s.machineID << machineShift) |
		s.sequence

	return id, nil // nil = Python's None. "No error."
}

func main() {
	fmt.Println("=== Go Snowflake Stress Test ===")
	fmt.Println("Real parallelism — goroutines on multiple CPU cores\n")

	// --- Test 1: Single generator, 10 goroutines, 100K IDs each ---
	fmt.Println("--- Test 1: 10 goroutines x 100K IDs (single generator) ---\n")

	gen := NewSnowflake(1, 7)
	numGoroutines := 10
	idsPerGoroutine := 100_000
	totalExpected := numGoroutines * idsPerGoroutine

	// [][]int64 = list of lists of int64. Python: list[list[int]]
	// make() = allocate. make([][]int64, 10) = 10 empty slots.
	results := make([][]int64, numGoroutines)

	// WaitGroup = a counter. Add(1) means "one more thing to wait for".
	// Done() decrements it. Wait() blocks until counter hits 0.
	// Python has no equivalent — you'd use thread.join() on each thread.
	var wg sync.WaitGroup

	// atomic.Int64 = a thread-safe counter. Multiple goroutines can call
	// .Add(1) simultaneously without a lock. The CPU guarantees no lost updates.
	var errorCount atomic.Int64

	start := time.Now()

	for g := 0; g < numGoroutines; g++ {
		wg.Add(1) // "one more goroutine to wait for"

		// `go func(args) { body }(values)` = launch a goroutine.
		//
		// IMPORTANT: we pass `g` as argument `idx` — NOT captured from outer scope.
		// Without this, all 10 goroutines share the same `g` variable, and by the
		// time they run, g=10 for all of them. Same bug exists in Python lambdas:
		//   BAD:  Thread(target=lambda: use(g))       # all see g=9
		//   GOOD: Thread(target=lambda idx=g: use(idx))
		go func(idx int) {
			defer wg.Done() // "signal done when this goroutine exits"

			// make([]int64, 0, N) = empty list with capacity N pre-allocated.
			// Python: list() — but Python can't pre-allocate.
			local := make([]int64, 0, idsPerGoroutine)
			for i := 0; i < idsPerGoroutine; i++ {
				// Go returns (value, error) instead of throwing exceptions.
				// You MUST check err. Ignoring it = bugs hiding silently.
				id, err := gen.Generate()
				if err != nil {
					errorCount.Add(1)
					continue
				}
				// append() returns a NEW slice. Must reassign.
				// Python: local.append(id) modifies in place.
				local = append(local, id)
			}
			results[idx] = local
		}(g)
	}

	wg.Wait() // Block until all goroutines call Done(). Python: t.join()
	elapsed := time.Since(start)

	// Check uniqueness — map[int64]bool is like Python's set()
	// If seen[id] is not set, Go returns false (zero value for bool).
	seen := make(map[int64]bool, totalExpected)
	dupes := 0
	total := 0
	// range = iterate. Returns (index, value). _ discards the index.
	// Python: for batch in results (Python doesn't give index by default)
	for _, batch := range results {
		for _, id := range batch {
			if seen[id] {
				dupes++
			}
			seen[id] = true
			total++
		}
	}

	fmt.Printf("  Generated:  %d IDs\n", total)
	fmt.Printf("  Duplicates: %d\n", dupes)
	fmt.Printf("  Errors:     %d\n", errorCount.Load()) // .Load() reads the atomic value
	fmt.Printf("  Time:       %v\n", elapsed) // %v = "print any type nicely"
	fmt.Printf("  Throughput: %s IDs/sec\n", formatNum(float64(total)/elapsed.Seconds()))

	if dupes == 0 {
		fmt.Println("  PASS: Zero duplicates under real parallel load")
	} else {
		fmt.Println("  FAIL: Duplicates found!")
	}

	// --- Test 2: Multiple generators (simulating multiple machines) ---
	// Each machine has its own lock — they never block each other.
	// That's why Test 2 is ~4x faster than Test 1.
	fmt.Println("\n--- Test 2: 4 machines x 250K IDs (parallel generators) ---\n")

	// []*Snowflake = "list of pointers to Snowflake". Python: list[Snowflake]
	machines := []*Snowflake{
		NewSnowflake(1, 1),
		NewSnowflake(1, 2),
		NewSnowflake(2, 1),
		NewSnowflake(2, 2),
	}
	idsPerMachine := 250_000

	machineResults := make([][]int64, len(machines))
	var wg2 sync.WaitGroup

	start = time.Now() // = not := because `start` already exists

	// range over machines gives (index, value).
	// Python: for i, m in enumerate(machines)
	for i, m := range machines {
		wg2.Add(1)
		go func(idx int, gen *Snowflake) {
			defer wg2.Done()
			local := make([]int64, 0, idsPerMachine)
			for j := 0; j < idsPerMachine; j++ {
				// _ ignores the error. Only OK in tests where we know it won't error.
				id, _ := gen.Generate()
				local = append(local, id)
			}
			machineResults[idx] = local
		}(i, m) // pass both i and m to avoid closure bug
	}

	wg2.Wait()
	elapsed = time.Since(start)

	seen2 := make(map[int64]bool, len(machines)*idsPerMachine)
	dupes2 := 0
	total2 := 0
	for _, batch := range machineResults {
		for _, id := range batch {
			if seen2[id] {
				dupes2++
			}
			seen2[id] = true
			total2++
		}
	}

	fmt.Printf("  Generated:  %d IDs across 4 machines\n", total2)
	fmt.Printf("  Duplicates: %d\n", dupes2)
	fmt.Printf("  Time:       %v\n", elapsed)
	fmt.Printf("  Throughput: %s IDs/sec\n", formatNum(float64(total2)/elapsed.Seconds()))

	if dupes2 == 0 {
		fmt.Println("  PASS: Zero collisions across machines")
	} else {
		fmt.Println("  FAIL: Cross-machine collision!")
	}
}

// float64(total) = type cast. Go won't auto-convert int to float.
// Python does this silently: 10 / 3.0 = 3.33. Go: int / float = compile error.
func formatNum(n float64) string {
	if n >= 1_000_000 {
		// Sprintf = f-string that returns a string instead of printing.
		return fmt.Sprintf("%.1fM", n/1_000_000)
	}
	if n >= 1_000 {
		return fmt.Sprintf("%.0fK", n/1_000)
	}
	return fmt.Sprintf("%.0f", n)
}
