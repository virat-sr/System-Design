// seat-lock-demo — Interactive seat locking demo.
//
// Shows a seat map, lets you pick a user and seat, and locks/releases
// against real Redis. Open multiple terminals to simulate concurrent users.
//
// Requires: docker compose up -d
// Run:      go run ./cmd/seat-lock-demo/
package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"strings"
	"time"

	"book-my-show/internal/seatlock"

	"github.com/redis/go-redis/v9"
)

const (
	showID = "avengers-7pm"
	ttl    = 5 * time.Minute // production-like TTL
)

var (
	rows = []string{"A", "B", "C", "D", "E"}
	cols = 8
)

func main() {
	rdb := redis.NewClient(&redis.Options{Addr: "localhost:6379"})
	ctx := context.Background()

	if err := rdb.Ping(ctx).Err(); err != nil {
		fmt.Println("❌ Redis not reachable. Run: docker compose up -d")
		fmt.Printf("   Error: %v\n", err)
		return
	}

	locker := seatlock.New(rdb)
	scanner := bufio.NewScanner(os.Stdin)

	fmt.Println("🎬 Book My Show — Seat Locking Demo")
	fmt.Println("====================================")
	fmt.Println("Show: Avengers Endgame — 7:00 PM")
	fmt.Printf("Lock TTL: %v\n", ttl)
	fmt.Println()

	// Ask for user identity
	fmt.Print("Enter your user ID: ")
	scanner.Scan()
	userID := strings.TrimSpace(scanner.Text())
	if userID == "" {
		userID = "anonymous"
	}
	fmt.Printf("\n👤 Logged in as: %s\n", userID)

	// Main loop
	for {
		fmt.Println()
		locker.PrintSeatMap(ctx, showID, rows, cols)
		fmt.Println()
		fmt.Println("Commands:")
		fmt.Println("  hold <seat>     — Lock a seat       (e.g. hold A5)")
		fmt.Println("  release <seat>  — Release your lock (e.g. release A5)")
		fmt.Println("  check <seat>    — Check who holds   (e.g. check A5)")
		fmt.Println("  map             — Refresh seat map")
		fmt.Println("  switch          — Switch user ID")
		fmt.Println("  flush           — Clear all locks (reset demo)")
		fmt.Println("  quit            — Exit")
		fmt.Println()
		fmt.Printf("[%s] > ", userID)

		if !scanner.Scan() {
			break
		}
		input := strings.TrimSpace(scanner.Text())
		if input == "" {
			continue
		}

		parts := strings.SplitN(input, " ", 2)
		cmd := strings.ToLower(parts[0])
		arg := ""
		if len(parts) > 1 {
			arg = strings.ToUpper(strings.TrimSpace(parts[1]))
		}

		switch cmd {
		case "hold":
			if arg == "" {
				fmt.Println("  Usage: hold A5")
				continue
			}
			ok, err := locker.HoldSeat(ctx, showID, arg, userID, ttl)
			if err != nil {
				fmt.Printf("  ❌ Error: %v\n", err)
				continue
			}
			if ok {
				fmt.Printf("  ✅ Seat %s locked for %s (TTL: %v)\n", arg, userID, ttl)
			} else {
				holder, _ := locker.GetHolder(ctx, showID, arg)
				remaining, _ := locker.TTL(ctx, showID, arg)
				fmt.Printf("  ❌ Seat %s already held by %s (expires in %v)\n", arg, holder, remaining.Round(time.Second))
			}

		case "release":
			if arg == "" {
				fmt.Println("  Usage: release A5")
				continue
			}
			released, err := locker.ReleaseSeat(ctx, showID, arg, userID)
			if err != nil {
				fmt.Printf("  ❌ Error: %v\n", err)
				continue
			}
			if released {
				fmt.Printf("  ✅ Seat %s released by %s\n", arg, userID)
			} else {
				holder, _ := locker.GetHolder(ctx, showID, arg)
				if holder == "" {
					fmt.Printf("  ⚠️  Seat %s is not locked\n", arg)
				} else {
					fmt.Printf("  ❌ Cannot release — seat %s is held by %s, not you\n", arg, holder)
				}
			}

		case "check":
			if arg == "" {
				fmt.Println("  Usage: check A5")
				continue
			}
			holder, _ := locker.GetHolder(ctx, showID, arg)
			if holder == "" {
				fmt.Printf("  Seat %s: Available\n", arg)
			} else {
				remaining, _ := locker.TTL(ctx, showID, arg)
				fmt.Printf("  Seat %s: Held by %s (expires in %v)\n", arg, holder, remaining.Round(time.Second))
			}

		case "map":
			// loop will reprint the map

		case "switch":
			fmt.Print("  Enter new user ID: ")
			scanner.Scan()
			newID := strings.TrimSpace(scanner.Text())
			if newID != "" {
				userID = newID
				fmt.Printf("  👤 Switched to: %s\n", userID)
			}

		case "flush":
			locker.FlushShow(ctx, showID)
			fmt.Println("  🗑️  All locks cleared")

		case "quit", "exit", "q":
			fmt.Println("👋 Bye!")
			return

		default:
			fmt.Printf("  Unknown command: %s\n", cmd)
		}
	}
}
