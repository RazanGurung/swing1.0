package candlecache

import (
	"context"
	"encoding/json"
	"testing"
	"time"
)

func TestBudgetQueuedCancellationAndResidence(t *testing.T) {
	b := newWeightBudget(600, time.Now, nil)
	b.admission <- struct{}{}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- b.wait(ctx, 20) }()
	cancel()
	select {
	case err := <-done:
		if err != context.Canceled {
			t.Fatal(err)
		}
	case <-time.After(100 * time.Millisecond):
		t.Fatal("cancel blocked behind admission")
	}
	<-b.admission
	measured := make(chan time.Duration, 1)
	b.observeWait = func(d time.Duration) { measured <- d }
	b.admission <- struct{}{}
	go func() { done <- b.wait(context.Background(), 1) }()
	time.Sleep(25 * time.Millisecond)
	<-b.admission
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	if d := <-measured; d < 20*time.Millisecond {
		t.Fatalf("queue residence omitted: %s", d)
	}
}
func TestClosedCvdBucketRequiresEntireVerifiedRange(t *testing.T) {
	s := newTestStore(t)
	bt := time.Now().Truncate(time.Hour).Add(-2 * time.Hour).UnixMilli()
	rows := make([]Candle, 6)
	for i := range rows {
		rows[i] = Candle{OpenMs: bt + int64(i)*300000, Interval: "5m", Open: "100", Close: "101", Volume: "10"}
	}
	inject(t, s, "TEST", "5m", rows)
	ser := s.getSeries("TEST", "5m")
	ser.mu.Lock()
	ser.degraded = true
	ser.verifiedThroughMs = bt + 1800000
	ser.mu.Unlock()
	chart := []Candle{{OpenMs: bt, Interval: "1h", Open: "100", Close: "102", Volume: "60"}}
	if got := s.ComputeCvdDeltas("TEST", chart); got[0].CvdDelta != nil {
		t.Fatal("partial closed bucket enriched")
	}
	if _, ok := s.CvdDeltaForBucket("TEST", bt, bt+3600000); ok {
		t.Fatal("stream accepted truncated source")
	}
	ser.mu.Lock()
	ser.verifiedThroughMs = bt + 3600000
	ser.mu.Unlock()
	got := s.ComputeCvdDeltas("TEST", chart)
	delta, ok := s.CvdDeltaForBucket("TEST", bt, bt+3600000)
	if !ok || got[0].CvdDelta == nil || *got[0].CvdDelta != delta || delta != 60 {
		t.Fatalf("verified sparse suffix inconsistent: %+v %g %v", got, delta, ok)
	}
}

func TestRecentBudgetPriorityIsBoundedAndPaysFullRequestWeight(t *testing.T) {
	now := time.Now()
	b := newWeightBudget(600, func() time.Time { return now }, nil)
	b.normalWaiters = 1
	for i := 0; i < 4; i++ {
		if ok, _ := b.reserveWithPriority(1, true); !ok {
			t.Fatal("recent verification blocked")
		}
	}
	if ok, _ := b.reserveWithPriority(1, true); ok {
		t.Fatal("priority starved waiting backfill")
	}
	if ok, _ := b.reserve(1); !ok {
		t.Fatal("normal backfill could not advance")
	}
	if ok, _ := b.reserveWithPriority(1, true); !ok {
		t.Fatal("normal progress did not release priority")
	}
	b.tokens = 100
	if ok, _ := b.reserve(103); !ok || b.tokens != -3 {
		t.Fatalf("large request undercharged: %v %g", ok, b.tokens)
	}
}

func TestVisibleCanBorrowBurstTokensInRealClock(t *testing.T) {
	now := time.Now()
	b := newWeightBudget(600, func() time.Time { return now }, nil)
	b.tokens = -10
	if ok, _ := b.reserveForConsumer(20, true, true); !ok {
		t.Fatal("visible request could not borrow burst headroom")
	}
	if ok, _ := b.reserveForConsumer(20, true, false); ok {
		t.Fatal("non-visible request borrowed burst headroom")
	}
}

func TestChartTailCapCovered5000Candles(t *testing.T) {
	s := newTestStore(t)
	now := time.Now().UnixMilli()
	width := int64(60000) // 1m
	count := 5000
	start := now - int64(count)*width
	rows := make([]Candle, count)
	for i := 0; i < count; i++ {
		open := start + int64(i)*width
		rows[i] = Candle{
			OpenMs:   open,
			CloseMs:  open + width - 1,
			Symbol:   "BTC",
			Interval: "1m",
			Open:     "100",
			High:     "105",
			Low:      "99",
			Close:    "101",
			Volume:   "10",
		}
	}
	inject(t, s, "BTC", "1m", rows)
	ser := s.getSeries("BTC", "1m")
	ser.mu.Lock()
	ser.coverageStartMs = rows[0].OpenMs
	ser.verifiedThroughMs = now
	ser.mu.Unlock()

	body := map[string]interface{}{
		"type": "candleSnapshot",
		"req": map[string]interface{}{
			"coin":      "BTC",
			"interval":  "1m",
			"startTime": start - width,
			"endTime":   now,
		},
	}
	req, _, ok := s.ChartTailRequest(body)
	if !ok || req == nil {
		t.Fatal("capCovered 5000-candle series was not accepted for suffix refresh")
	}
}

func TestServeChartInfoRequestExpandsToResidentCoverage(t *testing.T) {
	s := newTestStore(t)
	now := time.Now().UnixMilli()
	width := int64(4 * 3600 * 1000) // 4h
	count := 600 * 6                 // 3600 candles (600 days)
	coverageStart := now - int64(count)*width
	rows := make([]Candle, count)
	for i := 0; i < count; i++ {
		open := coverageStart + int64(i)*width
		rows[i] = Candle{
			OpenMs:   open,
			CloseMs:  open + width - 1,
			Symbol:   "BTC",
			Interval: "4h",
			Open:     "100",
			High:     "105",
			Low:      "99",
			Close:    "101",
			Volume:   "10",
		}
	}
	inject(t, s, "BTC", "4h", rows)
	ser := s.getSeries("BTC", "4h")
	ser.mu.Lock()
	ser.coverageStartMs = coverageStart
	ser.verifiedThroughMs = now
	ser.lookbackMs = int64(600 * 24 * 3600 * 1000)
	ser.mu.Unlock()

	reqStart := now - int64(190*24*3600*1000)
	body := map[string]interface{}{
		"type": "candleSnapshot",
		"req": map[string]interface{}{
			"coin":      "BTC",
			"interval":  "4h",
			"startTime": reqStart,
			"endTime":   now,
		},
	}
	data, _, ok := s.ServeChartInfoRequest(body)
	if !ok {
		t.Fatal("ServeChartInfoRequest returned false")
	}
	var out []Candle
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatal(err)
	}
	if len(out) != count {
		t.Fatalf("expected all %d resident candles, got %d", count, len(out))
	}
	if out[0].OpenMs != coverageStart {
		t.Fatalf("expected earliest open %d, got %d", coverageStart, out[0].OpenMs)
	}
}

func TestBudgetChargeFloorsTokensAtNegativeBurst(t *testing.T) {
	now := time.Now()
	b := newWeightBudget(600, func() time.Time { return now }, nil)
	b.charge(5000)
	if b.tokens < -b.burst {
		t.Fatalf("tokens fell below -burst: %g, want >= %g", b.tokens, -b.burst)
	}
	ok, wait := b.reserveForConsumer(20, true, true)
	if ok {
		t.Fatal("expected to wait for 20 weight")
	}
	if wait > 3*time.Second {
		t.Fatalf("visible wait under floored debt too long: %v, want <= 3s", wait)
	}
}


