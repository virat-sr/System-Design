// Package seatlock implements distributed seat locking using Redis.
//
// Core idea: Redis SET NX EX gives an atomic lock with auto-expiry.
// A Lua script ensures only the lock holder can release it.
//
// Design Patterns:
//   - Distributed Lock:  Redis SET NX as a cross-server mutex (unlike sync.Mutex
//                         which only works within one process).
//   - TTL/Lease:         Auto-expiry prevents indefinite locks from crashed clients.
//   - Atomic Script:     Lua script for safe release — check-and-delete in one
//                         atomic operation (prevents the user42/user77 bug).
//   - Repository:        SeatLocker wraps Redis details behind clean methods —
//                         callers don't know about key formats or Lua scripts.
package seatlock

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

// SeatLocker manages seat holds via Redis.
type SeatLocker struct {
	rdb *redis.Client
}

// New creates a SeatLocker connected to the given Redis client.
func New(rdb *redis.Client) *SeatLocker {
	return &SeatLocker{rdb: rdb}
}

// key builds the Redis key for a seat in a show.
// Format: seat:{showID}:{seatID}
func key(showID, seatID string) string {
	return fmt.Sprintf("seat:%s:%s", showID, seatID)
}

// HoldSeat attempts to lock a seat for a user with a TTL.
// Returns true if the lock was acquired (NX = set only if not exists).
// Returns false if someone else already holds it.
func (s *SeatLocker) HoldSeat(ctx context.Context, showID, seatID, userID string, ttl time.Duration) (bool, error) {
	// SET seat:show1:A5 user42 NX EX 300
	// NX = only set if key does not exist (the atomic lock)
	// EX = auto-expire after ttl (handles abandoned sessions)
	ok, err := s.rdb.SetNX(ctx, key(showID, seatID), userID, ttl).Result()
	return ok, err
}

// ReleaseSeat releases a seat lock ONLY if the caller is the current holder.
// Uses a Lua script for atomic check-and-delete — prevents releasing
// someone else's lock (the user42/user77 problem we discussed).
func (s *SeatLocker) ReleaseSeat(ctx context.Context, showID, seatID, userID string) (bool, error) {
	// Lua runs atomically inside Redis — nothing can sneak between GET and DEL.
	luaRelease := redis.NewScript(`
		if redis.call("GET", KEYS[1]) == ARGV[1] then
			return redis.call("DEL", KEYS[1])
		else
			return 0
		end
	`)
	result, err := luaRelease.Run(ctx, s.rdb, []string{key(showID, seatID)}, userID).Int()
	if err != nil {
		return false, err
	}
	return result == 1, nil
}

// ConfirmSeat verifies the lock holder and deletes the Redis key.
// Called after payment succeeds — the seat is now persisted in the DB,
// so the Redis lock is no longer needed.
func (s *SeatLocker) ConfirmSeat(ctx context.Context, showID, seatID, userID string) (bool, error) {
	// Same Lua script as release — confirm = "I'm done, release my lock"
	// The difference is semantic: release = gave up, confirm = paid successfully.
	return s.ReleaseSeat(ctx, showID, seatID, userID)
}

// GetHolder returns the userID holding the seat, or "" if available.
func (s *SeatLocker) GetHolder(ctx context.Context, showID, seatID string) (string, error) {
	holder, err := s.rdb.Get(ctx, key(showID, seatID)).Result()
	if err == redis.Nil {
		return "", nil // no lock = available
	}
	return holder, err
}

// TTL returns the remaining time on a seat lock.
func (s *SeatLocker) TTL(ctx context.Context, showID, seatID string) (time.Duration, error) {
	return s.rdb.TTL(ctx, key(showID, seatID)).Result()
}

// SeatStatus represents the display state of a seat.
type SeatStatus int

const (
	Available SeatStatus = iota
	Locked
	Booked // not tracked in Redis — lives in DB. Here for display only.
)

func (st SeatStatus) String() string {
	switch st {
	case Available:
		return "[ ]"
	case Locked:
		return "[L]"
	case Booked:
		return "[X]"
	default:
		return "[?]"
	}
}

// PrintSeatMap prints an ASCII seat map for a show.
// rows and cols define the grid. Checks Redis for each seat's lock status.
func (s *SeatLocker) PrintSeatMap(ctx context.Context, showID string, rows []string, cols int) error {
	fmt.Println()
	fmt.Println("          🎬 SCREEN 🎬")
	fmt.Println("  " + strings.Repeat("━", cols*4+1))

	// Column headers
	fmt.Print("    ")
	for c := 1; c <= cols; c++ {
		fmt.Printf(" %2d ", c)
	}
	fmt.Println()

	for _, row := range rows {
		fmt.Printf(" %s  ", row)
		for c := 1; c <= cols; c++ {
			seatID := fmt.Sprintf("%s%d", row, c)
			holder, err := s.GetHolder(ctx, showID, seatID)
			if err != nil {
				return err
			}
			if holder != "" {
				fmt.Print("[L] ")
			} else {
				fmt.Print("[ ] ")
			}
		}
		fmt.Println()
	}

	fmt.Println()
	fmt.Println("  [ ] = Available   [L] = Locked   [X] = Booked")
	return nil
}

// FlushShow removes all locks for a show (cleanup for demos).
func (s *SeatLocker) FlushShow(ctx context.Context, showID string) error {
	iter := s.rdb.Scan(ctx, 0, fmt.Sprintf("seat:%s:*", showID), 100).Iterator()
	for iter.Next(ctx) {
		s.rdb.Del(ctx, iter.Val())
	}
	return iter.Err()
}
