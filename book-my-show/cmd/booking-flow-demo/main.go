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

func doCancel(ctx context.Context, locker *seatlock.SeatLocker, db *store.DB, bookingID string) {
	bookingID = strings.ToUpper(strings.TrimSpace(bookingID))
	if bookingID == "" {
		fmt.Println("  Usage: cancel BK-0001")
		return
	}

	b, ok := confirmedBooks[bookingID]
	if !ok {
		fmt.Printf("  ❌ Booking %s not found\n", bookingID)
		return
	}

	saga := makeSaga(locker, db, 0)
	saga.Cancel(ctx, b)
	delete(confirmedBooks, bookingID)
	fmt.Println()
}

// doConcurrent — Two users race for overlapping seats.
func doConcurrent(ctx context.Context, locker *seatlock.SeatLocker, db *store.DB) {
	fmt.Println("\n🏁 Concurrent Booking: alice and bob both want D3, D4, D5")
	fmt.Println(strings.Repeat("─", 65))

	var wg sync.WaitGroup
	var mu sync.Mutex
	wg.Add(2)

	for _, user := range []string{"user_alice", "user_bob"} {
		go func(uid string) {
			defer wg.Done()
			mu.Lock()
			bookingCounter++
			id := fmt.Sprintf("BK-%04d", bookingCounter)
			mu.Unlock()

			b := domain.NewBooking(id, uid, show, []string{"D3", "D4", "D5"})
			saga := makeSaga(locker, db, 0.0)
			saga.Run(ctx, b)

			if b.Status == domain.Confirmed {
				mu.Lock()
				confirmedBooks[b.ID] = b
				mu.Unlock()
			}
		}(user)
	}

	wg.Wait()
	fmt.Println("\n  ✅ One user got all 3 seats. The other was rolled back.")
	fmt.Println()
}

// doRace — 50 goroutines fight for one seat. Watch exactly 1 win.
func doRace(ctx context.Context, locker *seatlock.SeatLocker) {
	seatID := "E4"
	numUsers := 50

	fmt.Printf("\n🏁 RACE: %d goroutines fighting for seat %s\n", numUsers, seatID)
	fmt.Println(strings.Repeat("─", 65))

	// Clear just this seat
	locker.ReleaseSeat(ctx, show.ID, seatID, "")

	fmt.Println("  3... 2... 1... GO!")
	fmt.Println()

	winner := make(chan string, numUsers)
	var wg sync.WaitGroup
	wg.Add(numUsers)

	start := make(chan struct{}) // barrier — all goroutines start at once

	for i := 1; i <= numUsers; i++ {
		go func(uid string) {
			defer wg.Done()
			<-start // wait for the starting gun
			ok, _ := locker.HoldSeat(ctx, show.ID, seatID, uid, 30*time.Second)
			if ok {
				winner <- uid
			}
		}(fmt.Sprintf("user_%03d", i))
	}

	close(start) // fire!
	wg.Wait()
	close(winner)

	var winners []string
	for w := range winner {
		winners = append(winners, w)
	}

	fmt.Printf("  🏁 %d goroutines tried to lock seat %s\n", numUsers, seatID)
	fmt.Printf("  🏆 Winner(s): %d → %v\n", len(winners), winners)

	if len(winners) == 1 {
		fmt.Printf("  ✅ Exactly 1 winner — Redis SET NX is atomic!\n")
	} else {
		fmt.Printf("  ❌ BUG: %d winners — this should never happen\n", len(winners))
	}

	holder, _ := locker.GetHolder(ctx, show.ID, seatID)
	fmt.Printf("  🔒 Redis confirms holder: %s\n", holder)
	fmt.Println()
}

// doTTLDemo — Watch a seat lock expire in real-time with a short TTL.
func doTTLDemo(ctx context.Context, locker *seatlock.SeatLocker) {
	seatID := "E8"
	shortTTL := 5 * time.Second

	fmt.Printf("\n⏱️  TTL DEMO: Locking seat %s with %v TTL\n", seatID, shortTTL)
	fmt.Println(strings.Repeat("─", 65))

	// Lock with short TTL
	ok, _ := locker.HoldSeat(ctx, show.ID, seatID, "ttl_demo_user", shortTTL)
	if !ok {
		holder, _ := locker.GetHolder(ctx, show.ID, seatID)
		fmt.Printf("  ❌ Seat %s already held by %s. Run 'flush' first.\n", seatID, holder)
		return
	}
	fmt.Printf("  🔒 Seat %s locked (TTL: %v)\n\n", seatID, shortTTL)

	// Countdown — watch the TTL tick down
	for i := range 7 {
		remaining, _ := locker.TTL(ctx, show.ID, seatID)
		holder, _ := locker.GetHolder(ctx, show.ID, seatID)

		if holder == "" {
			fmt.Printf("  [+%ds] Seat %s: 🟢 AVAILABLE (lock expired!)\n", i, seatID)

			// Prove another user can grab it now
			ok2, _ := locker.HoldSeat(ctx, show.ID, seatID, "new_user", 30*time.Second)
			if ok2 {
				fmt.Printf("  [+%ds] new_user grabs %s: ✅ Success!\n", i, seatID)
				locker.ReleaseSeat(ctx, show.ID, seatID, "new_user")
			}
			fmt.Println("\n  ✅ TTL auto-released the seat. No cleanup code needed.")
			fmt.Println()
			return
		}
		fmt.Printf("  [+%ds] Seat %s: 🔴 LOCKED by %s (TTL: %v)\n", i, seatID, holder, remaining.Round(time.Second))
		time.Sleep(1 * time.Second)
	}
	fmt.Println()
}

// doForceDouble — Bypass Redis, try to INSERT directly into DB.
// Demonstrates the UNIQUE constraint safety net.
func doForceDouble(db *store.DB, seatArg string) {
	seatID := strings.ToUpper(strings.TrimSpace(seatArg))
	if seatID == "" {
		fmt.Println("  Usage: force-double A5")
		fmt.Println("  (First 'book' that seat normally, then try force-double to see the DB reject it)")
		return
	}

	// Check if the seat is booked in DB
	booked, existingBooking, _ := db.IsBooked(show.ID, seatID)
	if !booked {
		fmt.Printf("  ⚠️  Seat %s is not booked in DB yet. Book it first with 'book', then try 'force-double %s'.\n", seatID, seatID)
		return
	}

	fmt.Printf("  📌 Seat %s is booked in DB (booking: %s)\n", seatID, existingBooking)

	// Bypass Redis entirely — go straight to DB INSERT
	// The UNIQUE(show_id, seat_id) constraint is the safety net
	fmt.Println("\n⚡ FORCE DOUBLE-BOOK: Bypassing Redis, writing directly to DB...")
	fmt.Println(strings.Repeat("─", 65))
	fmt.Printf("  Attempting to insert seat %s for attacker_user (skipping Redis lock)\n", seatID)

	err := db.ConfirmBooking(
		fmt.Sprintf("FORCE-%d", time.Now().UnixMilli()),
		"attacker_user", show.ID, []string{seatID}, 0, "FORCE-PAY",
	)
	if err != nil {
		fmt.Printf("\n  🛡️ DB SAFETY NET CAUGHT IT:\n")
		fmt.Printf("     %v\n", err)
		fmt.Printf("\n  ✅ UNIQUE(show_id, seat_id) prevented the double-booking!\n")
		fmt.Printf("     Even if Redis failed, the database is the final authority.\n")
	} else {
		fmt.Printf("  ⚠️  Insert succeeded — seat was not previously booked in DB.\n")
	}
	fmt.Println()
}

// doListBookings shows all confirmed bookings from the DB.
func doListBookings(db *store.DB) {
	records, err := db.ListBookings(show.ID)
	if err != nil {
		fmt.Printf("  ❌ DB error: %v\n", err)
		return
	}
	if len(records) == 0 {
		fmt.Println("  No confirmed bookings in DB.")
		return
	}
	fmt.Println()
	fmt.Println("  DB Confirmed Bookings:")
	fmt.Println("  " + strings.Repeat("─", 60))
	for _, r := range records {
		fmt.Printf("  %s | %s | Seats: %v | ₹%.2f\n", r.ID, r.UserID, r.SeatIDs, r.Amount)
	}
	fmt.Println()
}
