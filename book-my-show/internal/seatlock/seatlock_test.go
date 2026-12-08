package seatlock_test

import (
	"context"
	"fmt"
	"sync"
	"testing"
	"time"

	"book-my-show/internal/seatlock"

	"github.com/redis/go-redis/v9"
)

// testLocker creates a SeatLocker connected to localhost Redis.
// Tests require: docker compose up -d
func testLocker(t *testing.T) (*seatlock.SeatLocker, context.Context) {
	t.Helper()
	rdb := redis.NewClient(&redis.Options{Addr: "localhost:6379"})
	ctx := context.Background()
	if err := rdb.Ping(ctx).Err(); err != nil {
		t.Fatalf("Redis not reachable (run: docker compose up -d): %v", err)
	}
	locker := seatlock.New(rdb)
	// Clean slate for each test
	locker.FlushShow(ctx, "test-show")
	return locker, ctx
}

// TestRaceCondition — 50 goroutines race for one seat. Exactly 1 wins.
// Proves SET NX atomicity under real parallel execution.
func TestRaceCondition(t *testing.T) {
	locker, ctx := testLocker(t)
	showID := "test-show"
	seatID := "A5"
	numUsers := 50

	winner := make(chan string, numUsers)
	var wg sync.WaitGroup

	wg.Add(numUsers)
	for i := 1; i <= numUsers; i++ {
		go func(uid string) {
			defer wg.Done()
			ok, err := locker.HoldSeat(ctx, showID, seatID, uid, 10*time.Second)
			if err != nil {
				t.Errorf("%s error: %v", uid, err)
				return
			}
			if ok {
				winner <- uid
			}
		}(fmt.Sprintf("user_%03d", i))
	}

	wg.Wait()
	close(winner)

	var winners []string
	for w := range winner {
		winners = append(winners, w)
	}

	if len(winners) != 1 {
		t.Fatalf("expected exactly 1 winner, got %d: %v", len(winners), winners)
	}

	holder, _ := locker.GetHolder(ctx, showID, seatID)
	if holder != winners[0] {
		t.Fatalf("holder %q != winner %q", holder, winners[0])
	}
}

// TestTTLExpiry — Lock auto-releases after TTL. No cleanup code needed.
func TestTTLExpiry(t *testing.T) {
	locker, ctx := testLocker(t)
	showID := "test-show"
	seatID := "B3"

	// User 1 locks with 1-second TTL
	ok, _ := locker.HoldSeat(ctx, showID, seatID, "user_slow", 1*time.Second)
	if !ok {
		t.Fatal("user_slow should acquire lock")
	}

	// Immediate attempt by user 2 — should fail
	ok2, _ := locker.HoldSeat(ctx, showID, seatID, "user_fast", 10*time.Second)
	if ok2 {
		t.Fatal("user_fast should NOT acquire lock while user_slow holds it")
	}

	// Wait for TTL
	time.Sleep(2 * time.Second)

	// Now user 2 should succeed
	ok3, _ := locker.HoldSeat(ctx, showID, seatID, "user_fast", 10*time.Second)
	if !ok3 {
		t.Fatal("user_fast should acquire lock after TTL expired")
	}

	holder, _ := locker.GetHolder(ctx, showID, seatID)
	if holder != "user_fast" {
		t.Fatalf("expected holder user_fast, got %q", holder)
	}
}

// TestSafeRelease — Only the lock holder can release. Prevents the
// user42/user77 bug where a late failure handler deletes someone else's lock.
func TestSafeRelease(t *testing.T) {
	locker, ctx := testLocker(t)
	showID := "test-show"
	seatID := "C7"

	// User A locks
	locker.HoldSeat(ctx, showID, seatID, "user_A", 30*time.Second)

	// User B tries to release — must fail
	released, _ := locker.ReleaseSeat(ctx, showID, seatID, "user_B")
	if released {
		t.Fatal("user_B should NOT be able to release user_A's lock")
	}

	// User A still holds
	holder, _ := locker.GetHolder(ctx, showID, seatID)
	if holder != "user_A" {
		t.Fatalf("expected holder user_A, got %q", holder)
	}

	// User A releases — must succeed
	released2, _ := locker.ReleaseSeat(ctx, showID, seatID, "user_A")
	if !released2 {
		t.Fatal("user_A should be able to release their own lock")
	}

	// Seat now available
	holder2, _ := locker.GetHolder(ctx, showID, seatID)
	if holder2 != "" {
		t.Fatalf("expected empty holder, got %q", holder2)
	}
}
