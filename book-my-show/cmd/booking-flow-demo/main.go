// booking-flow-demo — Interactive booking saga demo with DB safety net.
//
// Demonstrates: seat locking, booking saga, cancellation + refund,
// race conditions, TTL expiry, and the UNIQUE constraint safety net.
//
// Requires: docker compose up -d
// Run:      go run ./cmd/booking-flow-demo/
package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"strings"
	"sync"
	"time"

	"book-my-show/internal/booking"
	"book-my-show/internal/domain"
	"book-my-show/internal/payment"
	"book-my-show/internal/seatlock"
	"book-my-show/internal/store"

	"github.com/redis/go-redis/v9"
)

var (
	show = &domain.Show{
		ID: "avengers-7pm",
		Movie: domain.Movie{
			ID:              "avengers-endgame",
			Title:           "Avengers: Endgame",
			DurationMinutes: 182,
		},
		Hall:      domain.NewHall("screen-3", "Screen 3", []string{"A", "B", "C", "D", "E"}, 8),
		StartTime: time.Now().Add(3 * time.Hour),
		SeatPrices: map[domain.SeatCategory]float64{
			domain.VIP:      500.00,
			domain.Premium:  300.00,
			domain.Standard: 150.00,
		},
	}

	bookingCounter int
	confirmedBooks = make(map[string]*domain.Booking)
)

func main() {
	rdb := redis.NewClient(&redis.Options{Addr: "localhost:6379"})
	ctx := context.Background()

	if err := rdb.Ping(ctx).Err(); err != nil {
		fmt.Println("❌ Redis not reachable. Run: docker compose up -d")
		fmt.Printf("   Error: %v\n", err)
		return
	}

	// SQLite for the DB safety net (UNIQUE constraint)
	db, err := store.New("bookings.db")
	if err != nil {
		fmt.Printf("❌ DB error: %v\n", err)
		return
	}
	defer db.Close()

	locker := seatlock.New(rdb)
	scanner := bufio.NewScanner(os.Stdin)

	fmt.Println("🎬 Book My Show — Full Booking Demo")
	fmt.Println("====================================")
	fmt.Printf("Movie: %s\n", show.Movie)
	fmt.Printf("Hall:  %s\n", show.Hall.Name)
	fmt.Println()
	fmt.Println("Seat Pricing:")
	fmt.Printf("  VIP (Rows A-B):      ₹%.2f\n", show.SeatPrices[domain.VIP])
	fmt.Printf("  Premium (Row C):     ₹%.2f\n", show.SeatPrices[domain.Premium])
	fmt.Printf("  Standard (Rows D-E): ₹%.2f\n", show.SeatPrices[domain.Standard])
	fmt.Println()

	for {
		locker.PrintSeatMap(ctx, show.ID, show.Hall.Rows, show.Hall.Cols)
		fmt.Println()
		fmt.Println("Commands:")
		fmt.Println("  book                — Book seats (payment succeeds)")
		fmt.Println("  book-fail           — Book seats (payment fails → see rollback)")
		fmt.Println("  book-random         — Book seats (30% payment failure)")
		fmt.Println("  cancel <BK-XXXX>    — Cancel booking (see timed refund policy)")
		fmt.Println("  concurrent          — Alice & Bob race for same seats")
		fmt.Println("  race                — 50 goroutines fight for one seat")
		fmt.Println("  ttl-demo            — Watch a seat lock expire in real-time (5s)")
		fmt.Println("  force-double <seat> — Bypass Redis, try DB insert (see UNIQUE catch it)")
		fmt.Println("  bookings            — List confirmed bookings (DB)")
		fmt.Println("  flush               — Reset everything")
		fmt.Println("  quit")
		fmt.Println()
		fmt.Print("> ")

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
			arg = strings.TrimSpace(parts[1])
		}

		switch cmd {
		case "book":
			doBooking(ctx, scanner, locker, db, 0.0)
		case "book-fail":
			doBooking(ctx, scanner, locker, db, 1.0)
		case "book-random":
			doBooking(ctx, scanner, locker, db, 0.3)
		case "cancel":
			doCancel(ctx, locker, db, arg)
		case "concurrent":
			doConcurrent(ctx, locker, db)
		case "race":
			doRace(ctx, locker)
		case "ttl-demo":
			doTTLDemo(ctx, locker)
		case "force-double":
			doForceDouble(db, arg)
		case "bookings":
			doListBookings(db)
		case "flush":
			locker.FlushShow(ctx, show.ID)
			db.Reset()
			confirmedBooks = make(map[string]*domain.Booking)
			fmt.Println("🗑️  All Redis locks + DB bookings cleared\n")
		case "quit", "exit", "q":
			fmt.Println("👋 Bye!")
			return
		default:
			fmt.Printf("Unknown command: %s\n", input)
		}
	}
}

func makeSaga(locker *seatlock.SeatLocker, db *store.DB, failRate float64) *booking.Saga {
	return booking.NewSaga(
		locker,
		payment.NewMockGateway(failRate),
		booking.TimedRefundPolicy{},
		db,
		5*time.Minute,
	)
}

func doBooking(ctx context.Context, scanner *bufio.Scanner, locker *seatlock.SeatLocker, db *store.DB, failRate float64) {
	fmt.Print("  User ID: ")
	scanner.Scan()
	userID := strings.TrimSpace(scanner.Text())
	if userID == "" {
		bookingCounter++
		userID = fmt.Sprintf("user_%d", bookingCounter)
	}

	fmt.Print("  Seats (comma-separated, e.g. A5,A6,C3): ")
	scanner.Scan()
	seatInput := strings.TrimSpace(scanner.Text())
	if seatInput == "" {
		fmt.Println("  No seats selected.")
		return
	}

	var seatIDs []string
	for _, s := range strings.Split(seatInput, ",") {
		s = strings.TrimSpace(strings.ToUpper(s))
		if s != "" {
			seatIDs = append(seatIDs, s)
		}
	}

	for _, sid := range seatIDs {
		if _, ok := show.Hall.Seats[sid]; !ok {
			fmt.Printf("  ❌ Seat %s does not exist\n", sid)
			return
		}
	}

	bookingCounter++
	b := domain.NewBooking(fmt.Sprintf("BK-%04d", bookingCounter), userID, show, seatIDs)
	saga := makeSaga(locker, db, failRate)
	saga.Run(ctx, b)

	if b.Status == domain.Confirmed {
		confirmedBooks[b.ID] = b
	}
	fmt.Println()
}
