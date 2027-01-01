package candlecache

import (
	"context"
	"errors"
	"strconv"
	"sync/atomic"
	"testing"
	"time"
)

func refreshSeries(t *testing.T, s *Store, now int64) *series {
	t.Helper()
	s.OnMarketWSReconnect()
	s.RegisterSeries("PROBE", "1h", 100*dayMs)
	ser := s.getSeries("PROBE", "1h")
	boundary := now / intervalMs("1h") * intervalMs("1h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 6000*intervalMs("1h")
	ser.verifiedFromMs = boundary - intervalMs("1h")
	ser.verifiedThroughMs = now - 4*60*1000
	ser.feedUnavailable = true
	ser.candles = []Candle{{OpenMs: boundary - intervalMs("1h"), Symbol: "PROBE", Interval: "1h", Open: "100", High: "101", Low: "99", Close: "100", Volume: "10"}, {OpenMs: boundary, Symbol: "PROBE", Interval: "1h", Open: "100", High: "101", Low: "99", Close: "100", Volume: "10"}}
	ser.mu.Unlock()
	return ser
}

func awaitRefresh(t *testing.T, condition func() bool) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for !condition() {
		if time.Now().After(deadline) {
			t.Fatal("repair did not reach expected checkpoint")
		}
		time.Sleep(time.Millisecond)
	}
}

func awaitRefreshDone(t *testing.T, done <-chan struct{}) {
	t.Helper()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("repair did not finish")
	}
}

func assertRefreshSlotsFree(t *testing.T, s *Store) {
	t.Helper()
	if len(s.fetchSem)+len(s.budget.priorityAdmission)+len(s.budget.admission)+len(s.budget.visibleAdmission) != 0 {
		t.Fatal("repair leaked admission or HTTP slot")
	}
}

func TestClosedReadsDoNotImplicitlyRenewFormingTails(t *testing.T) {
	var calls atomic.Int32
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { calls.Add(1); return nil, nil }, 1000000)
	now := time.Now().UnixMilli()
	ser := refreshSeries(t, s, now)
	for cycle := 0; cycle < 3; cycle++ {
		ser.mu.Lock()
		ser.verifiedThroughMs = now - 4*60*1000
		ser.mu.Unlock()
		if _, _, ok := s.ServeClosedInfoRequest(snapshotBody("PROBE", "1h", now-90*dayMs, now)); !ok {
			t.Fatal("closed history unavailable")
		}
		time.Sleep(30 * time.Millisecond) // Allow an erroneous async repair to reach the injected fetcher.
	}
	if calls.Load() != 0 {
		t.Fatalf("closed-only reads renewed live tails %d times", calls.Load())
	}
	// A boundary that still needs finalization must remain repairable explicitly.
	boundary := now / intervalMs("1h") * intervalMs("1h")
	ser.mu.Lock()
	ser.verifiedThroughMs = boundary - 1
	ser.mu.Unlock()
	s.HydrateProvenanceInfoRequest(snapshotBody("PROBE", "1h", now-90*dayMs, now))
	awaitRefresh(t, func() bool { return calls.Load() > 0 })
	awaitRefresh(t, func() bool { _, ok := s.tailRepairs.Load("PROBE|1h"); return !ok })
}

func TestQueuedRepairReusesAuthoritativeProof(t *testing.T) {
	for _, queue := range []string{"admission", "HTTP slot"} {
		t.Run(queue, func(t *testing.T) {
			var calls atomic.Int32
			s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { calls.Add(1); return nil, nil }, 1000000)
			now := time.Now().UnixMilli()
			ser := refreshSeries(t, s, now)
			from := now - 2*intervalMs("1h")
			clock := time.Now()
			s.budget = newWeightBudget(1000000, func() time.Time { return clock }, nil)
			initial := s.budget.tokens
			ser.mu.Lock()
			ser.unverifiedGapFromMs = from
			ser.gapGen = 1
			ser.mu.Unlock()
			if queue == "admission" {
				s.budget.priorityAdmission <- struct{}{}
			} else {
				s.fetchSem <- struct{}{}
			}
			done := make(chan struct{})
			go func() { s.repairOnDemand("PROBE", "1h", from); close(done) }()
			awaitRefresh(t, func() bool {
				s.budget.mu.Lock()
				defer s.budget.mu.Unlock()
				if queue == "admission" {
					return s.budget.repairWaiters > 0
				}
				return s.budget.tokens < initial
			})
			s.applyFetchedRange(ser, nil, from, time.Now().UnixMilli(), 1)
			ser.mu.RLock()
			revision, through := ser.revision, ser.verifiedThroughMs
			ser.mu.RUnlock()
			if queue == "admission" {
				<-s.budget.priorityAdmission
			} else {
				<-s.fetchSem
			}
			awaitRefreshDone(t, done)
			if calls.Load() != 0 {
				t.Fatalf("satisfied repair repeated %d upstream reads", calls.Load())
			}
			ser.mu.RLock()
			defer ser.mu.RUnlock()
			if ser.revision != revision || ser.verifiedThroughMs != through {
				t.Fatal("reused proof was merged again or advanced without a fetch")
			}
			if s.budget.tokens != initial {
				t.Fatalf("unused reservation not refunded exactly once: %v != %v", s.budget.tokens, initial)
			}
			assertRefreshSlotsFree(t, s)
		})
	}
}

func TestQueuedRepairAbsorbsEarlierRangeAndRechargesWeight(t *testing.T) {
	for _, hours := range []int64{6, 129, 5000} {
		t.Run(strconv.FormatInt(hours, 10)+"h", func(t *testing.T) {
			now := time.Now().UnixMilli()
			recent := now - 2*intervalMs("1h")
			earlier := now - hours*intervalMs("1h")
			var starts, ends []int64
			var reserved []float64
			s := New(nil, 1000000)
			s.fetch = func(_ context.Context, p FetchPlan) (FetchResult, error) {
				starts = append(starts, p.FromMs)
				ends = append(ends, p.throughAt(time.Now().UnixMilli()))
				s.budget.mu.Lock()
				reserved = append(reserved, s.budget.burst-s.budget.tokens)
				s.budget.mu.Unlock()
				return FetchResult{ThroughMs: ends[len(ends)-1]}, nil
			}
			ser := refreshSeries(t, s, now)
			clock := time.Now()
			s.budget = newWeightBudget(1000000, func() time.Time { return clock }, nil)
			ser.mu.Lock()
			ser.unverifiedGapFromMs = recent
			ser.gapGen = 1
			ser.mu.Unlock()
			s.fetchSem <- struct{}{} // Expansion occurs after the first weight was reserved.
			done := make(chan struct{})
			go func() { s.repairOnDemand("PROBE", "1h", recent); close(done) }()
			awaitRefresh(t, func() bool { s.budget.mu.Lock(); defer s.budget.mu.Unlock(); return s.budget.tokens < s.budget.burst })
			ser.mu.Lock()
			ser.unverifiedGapFromMs = earlier
			ser.gapGen++
			ser.mu.Unlock()
			s.repairOnDemand("PROBE", "1h", earlier)
			<-s.fetchSem
			awaitRefreshDone(t, done)
			expected := 1
			if hours > maxCandlesPerFetch {
				expected = 2
			}
			if len(starts) != expected || starts[0] != earlier {
				t.Fatalf("ranges=%v, wanted %d starting at %d", starts, expected, earlier)
			}
			for i := range starts {
				if ends[i]-starts[i] > maxCandlesPerFetch*intervalMs("1h") {
					t.Fatal("expanded request exceeded chunk cap")
				}
				if i > 0 && starts[i] != ends[i-1] {
					t.Fatal("chunk seam skipped")
				}
			}
			weight := 20 + min(maxCandlesPerFetch, int(ends[0]/intervalMs("1h")-earlier/intervalMs("1h"))+1)/60
			if reserved[0] != float64(weight) {
				t.Fatalf("expanded reservation=%v want %d", reserved[0], weight)
			}
			ser.mu.RLock()
			gap := ser.unverifiedGapFromMs
			ser.mu.RUnlock()
			if gap != 0 {
				t.Fatalf("expanded gap was not repaired: %d", gap)
			}
			assertRefreshSlotsFree(t, s)
		})
	}
}

func TestRepairFollowsDemandArrivingDuringFetch(t *testing.T) {
	now := time.Now().UnixMilli()
	recent := now - 2*intervalMs("1h")
	earlier := now - 6*intervalMs("1h")
	entered, release := make(chan struct{}), make(chan struct{})
	var starts []int64
	s := New(func(_ context.Context, _ string, _ string, from, _ int64) ([]Candle, error) {
		starts = append(starts, from)
		if len(starts) == 1 {
			close(entered)
			<-release
		}
		return nil, nil
	}, 1000000)
	ser := refreshSeries(t, s, now)
	ser.mu.Lock()
	ser.unverifiedGapFromMs = recent
	ser.gapGen = 1
	ser.mu.Unlock()
	done := make(chan struct{})
	go func() { s.repairOnDemand("PROBE", "1h", recent); close(done) }()
	awaitRefreshDone(t, entered)
	ser.mu.Lock()
	ser.unverifiedGapFromMs = earlier
	ser.gapGen++
	ser.mu.Unlock()
	s.repairOnDemand("PROBE", "1h", earlier)
	close(release)
	awaitRefreshDone(t, done)
	if len(starts) != 2 || starts[0] != recent || starts[1] != earlier {
		t.Fatalf("in-flight range expansion lost: %v", starts)
	}
	ser.mu.RLock()
	gap := ser.unverifiedGapFromMs
	ser.mu.RUnlock()
	if gap != 0 {
		t.Fatal("new gap generation not repaired")
	}
	assertRefreshSlotsFree(t, s)
}

func TestRepairCheckpointRequiresCompleteFreshProof(t *testing.T) {
	now := int64(1800000000000) + 30*time.Minute.Milliseconds()
	from := now - 2*intervalMs("1h")
	for _, name := range []string{"complete", "missing coverage", "narrow coverage", "narrow proof", "unresolved gap", "old proof", "prior bucket", "future proof", "before goal", "new generation", "earlier demand"} {
		t.Run(name, func(t *testing.T) {
			ser := &series{intervalMs: intervalMs("1h"), coverageStartMs: from, verifiedFromMs: from, verifiedThroughMs: now}
			flight := &tailRepairFlight{from: from}
			checkpoint := &repairCheckpoint{series: ser, flight: flight, from: from, through: now - 1000}
			switch name {
			case "missing coverage":
				ser.coverageStartMs = 0
			case "narrow coverage":
				ser.coverageStartMs = from + 1
			case "narrow proof":
				ser.verifiedFromMs = from + 1
			case "unresolved gap":
				ser.unverifiedGapFromMs = from
			case "old proof":
				ser.verifiedThroughMs = now - 3*time.Minute.Milliseconds()
			case "prior bucket":
				ser.verifiedThroughMs = now/intervalMs("1h")*intervalMs("1h") - 1
			case "future proof":
				ser.verifiedThroughMs = now + 1
			case "before goal":
				ser.verifiedThroughMs = now - 1001
			case "new generation":
				ser.gapGen = 1
			case "earlier demand":
				flight.from--
			}
			want := repairCurrent
			if name == "complete" {
				want = repairSatisfied
			}
			if name == "new generation" || name == "earlier demand" {
				want = repairChanged
			}
			if got := checkpoint.check(now); got != want {
				t.Fatalf("status=%v want %v", got, want)
			}
		})
	}
}

func TestQueuedRepairCancellationRefundsReservation(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		t.Error("cancelled repair dispatched")
		return nil, errors.New("unexpected fetch")
	}, 1000000)
	now := time.Now().UnixMilli()
	refreshSeries(t, s, now)
	clock := time.Now()
	s.budget = newWeightBudget(1000000, func() time.Time { return clock }, nil)
	s.fetchSem <- struct{}{}
	done := make(chan struct{})
	go func() { s.repairWithContext(ctx, "PROBE", "1h", now-2*intervalMs("1h")); close(done) }()
	awaitRefresh(t, func() bool { s.budget.mu.Lock(); defer s.budget.mu.Unlock(); return s.budget.tokens < s.budget.burst })
	cancel()
	awaitRefreshDone(t, done)
	<-s.fetchSem
	if s.budget.tokens != s.budget.burst {
		t.Fatal("cancelled repair spent unused weight")
	}
	assertRefreshSlotsFree(t, s)
}

func TestRepairAbsorbsEarlierDemandWithoutNewGap(t *testing.T) {
	now := time.Now().UnixMilli()
	recent := now - 2*intervalMs("1h")
	earlier := now - 6*intervalMs("1h")
	entered, release := make(chan struct{}), make(chan struct{})
	var starts []int64
	s := New(func(_ context.Context, _ string, _ string, from, _ int64) ([]Candle, error) {
		starts = append(starts, from)
		if len(starts) == 1 {
			close(entered)
			<-release
		}
		return nil, nil
	}, 1000000)
	refreshSeries(t, s, now)
	done := make(chan struct{})
	go func() { s.repairOnDemand("PROBE", "1h", recent); close(done) }()
	awaitRefreshDone(t, entered)
	// Range expansion is a consumer requirement, even without a changed gap marker.
	s.repairOnDemand("PROBE", "1h", earlier)
	close(release)
	awaitRefreshDone(t, done)
	if len(starts) != 2 || starts[1] != earlier {
		t.Fatalf("earlier consumer demand was lost: %v", starts)
	}
	assertRefreshSlotsFree(t, s)
}

func TestRepairCallerRetriesCompletedFlight(t *testing.T) {
	now := time.Now().UnixMilli()
	from := now - 6*intervalMs("1h")
	var calls atomic.Int32
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { calls.Add(1); return nil, nil }, 1000000)
	refreshSeries(t, s, now)
	retired := &tailRepairFlight{finished: true, from: now - 2*intervalMs("1h"), done: make(chan struct{})}
	s.tailRepairs.Store("PROBE|1h", retired)
	done := make(chan struct{})
	go func() { s.repairOnDemand("PROBE", "1h", from); close(done) }()
	awaitRefresh(t, func() bool { retired.mu.Lock(); defer retired.mu.Unlock(); return retired.from == from })
	s.tailRepairs.Delete("PROBE|1h")
	close(retired.done)
	awaitRefreshDone(t, done)
	if calls.Load() != 1 {
		t.Fatalf("caller lost at completion handoff: fetches=%d", calls.Load())
	}
	assertRefreshSlotsFree(t, s)
}
