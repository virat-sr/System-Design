/*
Go Learning — Part 2: Goroutines (the thing you didn't understand)

A goroutine is Go's way to run code in parallel.
Think of it as hiring another person to do work AT THE SAME TIME as you.

Python equivalent: threading.Thread(target=fn).start()
But goroutines are MUCH cheaper — you can run 100,000 of them easily.
Python threads are heavy (1MB stack each). Goroutines are light (~4KB).

Run: go run 02_goroutines.go
*/
package main

import (
	"fmt"
	"sync"
	"time"
)

func main() {
	example1_basic()
	example2_why_we_need_wait()
	example3_waitgroup()
	example4_the_closure_bug()
	example5_closure_bug_fixed()
	example6_real_world()
}

// ============================================================
// EXAMPLE 1: The simplest goroutine
// ============================================================
func example1_basic() {
	fmt.Println("\n=== Example 1: Basic goroutine ===\n")

	// Normal function call — runs NOW, blocks until done
	sayHello("sync") // prints immediately

	// Goroutine — runs IN THE BACKGROUND, doesn't block
	go sayHello("goroutine") // starts running, but main() continues immediately

	// Give the goroutine time to finish (hacky, we'll fix this in example 3)
	time.Sleep(100 * time.Millisecond)

	// What happened:
	//   1. sayHello("sync") ran and printed
	//   2. go sayHello("goroutine") STARTED but main() didn't wait
	//   3. time.Sleep gave it time to finish
	//
	// The `go` keyword is literally just: "run this function, but don't wait for it"
}

func sayHello(from string) {
	fmt.Println("  Hello from", from)
}

// ============================================================
// EXAMPLE 2: Why we need to wait
// ============================================================
func example2_why_we_need_wait() {
	fmt.Println("\n=== Example 2: What happens WITHOUT waiting ===\n")

	// If main() exits, ALL goroutines die immediately.
	// Even if they haven't finished.

	go func() {
		// This is an ANONYMOUS function launched as a goroutine.
		// Python equivalent: Thread(target=lambda: print("...")).start()
		time.Sleep(50 * time.Millisecond)
		fmt.Println("  You might never see this!")
	}() // <-- the () at the end CALLS the function. Without it, nothing runs.

	fmt.Println("  Main continues immediately (goroutine is running in background)")
	time.Sleep(100 * time.Millisecond) // wait so we can see the output

	// In a real program, you'd use sync.WaitGroup (next example)
	// instead of time.Sleep.
}

// ============================================================
// EXAMPLE 3: WaitGroup — the proper way to wait
// ============================================================
func example3_waitgroup() {
	fmt.Println("\n=== Example 3: WaitGroup (proper waiting) ===\n")

	// WaitGroup is like a counter:
	//   wg.Add(1)  → "one more thing to wait for"
	//   wg.Done()  → "one thing finished"
	//   wg.Wait()  → "block here until counter reaches 0"
	//
	// Analogy: restaurant kitchen
	//   Add(1)  = "one more order placed"
	//   Done()  = "one order served"
	//   Wait()  = "wait until all orders are served"

	var wg sync.WaitGroup

	for i := 1; i <= 3; i++ {
		wg.Add(1) // "one more goroutine coming"

		go func(workerID int) {
			defer wg.Done() // "I'm done" — runs when this function exits
			// defer = "run this line when the function returns"
			// Even if there's an error, defer still runs. Like Python's finally:.

			fmt.Printf("  Worker %d: starting\n", workerID)
			time.Sleep(time.Duration(workerID*50) * time.Millisecond) // simulate work
			fmt.Printf("  Worker %d: done\n", workerID)
		}(i) // <-- passing `i` as argument. IMPORTANT. See example 4 for why.
	}

	wg.Wait() // Block here until all 3 goroutines call Done()
	fmt.Println("  All workers finished!")
}

// ============================================================
// EXAMPLE 4: THE CLOSURE BUG — the thing in the pasted code
// ============================================================
func example4_the_closure_bug() {
	fmt.Println("\n=== Example 4: The closure bug (BAD code) ===\n")

	// THIS IS BUGGY. Let's see what happens.

	var wg sync.WaitGroup

	for i := 0; i < 5; i++ {
		wg.Add(1)

		go func() { // <-- NO argument! Captures `i` from outer scope.
			defer wg.Done()
			fmt.Println("  BAD: i =", i)
		}() // <-- no (i) here
	}

	wg.Wait()

	// You'll probably see:
	//   BAD: i = 5
	//   BAD: i = 5
	//   BAD: i = 5
	//   BAD: i = 5
	//   BAD: i = 5
	//
	// All 5 goroutines print "5"! None print 0, 1, 2, 3, or 4.
	//
	// WHY?
	//
	// Here's what happens step by step:
	//
	//   Loop iteration 0: go func() { print(i) }()
	//     → goroutine is CREATED but hasn't run yet
	//     → it holds a REFERENCE to `i`, not a COPY
	//
	//   Loop iteration 1: go func() { print(i) }()
	//     → another goroutine, also holding a reference to the SAME `i`
	//
	//   ... loop runs VERY fast ...
	//
	//   Loop iteration 4: go func() { print(i) }()
	//     → i is now 4
	//
	//   Loop ends: i becomes 5 (loop exit condition: i < 5 is false when i = 5)
	//
	//   NOW the goroutines finally start executing.
	//   They all look at `i`. What is `i`? It's 5. The loop is done.
	//   ALL of them print 5.
	//
	// It's like telling 5 people: "look at the board and write down the number."
	// You write 0 on the board. Before anyone looks, you change it to 1, then 2,
	// then 3, then 4, then 5. Everyone finally looks. They all see 5.

	fmt.Println("\n  ^ Notice: all print 5, not 0-4. That's the bug.")
}

// ============================================================
// EXAMPLE 5: THE FIX — pass as argument
// ============================================================
func example5_closure_bug_fixed() {
	fmt.Println("\n=== Example 5: The fix — pass as argument ===\n")

	var wg sync.WaitGroup

	for i := 0; i < 5; i++ {
		wg.Add(1)

		go func(idx int) { // <-- idx is a PARAMETER. It gets its own copy.
			defer wg.Done()
			fmt.Println("  GOOD: idx =", idx)
		}(i) // <-- (i) passes the CURRENT value of i into idx
	}

	wg.Wait()

	// Now you see 0, 1, 2, 3, 4 (maybe in any order — goroutines are parallel)
	//
	// WHY THIS WORKS:
	//
	// When you write }(i), you're calling the function WITH the current value of i.
	// That VALUE gets COPIED into the parameter `idx`.
	//
	//   Loop i=0: go func(idx=0) { print(idx) }  → idx is 0, forever
	//   Loop i=1: go func(idx=1) { print(idx) }  → idx is 1, forever
	//   Loop i=2: go func(idx=2) { print(idx) }  → idx is 2, forever
	//
	// Each goroutine has its OWN copy of the number. Changing `i` in the
	// outer loop doesn't affect them.
	//
	// Same fix in Python:
	//   BAD:  Thread(target=lambda: print(i))          # all see last i
	//   GOOD: Thread(target=lambda idx=i: print(idx))  # each gets own copy

	fmt.Println("\n  ^ Notice: now we see 0-4 (order may vary). Bug fixed.")
}

// ============================================================
// EXAMPLE 6: Real-world — the Snowflake stress test pattern
// ============================================================
func example6_real_world() {
	fmt.Println("\n=== Example 6: Real-world pattern (from Snowflake stress test) ===\n")

	// This is EXACTLY what the stress test does, simplified:

	numWorkers := 4
	results := make([]int, numWorkers) // each worker writes to its own slot
	var wg sync.WaitGroup

	for g := 0; g < numWorkers; g++ {
		wg.Add(1)

		go func(idx int) {
			defer wg.Done()

			// Simulate: each worker computes something
			results[idx] = (idx + 1) * 1000 // worker 0 → 1000, worker 1 → 2000, etc.

			fmt.Printf("  Worker %d finished, wrote %d\n", idx, results[idx])
		}(g) // pass g as idx — each goroutine knows which slot is theirs
	}

	wg.Wait()

	fmt.Println("  All results:", results)
	// Output: [1000 2000 3000 4000]
	// Each worker wrote to its own slot. No conflicts. No locks needed
	// (because they never write to the SAME slot).
}
