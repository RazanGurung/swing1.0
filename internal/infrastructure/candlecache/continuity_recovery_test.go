package candlecache

import (
	"context"
	"hyperliquid-go/internal/infrastructure/infogovernor"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"hyperliquid-go/internal/chartrequirements"
)

func TestLimitedSuffixCannotVerifySkippedResidentTail(t *testing.T) {
	for _, empty := range []bool{false, true} {
		name := "traded suffix"
		if empty {
			name = "verified empty suffix"
		}
		t.Run(name, func(t *testing.T) {
			s := New(nil, 1_000_000)
			s.OnMarketWSReconnect()
			s.RegisterSeries("BTC", "15m", 60*dayMs)
			ser := s.getSeries("BTC", "15m")
			now := time.Now().UnixMilli()
			width := intervalMs("15m")
			oldOpen := now/width*width - 20*width
			old := Candle{OpenMs: oldOpen, Symbol: "BTC", Interval: "15m", Open: "81181", High: "81214", Low: "81056", Close: "81100", Volume: "217.36629", Trades: 2478}
			ser.candles = []Candle{old}
			ser.coverageStartMs = now - 61*dayMs
			ser.verifiedThroughMs = oldOpen + 4*60*1000
			ser.verifiedFromMs = ser.coverageStartMs
			ser.degraded = true
			var suffix []Candle
			if !empty {
				suffix = []Candle{{OpenMs: now / width * width, Symbol: "BTC", Interval: "15m", Open: "1", High: "1", Low: "1", Close: "1", Volume: "1", Trades: 1}}
			}
			s.applyFetchedRange(ser, suffix, oldOpen+2*width, now, 0)
			if ser.unverifiedGapFromMs != oldOpen {
				t.Fatalf("skipped unfinished bucket must remain unverified: gap=%d, want %d", ser.unverifiedGapFromMs, oldOpen)
			}
			if _, _, ok := s.ServeChartInfoRequest(snapshotBody("BTC", "15m", oldOpen, now)); ok {
				t.Fatal("limited suffix served incomplete older history as verified")
			}
			// A covering repair must finalize the old bucket and restore the traded hole.
			old.Low, old.Close, old.Volume, old.Trades = "80922", "80924", "405.00897", 4021
			missing := Candle{OpenMs: oldOpen + width, Symbol: "BTC", Interval: "15m", Open: "80924", High: "80984", Low: "80680", Close: "80781", Volume: "782.31339", Trades: 5255}
			s.applyFetchedRange(ser, []Candle{old, missing}, oldOpen, now, ser.gapGen)
			payload, proof, ok := s.ServeChartInfoRequest(snapshotBody("BTC", "15m", oldOpen, now))
			if !ok || proof.GapFromMs != 0 {
				t.Fatal("covering repair did not restore serving")
			}
			rows := servedCandles(t, payload)
			if len(rows) < 2 || rows[0].Close != "80924" || rows[1].OpenMs != missing.OpenMs {
				t.Fatalf("covering repair failed to correct canonical history: %+v", rows)
			}
		})
	}
}

func TestRecentRepairPassesQueuedBackgroundHTTP(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	started := make(chan string, 32)
	permit := make(chan struct{})
	s := New(func(ctx context.Context, coin, interval string, from, through int64) ([]Candle, error) {
		started <- coin
		select {
		case <-permit:
			return nil, nil
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}, 1_000_000)
	var wg sync.WaitGroup
	defer func() { cancel(); wg.Wait() }()
	now := time.Now().UnixMilli()
	launch := func(coin string, priority bool) {
		wg.Add(1)
		go func() {
			defer wg.Done()
			lane := infogovernor.Background
			if priority {
				lane = infogovernor.Enrichment
			}
			requestCtx := infogovernor.WithLane(ctx, lane)
			_, _ = s.fetchChunked(requestCtx, coin, "5m", now-300000, now)
		}()
	}
	launch("HOLD", false)
	if coin := <-started; coin != "HOLD" {
		t.Fatal(coin)
	}
	for i := 0; i < 16; i++ {
		launch("BACKGROUND", false)
	}
	// Let the backlog reach the occupied HTTP lane before requesting repair.
	time.Sleep(30 * time.Millisecond)
	launch("REPAIR", true)
	deadline := time.Now().Add(time.Second)
	for {
		s.budget.mu.Lock()
		reserved := s.budget.priorityRuns > 0
		s.budget.mu.Unlock()
		if reserved {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("recent repair did not reach HTTP admission")
		}
		time.Sleep(time.Millisecond)
	}
	for i := 0; i < 3; i++ {
		permit <- struct{}{}
		select {
		case coin := <-started:
			if coin == "REPAIR" {
				return
			}
		case <-time.After(time.Second):
			t.Fatal("queued HTTP work did not advance")
		}
	}
	t.Fatal("recent repair remained behind the background HTTP backlog")
}

func TestVisibleReadRepairsCvdGapOutsideBackgroundAdmission(t *testing.T) {
	now := time.Now().UnixMilli()
	width := intervalMs("4h")
	base := now/width*width - width
	var calls atomic.Int32
	s := New(func(ctx context.Context, coin, interval string, from, through int64) ([]Candle, error) {
		calls.Add(1)
		rows := make([]Candle, 48)
		for i := range rows {
			rows[i] = Candle{OpenMs: base + int64(i)*300000, Symbol: coin, Interval: interval, Open: "1", High: "2", Low: "1", Close: "2", Volume: "1", Trades: 1}
		}
		return rows, nil
	}, 1_000_000)
	s.OnMarketWSReconnect()
	s.PrepareChartRequirements("xyz:SILVER", "4h")
	display := s.getSeries("xyz:SILVER", "4h")
	display.candles = []Candle{{OpenMs: base, Symbol: "xyz:SILVER", Interval: "4h", Open: "1", High: "2", Low: "1", Close: "2", Volume: "48", Trades: 48}}
	display.coverageStartMs, display.verifiedThroughMs = now-601*dayMs, now
	recent := s.getSeries("xyz:SILVER", "5m")
	recent.candles = []Candle{{OpenMs: base, Symbol: "xyz:SILVER", Interval: "5m", Open: "1", High: "2", Low: "1", Close: "2", Volume: "1", Trades: 1}}
	recent.coverageStartMs, recent.verifiedThroughMs = now-21*dayMs, base+300000
	recent.unverifiedGapFromMs = base
	// A normal warm is queued. The visible chart's targeted source repair must pass it.
	s.budget.admission <- struct{}{}
	ctx, cancel := context.WithCancel(context.Background())
	s.lifecycleCtx = ctx
	defer func() { cancel(); <-s.budget.admission }()
	body := snapshotBody("xyz:SILVER", "4h", base, now)
	deadline := time.Now().Add(time.Second)
	for {
		payload, _, ok := s.ServeChartInfoRequest(body)
		if ok {
			rows := servedCandles(t, payload)
			if len(rows) == 1 && rows[0].CvdDelta != nil && *rows[0].CvdDelta == 48 {
				if calls.Load() > 1 {
					t.Fatal("repeated visible reads duplicated source repairs")
				}
				return
			}
		}
		if time.Now().After(deadline) {
			t.Fatal("visible chart remained on fallback CVD behind background admission")
		}
		time.Sleep(5 * time.Millisecond)
	}
}

func TestBackfillQueueCoalescesRepeatedTicks(t *testing.T) {
	base := time.Now().Add(-time.Hour).UnixMilli()
	s := newWarmStore(t, base, 3)
	ser := s.getSeries("BTC", "8h")
	s.ApplyWSCandle(wsCandleMsg(mkCandle(base+6*h8, 1)))
	for i := 0; i < 3; i++ {
		ser.mu.Lock()
		ser.lastBackfillAt = time.Now().Add(-2 * backfillCooldown)
		ser.mu.Unlock()
		s.ApplyWSCandle(wsCandleMsg(mkCandle(base+6*h8, int64(2+i))))
	}
	if queued := len(s.backfillCh); queued != 1 {
		t.Fatalf("same unresolved gap queued %d backfills, want one", queued)
	}
}

func TestOverlappingSparseVerificationDoesNotCreateGap(t *testing.T) {
	s := New(nil, 800)
	s.OnMarketWSReconnect()
	s.RegisterSeries("xyz:SILVER", "15m", 60*dayMs)
	ser := s.getSeries("xyz:SILVER", "15m")
	now := time.Now().UnixMilli()
	ser.candles = []Candle{{OpenMs: now - 3*dayMs, Symbol: "xyz:SILVER", Interval: "15m", Open: "1", High: "1", Low: "1", Close: "1", Volume: "1"}}
	ser.coverageStartMs = now - 61*dayMs
	ser.verifiedThroughMs = now - 60000
	ser.feedUnavailable = true
	// A closed market has no recent rows, but the overlap proves the empty seam.
	s.applyFetchedRange(ser, nil, now-120000, now, 0)
	if ser.unverifiedGapFromMs != 0 || ser.verifiedThroughMs < now || !ser.feedUnavailable {
		t.Fatal("overlapping empty verification lost sparse history or invented a feed")
	}
}

func TestCanceledBackgroundHTTPAdmissionRefundsOnce(t *testing.T) {
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		t.Error("canceled queued read reached upstream")
		return nil, nil
	}, 800)
	now := time.Now()
	s.budget.now = func() time.Time { return now }
	initial := s.budget.tokens
	s.fetchSem <- struct{}{}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		_, err := s.fetchChunked(ctx, "BTC", "5m", now.UnixMilli()-3600000, now.UnixMilli())
		done <- err
	}()
	deadline := time.Now().Add(time.Second)
	for {
		s.budget.mu.Lock()
		reserved := s.budget.tokens < initial
		s.budget.mu.Unlock()
		if reserved {
			break
		}
		if time.Now().After(deadline) {
			cancel()
			t.Fatal("request never reserved its budget")
		}
		time.Sleep(time.Millisecond)
	}
	cancel()
	if err := <-done; err != context.Canceled {
		t.Fatal(err)
	}
	<-s.fetchSem
	if s.budget.tokens != initial || len(s.budget.admission) != 0 || s.budget.normalWaiters != 0 {
		t.Fatalf("cancellation leaked admission or mis-refunded tokens: %g, want %g", s.budget.tokens, initial)
	}
}

func TestBackfillSkipsEntryRepairedWhileQueued(t *testing.T) {
	var calls atomic.Int32
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		calls.Add(1)
		return nil, nil
	}, 800)
	s.RegisterSeries("BTC", "8h", 60*dayMs)
	now := time.Now().UnixMilli()
	ser := s.getSeries("BTC", "8h")
	ser.verifiedFromMs, ser.verifiedThroughMs = now-dayMs, now
	ser.backfillPending.Store(true)
	s.processBackfill(context.Background(), backfillReq{coin: "BTC", interval: "8h", fromMs: now - 3600000})
	if calls.Load() != 0 || ser.backfillPending.Load() {
		t.Fatal("already-repaired queued entry spent upstream weight or retained its queue flag")
	}
}

func TestBackgroundSourceWarmDoesNotRenewHealthyShedFeed(t *testing.T) {
	var calls atomic.Int32
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		calls.Add(1)
		return nil, nil
	}, 800)
	s.RegisterSeries("HYPE", "5m", 20*dayMs)
	ser := s.getSeries("HYPE", "5m")
	now := time.Now().UnixMilli()
	ser.coverageStartMs, ser.verifiedThroughMs = now-21*dayMs, now-3600000
	ser.feedUnavailable = true
	ser.candles = []Candle{{OpenMs: now / 300000 * 300000}}
	s.warmCvdSource("HYPE", chartrequirements.SeriesRequirement{Interval: "5m", LookbackMs: 20 * dayMs}, false)
	if calls.Load() != 0 {
		t.Fatal("broad source warming renewed a healthy shed feed instead of leaving verification budget to consumers")
	}
}
