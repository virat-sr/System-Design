// Package domain defines the core business entities for BookMyShow.
// These are plain data types — no Redis, no DB, no framework deps.
//
// Design Patterns:
//   - Value Object:    Movie, Seat (immutable identity types)
//   - Entity:          Booking, Show (mutable, have lifecycle + ID)
//   - Enum/State:      BookingStatus, SeatCategory (typed constants with iota)
//   - Factory Method:  NewHall(), NewBooking() (encapsulate construction logic)
package domain

import (
	"fmt"
	"time"
)

// SeatCategory represents pricing tiers.
// Pattern: Enum via iota — type-safe alternative to string constants.
type SeatCategory int

const (
	Standard SeatCategory = iota
	Premium
	VIP
)

func (c SeatCategory) String() string {
	return [...]string{"STANDARD", "PREMIUM", "VIP"}[c]
}

// Movie represents a film in the catalog.
type Movie struct {
	ID              string
	Title           string
	DurationMinutes int
}

func (m Movie) String() string {
	return fmt.Sprintf("%s (%dmin)", m.Title, m.DurationMinutes)
}

// Seat represents a physical seat in a hall.
type Seat struct {
	ID       string       // e.g. "A5"
	Row      string       // e.g. "A"
	Number   int          // e.g. 5
	Category SeatCategory // Standard, Premium, VIP
}

func (s Seat) String() string {
	return fmt.Sprintf("%s [%s]", s.ID, s.Category)
}

// Hall represents a screening room with a fixed seat layout.
type Hall struct {
	ID    string
	Name  string
	Rows  []string // e.g. ["A", "B", "C", "D", "E"]
	Cols  int      // seats per row
	Seats map[string]Seat
}

// NewHall creates a hall with a standard layout.
// Pattern: Factory Method — encapsulates seat layout generation.
// Rows A-B = VIP, C = Premium, rest = Standard (typical theater layout).
func NewHall(id, name string, rows []string, cols int) *Hall {
	seats := make(map[string]Seat)
	for _, row := range rows {
		for c := 1; c <= cols; c++ {
			seatID := fmt.Sprintf("%s%d", row, c)
			cat := Standard
			switch row {
			case "A", "B":
				cat = VIP
			case "C":
				cat = Premium
			}
			seats[seatID] = Seat{
				ID:       seatID,
				Row:      row,
				Number:   c,
				Category: cat,
			}
		}
	}
	return &Hall{ID: id, Name: name, Rows: rows, Cols: cols, Seats: seats}
}

// Show represents a screening of a movie in a hall at a specific time.
type Show struct {
	ID         string
	Movie      Movie
	Hall       *Hall
	StartTime  time.Time
	SeatPrices map[SeatCategory]float64 // price per category
}

// PriceFor returns the ticket price for a seat in this show.
func (s Show) PriceFor(seatID string) float64 {
	seat, ok := s.Hall.Seats[seatID]
	if !ok {
		return 0
	}
	return s.SeatPrices[seat.Category]
}

// TotalPrice calculates the total for a list of seats.
func (s Show) TotalPrice(seatIDs []string) float64 {
	total := 0.0
	for _, sid := range seatIDs {
		total += s.PriceFor(sid)
	}
	return total
}

// BookingStatus represents the state machine for a booking.
// Pattern: State Machine — enum + guard clauses enforce valid transitions.
//
//	PENDING → SEATS_LOCKED → PAYMENT_PROCESSING → CONFIRMED
//	   ↓          ↓                ↓
//	 FAILED   LOCK_FAILED    PAYMENT_FAILED → CANCELLED
type BookingStatus int

const (
	Pending BookingStatus = iota
	SeatsLocked
	PaymentProcessing
	Confirmed
	PaymentFailed
	LockFailed
	Cancelled
)

func (s BookingStatus) String() string {
	return [...]string{
		"PENDING", "SEATS_LOCKED", "PAYMENT_PROCESSING",
		"CONFIRMED", "PAYMENT_FAILED", "LOCK_FAILED", "CANCELLED",
	}[s]
}

func (s BookingStatus) Emoji() string {
	return [...]string{"⏳", "🔒", "💳", "✅", "❌", "🚫", "🗑️"}[s]
}

// Booking holds the state of a single booking attempt.
type Booking struct {
	ID          string
	UserID      string
	Show        *Show
	SeatIDs     []string
	TotalAmount float64
	Status      BookingStatus
	PaymentID   string
	CreatedAt   time.Time
	ConfirmedAt time.Time
	CancelledAt time.Time
}

// NewBooking creates a booking with calculated pricing.
// Pattern: Factory Method — calculates total from seat categories automatically.
func NewBooking(id, userID string, show *Show, seatIDs []string) *Booking {
	return &Booking{
		ID:          id,
		UserID:      userID,
		Show:        show,
		SeatIDs:     seatIDs,
		TotalAmount: show.TotalPrice(seatIDs),
		Status:      Pending,
		CreatedAt:   time.Now(),
	}
}
