// Package payment defines the payment interface and implementations.
// Strategy pattern: swap real gateway for mock in tests/demos.
package payment

import (
	"fmt"
	"math/rand"
	"time"
)

// Gateway is the payment service interface.
// Pattern: Strategy — define the interface, swap implementations.
//   - Production: StripeGateway, RazorpayGateway
//   - Testing:    MockGateway (configurable failure rate)
//
// Also implements Dependency Inversion Principle (DIP):
// booking.Saga depends on this interface, not on a concrete Stripe SDK.
type Gateway interface {
	Charge(userID string, amount float64, bookingID string) (paymentID string, err error)
	Refund(paymentID string, amount float64) error
}

// MockGateway simulates payment with configurable failure rate.
type MockGateway struct {
	FailRate float64       // 0.0 = always succeed, 1.0 = always fail
	Latency  time.Duration // simulated gateway latency
}

func NewMockGateway(failRate float64) *MockGateway {
	return &MockGateway{
		FailRate: failRate,
		Latency:  time.Duration(500+rand.Intn(1500)) * time.Millisecond,
	}
}

func (m *MockGateway) Charge(userID string, amount float64, bookingID string) (string, error) {
	time.Sleep(m.Latency) // simulate gateway latency
	if rand.Float64() < m.FailRate {
		return "", fmt.Errorf("payment declined for user %s (amount: ₹%.2f)", userID, amount)
	}
	paymentID := fmt.Sprintf("PAY-%s-%d", bookingID, time.Now().UnixMilli())
	return paymentID, nil
}

func (m *MockGateway) Refund(paymentID string, amount float64) error {
	time.Sleep(300 * time.Millisecond) // simulate refund latency
	fmt.Printf("  💸 Refund ₹%.2f processed for %s\n", amount, paymentID)
	return nil
}
