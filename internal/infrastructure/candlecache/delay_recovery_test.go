package candlecache

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"sync"
	"testing"
	"time"

	"hyperliquid-go/internal/infrastructure/infogovernor"
)

type delayAuditTransport func(*http.Request) (*http.Response, error)

func (f delayAuditTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func delayAuditResponse(status int) *http.Response {
	return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader("[]"))}
}

func TestProductionRepairRetainsHTTPPriority(t *testing.T) {
	var lane infogovernor.Lane
	client := &http.Client{Transport: delayAuditTransport(func(r *http.Request) (*http.Response, error) {
		lane = infogovernor.LaneFromContext(r.Context(), infogovernor.Execution)
		return delayAuditResponse(200), nil
	})}
	s := NewWithFetcher(NewHTTPFetcher(client, "https://delay-audit.invalid", nil), 1000000)
	s.OnMarketWSReconnect()
	s.RegisterSeries("TEST", "5m", 20*dayMs)
	now := time.Now().UnixMilli()
	ser := s.getSeries("TEST", "5m")
	ser.coverageStartMs = now - 21*dayMs
	ser.verifiedThroughMs = now - 3600000
	ser.candles = []Candle{{OpenMs: now - 3600000}}
	ser.unverifiedGapFromMs = now - 3600000
	s.repairOnDemand("TEST", "5m", now-3600000)
	t.Logf("production repair reached HTTP transport in lane %s", lane.String())
	if lane == infogovernor.Background {
		t.Error("urgent repair priority is lost at the real HTTP fetcher")
	}
}

func TestRepairTargetRefreshesAfterAdmission(t *testing.T) {
	observed := make(chan int64, 1)
	s := New(func(_ context.Context, coin, interval string, from, through int64) ([]Candle, error) {
		observed <- through
		return nil, nil
	}, 1000000)
	s.OnMarketWSReconnect()
	s.RegisterSeries("TEST", "5m", 20*dayMs)
	now := time.Now().UnixMilli()
	ser := s.getSeries("TEST", "5m")
	ser.coverageStartMs = now - 21*dayMs
	ser.verifiedThroughMs = now - 3600000
	ser.candles = []Candle{{OpenMs: now - 3600000}}
	s.budget.priorityAdmission <- struct{}{}
	done := make(chan struct{})
	go func() { s.repairOnDemand("TEST", "5m", now-3600000); close(done) }()
	deadline := time.Now().Add(time.Second)
	for {
		if _, ok := s.tailRepairs.Load("TEST|5m"); ok {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("repair did not queue")
		}
		time.Sleep(time.Millisecond)
	}
	time.Sleep(80 * time.Millisecond)
	releasedAt := time.Now().UnixMilli()
	<-s.budget.priorityAdmission
	through := <-observed
	<-done
	t.Logf("wire target=%d admission release=%d target lag=%dms", through, releasedAt, releasedAt-through)
	if through < releasedAt {
		t.Error("repair verification target was frozen before admission")
	}
}

func TestRetryBackoffYieldsToUrgentRepair(t *testing.T) {
	prior := fetchRetryDelays
	fetchRetryDelays = []time.Duration{100 * time.Millisecond}
	defer func() { fetchRetryDelays = prior }()
	var mu sync.Mutex
	var order []string
	first := make(chan struct{})
	attempts := 0
	client := &http.Client{Transport: delayAuditTransport(func(r *http.Request) (*http.Response, error) {
		var body struct {
			Req struct {
				Coin string `json:"coin"`
			} `json:"req"`
		}
		json.NewDecoder(r.Body).Decode(&body)
		mu.Lock()
		order = append(order, body.Req.Coin)
		if body.Req.Coin == "NORMAL" {
			attempts++
			if attempts == 1 {
				mu.Unlock()
				close(first)
				return delayAuditResponse(503), nil
			}
		}
		mu.Unlock()
		return delayAuditResponse(200), nil
	})}
	s := NewWithFetcher(NewHTTPFetcher(client, "https://delay-audit.invalid", nil), 1000000)
	now := time.Now().UnixMilli()
	normal := infogovernor.WithLane(context.Background(), infogovernor.Background)
	urgent := infogovernor.WithLane(context.Background(), infogovernor.Enrichment)
	var wg sync.WaitGroup
	wg.Add(2)
	go func() { defer wg.Done(); _, _ = s.fetchChunked(normal, "NORMAL", "5m", now-300000, now) }()
	<-first
	go func() { defer wg.Done(); _, _ = s.fetchChunked(urgent, "URGENT", "5m", now-300000, now) }()
	wg.Wait()
	t.Logf("HTTP attempt order: %v", order)
	if len(order) != 3 || order[1] != "URGENT" {
		t.Error("normal retry sleep held the shared HTTP slot ahead of urgent work")
	}
}

func TestRepairRetriesChargeEachAttemptAndCancelWithoutSlots(t *testing.T) {
	prior := fetchRetryDelays
	fetchRetryDelays = []time.Duration{time.Hour}
	defer func() { fetchRetryDelays = prior }()
	attempted := make(chan struct{})
	client := &http.Client{Transport: delayAuditTransport(func(*http.Request) (*http.Response, error) { close(attempted); return delayAuditResponse(503), nil })}
	s := NewWithFetcher(NewHTTPFetcher(client, "https://delay-audit.invalid", nil), 600)
	fixed := time.Now()
	s.budget.now = func() time.Time { return fixed }
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	now := fixed.UnixMilli()
	go func() { _, err := s.fetchChunked(ctx, "TEST", "5m", now-300000, now); done <- err }()
	<-attempted
	cancel()
	select {
	case err := <-done:
		if err != context.Canceled {
			t.Fatalf("got %v", err)
		}
	case <-time.After(time.Second):
		t.Fatal("backoff ignored cancellation")
	}
	if len(s.fetchSem) != 0 || len(s.budget.admission) != 0 || len(s.budget.priorityAdmission) != 0 {
		t.Fatal("backoff cancellation leaked admission")
	}
	s.budget.mu.Lock()
	tokens := s.budget.tokens
	s.budget.mu.Unlock()
	if tokens != 80 {
		t.Fatalf("one failed attempt should cost 20, tokens=%f", tokens)
	}
}

func TestChartTailPlanPreservesNewGapAndPreviousBucket(t *testing.T) {
	s := New(nil, 1000000)
	s.OnMarketWSReconnect()
	s.RegisterSeries("TEST", "1h", 190*dayMs)
	now := time.Now().UnixMilli()
	ms := intervalMs("1h")
	current := now / ms * ms
	ser := s.getSeries("TEST", "1h")
	ser.coverageStartMs = now - 191*dayMs
	ser.verifiedThroughMs = now - 300000
	ser.candles = []Candle{{OpenMs: current - ms, Symbol: "TEST", Interval: "1h"}, {OpenMs: current, Symbol: "TEST", Interval: "1h"}}
	body := snapshotBody("TEST", "1h", now-190*dayMs, now)
	request, merge, ok := s.ChartTailRequest(body)
	if !ok {
		t.Fatal("covered history did not get suffix plan")
	}
	_, _, from, _, _ := parseSnapshotReq(request)
	if from > current-ms {
		t.Fatal("repair skipped the preceding unfinished bucket")
	}
	ser.mu.Lock()
	ser.gapGen++
	ser.unverifiedGapFromMs = current - ms
	ser.mu.Unlock()
	merge([]Candle{{OpenMs: current, Symbol: "TEST", Interval: "1h"}})
	ser.mu.RLock()
	gap := ser.unverifiedGapFromMs
	ser.mu.RUnlock()
	if gap == 0 {
		t.Fatal("old repair cleared a newer WS gap")
	}
	if _, _, ok := s.ServeChartInfoRequest(body); ok {
		t.Fatal("new gap served as verified")
	}
	// Missing depth and historical reads must retain the full-fetch path.
	inner := body["req"].(map[string]interface{})
	inner["startTime"] = now - 200*dayMs
	if _, _, ok := s.ChartTailRequest(body); ok {
		t.Fatal("missing depth accepted as suffix-only")
	}
	inner["startTime"] = current - 4*ms
	inner["endTime"] = current - 2*ms
	if _, _, ok := s.ChartTailRequest(body); ok {
		t.Fatal("fixed historical request extended as tail repair")
	}
}

func TestHTTPFetcherHonorsExplicitVisibleAndBroadWarmLanes(t *testing.T) {
	for _, visible := range []bool{false, true} {
		t.Run(map[bool]string{false: "broad warm", true: "visible source repair"}[visible], func(t *testing.T) {
			want := infogovernor.Background
			ctx := infogovernor.WithLane(context.Background(), infogovernor.Background)
			if visible {
				want = infogovernor.VisibleChart
				ctx = infogovernor.WithLane(infogovernor.WithLane(context.Background(), infogovernor.Enrichment), want)
			}
			client := &http.Client{Transport: delayAuditTransport(func(req *http.Request) (*http.Response, error) {
				if got := infogovernor.LaneFromContext(req.Context(), infogovernor.Execution); got != want {
					t.Errorf("HTTP lane=%s want=%s", got.String(), want.String())
				}
				return delayAuditResponse(200), nil
			})}
			s := NewWithFetcher(NewHTTPFetcher(client, "https://delay-audit.invalid", nil), 1000000)
			now := time.Now().UnixMilli()
			if _, err := s.fetchChunked(ctx, "TEST", "5m", now-300000, now); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestVisibleRepairPromotesQueuedHydration(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	called := make(chan infogovernor.Lane, 2)
	s := New(func(ctx context.Context, coin, interval string, from, through int64) ([]Candle, error) {
		called <- infogovernor.LaneFromContext(ctx, infogovernor.Background)
		return nil, nil
	}, 1000000)
	s.lifecycleCtx = ctx
	s.OnMarketWSReconnect()
	s.RegisterSeries("TEST", "5m", 20*dayMs)
	now := time.Now().UnixMilli()
	ser := s.getSeries("TEST", "5m")
	ser.coverageStartMs = now - 21*dayMs
	ser.verifiedThroughMs = now - 3600000
	ser.candles = []Candle{{OpenMs: now - 3600000}}
	ser.unverifiedGapFromMs = now - 3600000
	// The hydration queue is blocked before local admission; a visible consumer
	// must promote this same flight rather than silently inherit its old queue.
	s.budget.priorityAdmission <- struct{}{}
	defer func() { <-s.budget.priorityAdmission }()
	oldDone := make(chan struct{})
	go func() { s.repairOnDemand("TEST", "5m", now-3600000); close(oldDone) }()
	deadline := time.Now().Add(time.Second)
	for {
		if _, ok := s.tailRepairs.Load("TEST|5m"); ok {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("hydration did not queue")
		}
		time.Sleep(time.Millisecond)
	}
	visibleDone := make(chan struct{})
	go func() {
		s.repairWithContext(infogovernor.WithLane(ctx, infogovernor.VisibleChart), "TEST", "5m", now-3600000)
		close(visibleDone)
	}()
	select {
	case lane := <-called:
		if lane != infogovernor.VisibleChart {
			t.Errorf("promoted lane=%s", lane.String())
		}
	case <-time.After(time.Second):
		t.Fatal("visible repair remained behind hydration queue")
	}
	<-oldDone
	<-visibleDone
	if len(called) != 0 {
		t.Fatal("promotion duplicated HTTP work")
	}
}

func TestVisibleBudgetLaneHasBoundedFairness(t *testing.T) {
	now := time.Now()
	b := newWeightBudget(1000000, func() time.Time { return now }, nil)
	b.mu.Lock()
	b.visibleWaiters = 1
	b.repairWaiters = 1
	b.normalWaiters = 1
	b.mu.Unlock()
	for i := 0; i < 4; i++ {
		if ok, _ := b.reserveForConsumer(20, true, false); ok {
			t.Fatal("non-visible repair passed pending visible work")
		}
		if ok, _ := b.reserveForConsumer(20, true, true); !ok {
			t.Fatalf("visible dispatch %d blocked", i)
		}
	}
	if ok, _ := b.reserveForConsumer(20, true, true); ok {
		t.Fatal("visible work starved normal work beyond four dispatches")
	}
	if ok, _ := b.reserveForConsumer(20, false, false); !ok {
		t.Fatal("normal work did not get its bounded turn")
	}
	if ok, _ := b.reserveForConsumer(20, true, true); ok {
		t.Fatal("visible work starved queued hydration beyond four dispatches")
	}
	if ok, _ := b.reserveForConsumer(20, true, false); !ok {
		t.Fatal("hydration did not get its bounded turn")
	}
	if ok, _ := b.reserveForConsumer(20, true, true); !ok {
		t.Fatal("visible dispatch did not resume")
	}
}

func TestPrefetchReadCannotRenewCoveredCvdWithVisibleUrgency(t *testing.T) {
	called := make(chan struct{}, 2)
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		called <- struct{}{}
		return nil, nil
	}, 1000000)
	s.OnMarketWSReconnect()
	s.PrepareChartRequirements("TEST", "4h")
	now := time.Now().UnixMilli()
	for _, interval := range []string{"4h", "5m", "30m"} {
		ser := s.getSeries("TEST", interval)
		ser.candles = []Candle{{OpenMs: now / ser.intervalMs * ser.intervalMs, Symbol: "TEST", Interval: interval}}
		ser.coverageStartMs = now - 601*dayMs
		ser.verifiedThroughMs = now - 3600000
		ser.feedUnavailable = true
	}
	display := s.getSeries("TEST", "4h")
	display.verifiedThroughMs = now
	if _, _, ok := s.ServeChartInfoRequestForConsumer(snapshotBody("TEST", "4h", now-24*3600000, now), false); !ok {
		t.Fatal("prefetch did not serve resident chart")
	}
	select {
	case <-called:
		t.Fatal("prefetch renewed a covered shed CVD feed with visible urgency")
	case <-time.After(30 * time.Millisecond):
	}
}
