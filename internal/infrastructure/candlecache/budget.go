package candlecache

import (
	"context"
	"hyperliquid-go/internal/infrastructure/hlratelimit"
	"hyperliquid-go/internal/infrastructure/infogovernor"
	"sync"
	"time"
)

// weightBudget paces candle fetches against a self-managed weight allowance so
// warm-up, backfill, and on-demand warms leave the bulk of Hyperliquid's per-IP
// budget to live dashboard traffic. It is not the per-address
// services.RateLimiter, which can't block until capacity frees up.
//
// It is a token bucket, not a fixed window: a fixed window lets the preloader
// spend the entire minute's allowance in one instant at startup (windowStart=0
// → reset → full burst), and that back-to-back burst spikes HL's per-IP limit,
// which 429s the interactive passthrough chart loads happening at the same time.
// The bucket refills continuously at perMin and caps the instantaneous burst, so
// the same average rate is spread into a smooth stream that leaves steady
// headroom for foreground navigation.
//
// Interactive chart loads never wait on this budget: the proxy serves cold
// charts straight from passthrough and only the background warm folds them in.
type weightBudget struct {
	mu     sync.Mutex
	perSec float64
	burst  float64 // max tokens — bounds the instantaneous burst
	tokens float64
	last   time.Time
	now    func() time.Time
	// sleep, when set, is a test clock: it returns after advancing fake time.
	// Production leaves it nil so wait() can interrupt a real timer on cancel
	// instead of finishing a 1.5s refill sleep after Ctrl+C.
	sleep func(time.Duration)
	// Channel admission permits cancellation while queued. Recent verification
	// has a separate admission lane but shares every token with deep backfill.
	// At most four priority reservations can precede a waiting normal caller.
	admission          chan struct{}
	priorityAdmission  chan struct{}
	visibleAdmission   chan struct{}
	normalWaiters      int
	normalWaiterWeight int
	repairWaiters      int
	visibleWaiters     int
	priorityRuns       int
	visibleRuns        int
	// observeWait, when set, receives the total time each wait() call spent
	// blocked (only calls that actually blocked). Metrics hook; never nil-checked
	// under mu — read via the setter-owned field on the wait path only.
	observeWait func(time.Duration)
}

func newWeightBudget(perMin int, now func() time.Time, sleep func(time.Duration)) *weightBudget {
	if perMin <= 0 {
		perMin = 600
	}
	// Cap the burst to ~10s of allowance (a couple of heavy candle fetches), with
	// a floor so a single heavy fetch always fits. This is what kills the startup
	// dump while preserving the perMin average.
	burst := float64(perMin) / 6
	if burst < 100 {
		burst = 100
	}
	return &weightBudget{
		admission:         make(chan struct{}, 1),
		priorityAdmission: make(chan struct{}, 1),
		visibleAdmission:  make(chan struct{}, 1),
		perSec:            float64(perMin) / 60.0,
		burst:             burst,
		tokens:            burst,
		now:               now,
		sleep:             sleep,
	}
}

// reserve tries to consume weight tokens. On success returns (true, 0). When the
// bucket is short it returns (false, d) where d is how long until enough refills.
// A request heavier than the burst ceiling is capped to it (gets the bucket to
// itself) rather than blocking forever.
func (b *weightBudget) reserve(weight int) (bool, time.Duration) {
	return b.reserveWithPriority(weight, false)
}

func (b *weightBudget) reserveWithPriority(weight int, priority bool) (bool, time.Duration) {
	return b.reserveForConsumer(weight, priority, false)
}

func (b *weightBudget) reserveForConsumer(weight int, priority, visible bool) (bool, time.Duration) {
	w := float64(weight)
	if w > b.burst {
		w = b.burst
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	if priority && b.normalWaiters > 0 && b.priorityRuns >= 4 &&
		(b.sleep != nil || hlratelimit.HasCapacity(infogovernor.Background, max(20, b.normalWaiterWeight))) {
		return false, 100 * time.Millisecond
	}
	if visible && b.repairWaiters > 0 && b.visibleRuns >= 4 ||
		!visible && priority && b.visibleWaiters > 0 && b.visibleRuns < 4 ||
		!priority && b.visibleWaiters > 0 && b.priorityRuns < 4 {
		return false, 100 * time.Millisecond
	}
	now := b.now()
	if b.last.IsZero() {
		b.last = now
	}
	b.tokens += now.Sub(b.last).Seconds() * b.perSec
	if b.tokens > b.burst {
		b.tokens = b.burst
	}
	b.last = now
	if b.tokens >= w || (visible && b.sleep == nil && b.tokens+b.burst >= w) {
		// A request above burst is admitted at burst, then pays its full cost.
		// Otherwise 5000-row requests would silently spend only 100 of 103.
		b.tokens -= float64(weight)
		if priority {
			b.priorityRuns++
			if visible {
				b.visibleRuns++
			} else {
				b.visibleRuns = 0
			}
		} else {
			b.priorityRuns = 0
		}
		return true, 0
	}
	effectiveTokens := b.tokens
	if visible && b.sleep == nil {
		effectiveTokens += b.burst
	}
	wait := time.Duration((w - effectiveTokens) / b.perSec * float64(time.Second))
	if wait <= 0 {
		wait = time.Millisecond // rounding floor — never busy-spin
	}
	return false, wait
}

// wait blocks until the given weight is available, then consumes it. Callers
// are serialized within their admission lane so concurrent background streams take fair
// turns instead of racing each refill. A canceled ctx returns immediately
// without taking tokens, so shutdown does not drain the bucket one sleep
// at a time for hydrates that can no longer fetch.
func (b *weightBudget) wait(ctx context.Context, weight int) error {
	return b.waitWithPriority(ctx, weight, false)
}

func (b *weightBudget) waitWithPriority(ctx context.Context, weight int, priority bool) error {
	release, err := b.acquireWithPriority(ctx, weight, priority)
	if err == nil {
		release()
	}
	return err
}

// acquireWithPriority retains lane admission until the caller finishes its HTTP
// attempt. Otherwise background callers can all pay the budget, release their
// admission, and build an unbounded FIFO at fetchSem ahead of urgent repairs.
// At most one caller per budget lane can now wait for that shared HTTP slot.
func (b *weightBudget) acquireWithPriority(ctx context.Context, weight int, priority bool) (func(), error) {
	if ctx == nil {
		ctx = context.Background()
	}
	started := b.now()
	visible := priority && infogovernor.LaneFromContext(ctx, infogovernor.Background) == infogovernor.VisibleChart
	admission := b.admission
	b.mu.Lock()
	if visible {
		admission = b.visibleAdmission
		b.visibleWaiters++
	} else if priority {
		admission = b.priorityAdmission
		b.repairWaiters++
	} else {
		b.normalWaiters++
	}
	b.mu.Unlock()
	releaseWaiter := func() {
		b.mu.Lock()
		if visible {
			b.visibleWaiters--
		} else if priority {
			b.repairWaiters--
		} else {
			b.normalWaiters--
		}
		b.mu.Unlock()
	}
	defer func() {
		if d := b.now().Sub(started); d > 0 && b.observeWait != nil {
			b.observeWait(d)
		}
	}()
	select {
	case admission <- struct{}{}:
	case <-ctx.Done():
		releaseWaiter()
		return nil, ctx.Err()
	}
	if !priority {
		b.mu.Lock()
		b.normalWaiterWeight = weight
		b.mu.Unlock()
	}
	release := func() {
		if !priority {
			b.mu.Lock()
			b.normalWaiterWeight = 0
			b.mu.Unlock()
		}
		<-admission
		releaseWaiter()
	}
	for {
		if err := ctx.Err(); err != nil {
			release()
			return nil, err
		}
		if !priority && b.sleep == nil {
			if err := hlratelimit.WaitForCapacity(ctx, infogovernor.Background, weight); err != nil {
				release()
				return nil, err
			}
		}
		ok, d := b.reserveForConsumer(weight, priority, visible)
		if ok {
			return release, nil
		}
		if err := b.sleepCtx(ctx, d); err != nil {
			release()
			return nil, err
		}
	}
}

func (b *weightBudget) sleepCtx(ctx context.Context, d time.Duration) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if d <= 0 {
		return nil
	}
	if b.sleep != nil {
		b.sleep(d)
		return ctx.Err()
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

// charge deducts weight from the bucket WITHOUT blocking, allowing the token
// balance to go negative. It is for interactive passthrough chart loads, which
// must never wait — but whose Hyperliquid IP-weight should still count against
// the shared budget so the background warm-up (which does wait() on the same
// budget) yields to them. A burst of foreground loads drives tokens negative,
// which stalls the preloader until they refill, freeing the per-IP allowance for
// the chart the user is actively loading.
func (b *weightBudget) charge(weight int) {
	b.mu.Lock()
	defer b.mu.Unlock()
	now := b.now()
	if b.last.IsZero() {
		b.last = now
	}
	b.tokens += now.Sub(b.last).Seconds() * b.perSec
	if b.tokens > b.burst {
		b.tokens = b.burst
	}
	b.last = now
	b.tokens -= float64(weight)
	if b.tokens < -b.burst {
		b.tokens = -b.burst
	}
}

// penalize is a live correction on top of the steady configured rate: a real
// 429 means Hyperliquid's actual per-IP allowance right now is tighter than
// perMin assumes (other subsystems sharing the IP, or the assumption simply
// being optimistic), and the token bucket has no way to know that on its own
// — it just keeps refilling at the configured rate regardless of what
// upstream is actually saying. Zeroing the bucket forces every background
// wait() caller to pause for a full burst-window's worth of refill, handing
// that headroom to interactive traffic right when a collision is actually
// observed, rather than waiting out the average-rate assumption. Self-heals
// via the same continuous refill as everywhere else, so it can't wedge.
func (b *weightBudget) penalize() {
	b.mu.Lock()
	defer b.mu.Unlock()
	now := b.now()
	if b.last.IsZero() {
		b.last = now
	}
	b.tokens += now.Sub(b.last).Seconds() * b.perSec
	if b.tokens > b.burst {
		b.tokens = b.burst
	}
	b.last = now
	if b.tokens > 0 {
		b.tokens = 0
	}
}
