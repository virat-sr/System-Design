// Thundering Herd: what happens when 1000 clients all retry at the same instant.
//
// Run:
//   go run . -noJitter    -- without jitter (thundering herd)
//   go run .              -- with jitter (spread out)
//   go run . -both        -- side by side comparison
package main

import (
	"flag"
	"fmt"
	"math"
	"math/rand"
	"sync"
	"sync/atomic"
	"time"
)

// MockProvider simulates a notification provider (like SES/Twilio/FCM)
// with a rate limit. If too many requests arrive in a short window, it
// returns 429 Too Many Requests.
type MockProvider struct {
	name          string
	maxPerSecond  int
	mu            sync.Mutex
	windowStart   time.Time
	windowCount   int
	totalAccepted int64
	totalRejected int64
	peakPerSecond int
}

func NewProvider(name string, maxPerSec int) *MockProvider {
	return &MockProvider{
		name:         name,
		maxPerSecond: maxPerSec,
		windowStart:  time.Now(),
	}
}

func (p *MockProvider) Send() bool {
	p.mu.Lock()
	defer p.mu.Unlock()

	now := time.Now()
	if now.Sub(p.windowStart) >= time.Second {
		// Track peak
		if p.windowCount > p.peakPerSecond {
			p.peakPerSecond = p.windowCount
		}
		p.windowStart = now
		p.windowCount = 0
	}

	p.windowCount++
	if p.windowCount > p.maxPerSecond {
		atomic.AddInt64(&p.totalRejected, 1)
		return false // 429 rate limited
	}

	atomic.AddInt64(&p.totalAccepted, 1)
	// Simulate provider latency
	time.Sleep(time.Duration(rand.Intn(5)) * time.Millisecond)
	return true
}

func (p *MockProvider) Stats() (accepted, rejected int64, peak int) {
	p.mu.Lock()
	if p.windowCount > p.peakPerSecond {
		p.peakPerSecond = p.windowCount
	}
	peak = p.peakPerSecond
	p.mu.Unlock()
	return atomic.LoadInt64(&p.totalAccepted),
		atomic.LoadInt64(&p.totalRejected), peak
}

// retryWithBackoff retries a send with exponential backoff.
// If jitter=true, adds random offset to prevent thundering herd.
func retryWithBackoff(provider *MockProvider, maxRetries int,
	baseBackoff time.Duration, jitter bool) bool {

	for attempt := 0; attempt <= maxRetries; attempt++ {
		if provider.Send() {
			return true
		}

		if attempt < maxRetries {
			delay := baseBackoff * time.Duration(math.Pow(2, float64(attempt)))
			if jitter {
				// Add random jitter: 0 to 100% of delay
				jitterAmount := time.Duration(rand.Int63n(int64(delay)))
				delay += jitterAmount
			}
			time.Sleep(delay)
		}
	}
	return false
}

func runSimulation(name string, numClients int, provider *MockProvider,
	jitter bool) {

	fmt.Printf("\n--- %s (%d clients, jitter=%v) ---\n\n", name, numClients, jitter)

	var wg sync.WaitGroup
	var succeeded int64
	var failed int64

	start := time.Now()

	// All clients start their first retry at roughly the same time
	// (simulating a provider that just came back after an outage)
	for i := 0; i < numClients; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			ok := retryWithBackoff(provider, 4, 50*time.Millisecond, jitter)
			if ok {
				atomic.AddInt64(&succeeded, 1)
			} else {
				atomic.AddInt64(&failed, 1)
			}
		}()
	}

	wg.Wait()
	elapsed := time.Since(start)
	accepted, rejected, peak := provider.Stats()

	fmt.Printf("  Results:\n")
	fmt.Printf("    Clients:        %d\n", numClients)
	fmt.Printf("    Succeeded:      %d\n", succeeded)
	fmt.Printf("    Failed:         %d\n", failed)
	fmt.Printf("    Total accepted: %d\n", accepted)
	fmt.Printf("    Total rejected: %d (429 rate limited)\n", rejected)
	fmt.Printf("    Peak req/sec:   %d (provider limit: %d)\n", peak, provider.maxPerSecond)
	fmt.Printf("    Time:           %v\n", elapsed.Round(time.Millisecond))

	if rejected > 0 {
		fmt.Printf("    Wasted work:    %.1f%% of requests were rejected\n",
			float64(rejected)/float64(accepted+rejected)*100)
	}
}

func main() {
	noJitter := flag.Bool("noJitter", false, "run without jitter (thundering herd)")
	both := flag.Bool("both", false, "run both side by side")
	flag.Parse()

	numClients := 500
	providerLimit := 100 // provider accepts 100 req/sec

	fmt.Println("=== Thundering Herd Simulation ===")
	fmt.Printf("\nScenario: Provider was down, just recovered.\n")
	fmt.Printf("%d clients all retry at the same instant.\n", numClients)
	fmt.Printf("Provider rate limit: %d req/sec.\n", providerLimit)

	if *both || *noJitter {
		provider1 := NewProvider("SES", providerLimit)
		runSimulation("WITHOUT jitter (thundering herd)", numClients, provider1, false)
	}

	if *both || !*noJitter {
		provider2 := NewProvider("SES", providerLimit)
		runSimulation("WITH jitter (spread out)", numClients, provider2, true)
	}

	if *both {
		fmt.Println("\n--- Summary ---")
		fmt.Println("  Without jitter: clients slam the provider simultaneously")
		fmt.Println("    -> massive 429 rejections, wasted retries, some clients never succeed")
		fmt.Println("  With jitter: retries spread over time")
		fmt.Println("    -> fewer rejections, more clients succeed, provider stays healthy")
	}
}
