// Package booking orchestrates the booking saga — the multi-step flow
// from seat selection through payment to confirmation or rollback.
//
// Design Patterns:
//   - Saga:                  Multi-step workflow with compensating actions on failure.
//                            Can't use a DB transaction because payment is external.
//   - Strategy (injected):   payment.Gateway and CancellationPolicy are interfaces —
//                            swap mock for real without changing this code.
//   - Compensating Action:   releaseSeats() undoes lockSeats() on failure.
//   - All-or-Nothing:        lockSeats() rolls back partial locks if any seat fails.
package booking

import (
	"context"
	"fmt"
	"strings"
	"time"

	"book-my-show/internal/domain"
	"book-my-show/internal/payment"
	"book-my-show/internal/seatlock"
	"book-my-show/internal/store"
)

// Saga orchestrates: lock seats → charge payment → confirm in DB (or rollback).
// Pattern: Saga — each step has a compensating action.
//   Step 1: lockSeats()      → compensate: releaseSeats()
//   Step 2: pay.Charge()     → compensate: pay.Refund()
//   Step 3: db.ConfirmBooking → compensate: db.CancelBooking()
type Saga struct {
	locker  *seatlock.SeatLocker
	pay     payment.Gateway
	policy  CancellationPolicy
	db      *store.DB
	lockTTL time.Duration
}

// NewSaga creates a booking saga with injected dependencies.
func NewSaga(locker *seatlock.SeatLocker, pay payment.Gateway, policy CancellationPolicy, db *store.DB, ttl time.Duration) *Saga {
	return &Saga{locker: locker, pay: pay, policy: policy, db: db, lockTTL: ttl}
}

// transition logs and updates the booking status.
func transition(b *domain.Booking, to domain.BookingStatus, reason string) {
	from := b.Status
	b.Status = to
	fmt.Printf("  %s %s → %s %s", from.Emoji(), from, to.Emoji(), to)
	if reason != "" {
		fmt.Printf("  (%s)", reason)
	}
	fmt.Println()
}

// Run executes the full booking saga for a booking.
func (s *Saga) Run(ctx context.Context, b *domain.Booking) {
	fmt.Printf("\n📋 Booking %s — User: %s, Seats: %v, Total: ₹%.2f\n",
		b.ID, b.UserID, b.SeatIDs, b.TotalAmount)
	fmt.Println(strings.Repeat("─", 65))

	// Print per-seat pricing
	for _, seatID := range b.SeatIDs {
		seat := b.Show.Hall.Seats[seatID]
		price := b.Show.PriceFor(seatID)
		fmt.Printf("  🎫 %s [%s] — ₹%.2f\n", seatID, seat.Category, price)
	}
	fmt.Println()

	// Step 1: Lock all seats in Redis (all-or-nothing)
	transition(b, domain.Pending, "booking initiated")

	lockedSeats, err := s.lockSeats(ctx, b)
	if err != nil {
		transition(b, domain.LockFailed, err.Error())
		transition(b, domain.Cancelled, "no seats to release")
		return
	}
	transition(b, domain.SeatsLocked, fmt.Sprintf("locked %d seats in Redis, TTL=%v", len(lockedSeats), s.lockTTL))

	// Step 2: Charge payment
	transition(b, domain.PaymentProcessing, "contacting payment gateway...")

	paymentID, err := s.pay.Charge(b.UserID, b.TotalAmount, b.ID)
	if err != nil {
		transition(b, domain.PaymentFailed, err.Error())

		// Compensating action: release all locked seats
		fmt.Println("  🔄 COMPENSATING: releasing locked seats...")
		s.releaseSeats(ctx, b, lockedSeats)
		transition(b, domain.Cancelled, "seats released")
		return
	}

	// Step 3: Persist to DB (UNIQUE constraint is the safety net)
	b.PaymentID = paymentID
	err = s.db.ConfirmBooking(b.ID, b.UserID, b.Show.ID, b.SeatIDs, b.TotalAmount, paymentID)
	if err != nil {
		// DB rejected — UNIQUE constraint caught a double-booking!
		fmt.Printf("  🛡️ DB REJECTED: %v\n", err)
		fmt.Println("  🔄 COMPENSATING: releasing Redis locks + refunding payment...")
		s.releaseSeats(ctx, b, lockedSeats)
		s.pay.Refund(paymentID, b.TotalAmount)
		transition(b, domain.Cancelled, "DB safety net prevented double-booking")
		return
	}

	// Step 4: Remove Redis locks (seats now persisted in DB)
	for _, seatID := range lockedSeats {
		s.locker.ConfirmSeat(ctx, b.Show.ID, seatID, b.UserID)
	}
	b.ConfirmedAt = time.Now()
	transition(b, domain.Confirmed, fmt.Sprintf("payment %s, persisted to DB", paymentID))
	fmt.Printf("  📧 Sending confirmation to %s...\n", b.UserID)
}

// Cancel cancels a confirmed booking, computes refund, and releases seats.
func (s *Saga) Cancel(ctx context.Context, b *domain.Booking) float64 {
	if b.Status != domain.Confirmed {
		fmt.Printf("  ⚠️  Cannot cancel — booking is %s, not CONFIRMED\n", b.Status)
		return 0
	}

	now := time.Now()
	b.CancelledAt = now
	refund := s.policy.ComputeRefund(b, now)

	hours := now.Sub(b.ConfirmedAt).Hours()
	fmt.Printf("\n🗑️  Cancelling %s (confirmed %.1f hours ago)\n", b.ID, hours)
	fmt.Println(strings.Repeat("─", 65))

	// Refund
	if refund > 0 && b.PaymentID != "" {
		pct := (refund / b.TotalAmount) * 100
		fmt.Printf("  💰 Refund: ₹%.2f of ₹%.2f (%.0f%%)\n", refund, b.TotalAmount, pct)
		s.pay.Refund(b.PaymentID, refund)
	} else {
		fmt.Printf("  ❌ No refund — cancellation window expired\n")
	}

	// Remove from DB
	s.db.CancelBooking(b.ID)

	b.Status = domain.Cancelled
	fmt.Printf("  %s Booking %s cancelled, seats available again\n", domain.Cancelled.Emoji(), b.ID)
	return refund
}

// lockSeats attempts to lock all requested seats.
// If ANY seat fails, rolls back all already-locked seats (all-or-nothing).
func (s *Saga) lockSeats(ctx context.Context, b *domain.Booking) ([]string, error) {
	var locked []string

	for _, seatID := range b.SeatIDs {
		ok, err := s.locker.HoldSeat(ctx, b.Show.ID, seatID, b.UserID, s.lockTTL)
		if err != nil {
			s.releaseSeats(ctx, b, locked)
			return nil, fmt.Errorf("redis error on seat %s: %w", seatID, err)
		}
		if !ok {
			holder, _ := s.locker.GetHolder(ctx, b.Show.ID, seatID)
			fmt.Printf("  ⚠️  Seat %s already held by %s — rolling back %d locked seats\n",
				seatID, holder, len(locked))
			s.releaseSeats(ctx, b, locked)
			return nil, fmt.Errorf("seat %s unavailable (held by %s)", seatID, holder)
		}
		locked = append(locked, seatID)
		fmt.Printf("  🔒 Seat %s locked for %s\n", seatID, b.UserID)
	}
	return locked, nil
}

// releaseSeats is the compensating action — releases all locked seats.
func (s *Saga) releaseSeats(ctx context.Context, b *domain.Booking, seatIDs []string) {
	for _, seatID := range seatIDs {
		released, _ := s.locker.ReleaseSeat(ctx, b.Show.ID, seatID, b.UserID)
		if released {
			fmt.Printf("  🔓 Seat %s released\n", seatID)
		}
	}
}
