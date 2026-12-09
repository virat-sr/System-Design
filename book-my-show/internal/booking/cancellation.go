// Package booking implements the booking saga and cancellation policies.
package booking

import (
	"time"

	"book-my-show/internal/domain"
)

// CancellationPolicy computes the refund amount for a cancelled booking.
// Pattern: Strategy — swap refund rules without touching saga logic.
//   - TimedRefundPolicy: time-based (100%/50%/0%)
//   - Could add: FlexRefundPolicy (always 100%), NoRefundPolicy, etc.
type CancellationPolicy interface {
	ComputeRefund(booking *domain.Booking, cancelledAt time.Time) float64
}

// TimedRefundPolicy implements a time-based refund schedule:
//   - ≤2 hours after confirmation: 100% refund
//   - ≤24 hours: 50% refund
//   - >24 hours: no refund
type TimedRefundPolicy struct{}

func (p TimedRefundPolicy) ComputeRefund(b *domain.Booking, cancelledAt time.Time) float64 {
	if b.ConfirmedAt.IsZero() {
		return b.TotalAmount // never confirmed = full refund
	}
	hours := cancelledAt.Sub(b.ConfirmedAt).Hours()
	switch {
	case hours <= 2:
		return b.TotalAmount
	case hours <= 24:
		return b.TotalAmount * 0.5
	default:
		return 0
	}
}
