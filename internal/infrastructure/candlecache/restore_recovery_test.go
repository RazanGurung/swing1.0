package candlecache

import (
	"context"
	"hyperliquid-go/internal/infrastructure/infogovernor"
	"testing"
	"time"

	"hyperliquid-go/internal/chartrequirements"
)

func TestRestoredHistoryWarmVerifiesSuffixWithoutRepeatingRetention(t *testing.T) {
	now := time.Now().UnixMilli()
	width := intervalMs("4h")
	bucket := now / width * width
	lookback := int64(600) * dayMs
	for _, tc := range []struct {
		name                               string
		coverage, verified, gap, wantStart int64
	}{
		{"expired proof", now - 601*dayMs, now - 20*60*1000, 0, min(now-20*60*1000-width, bucket-width)},
		{"older gap", now - 601*dayMs, now - 20*60*1000, bucket - 3*width, bucket - 3*width},
		{"missing history", now - dayMs, now - 20*60*1000, 0, now - lookback},
		{"unknown verification", now - 601*dayMs, 0, 0, now - lookback},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var firstStart int64
			s := New(func(ctx context.Context, coin, interval string, start, end int64) ([]Candle, error) {
				if firstStart == 0 {
					firstStart = start
				}
				return []Candle{{OpenMs: bucket, Symbol: coin, Interval: interval, Open: "100", High: "100", Low: "100", Close: "100", Volume: "1", Trades: 1}}, nil
			}, 1_000_000)
			s.OnMarketWSReconnect()
			s.RegisterSeries("RESTORED", "4h", lookback)
			ser := s.getSeries("RESTORED", "4h")
			ser.mu.Lock()
			ser.coverageStartMs, ser.verifiedThroughMs = tc.coverage, tc.verified
			ser.verifiedFromMs = bucket - 2*width
			ser.unverifiedGapFromMs, ser.degraded = tc.gap, true
			ser.candles = []Candle{{OpenMs: now - 500*dayMs, Open: "90", High: "90", Low: "90", Close: "90"}, {OpenMs: bucket, Open: "99", High: "99", Low: "99", Close: "99"}}
			ser.mu.Unlock()
			if err := s.preloadSeriesDepth(context.Background(), "RESTORED", "4h", lookback); err != nil {
				t.Fatal(err)
			}
			if firstStart < tc.wantStart || firstStart > tc.wantStart+5000 {
				t.Fatalf("fetch started at %d, want %d (within clock tolerance)", firstStart, tc.wantStart)
			}
			ser.mu.RLock()
			defer ser.mu.RUnlock()
			if ser.degraded || ser.unverifiedGapFromMs != 0 || ser.verifiedThroughMs < now || len(ser.candles) != 2 {
				t.Fatalf("tail repair lost history or failed verification: degraded=%v gap=%d verified=%d rows=%d", ser.degraded, ser.unverifiedGapFromMs, ser.verifiedThroughMs, len(ser.candles))
			}
			if tc.coverage <= now-lookback && ser.coverageStartMs != tc.coverage {
				t.Fatal("suffix verification rewrote existing coverage")
			}
		})
	}
}

func TestReadinessDoesNotQueueExpiredUniverseTailsButHydrateRepairsOnDemand(t *testing.T) {
	fetched := make(chan string, 4)
	s := New(func(ctx context.Context, coin, interval string, start, end int64) ([]Candle, error) {
		fetched <- interval
		return nil, nil
	}, 800)
	s.OnMarketWSReconnect()
	s.PrepareChartRequirements("RESTORED", chartrequirements.DefaultTimeframe)
	now := time.Now().UnixMilli()
	for _, req := range chartrequirements.SeriesForChart(chartrequirements.DefaultTimeframe) {
		ser := s.getSeries("RESTORED", req.Interval)
		ser.mu.Lock()
		ser.coverageStartMs = now - req.LookbackMs - dayMs
		ser.verifiedThroughMs = now - dayMs
		ser.degraded = true
		ser.candles = []Candle{{OpenMs: now - 2*ser.intervalMs, Interval: req.Interval, Open: "1", High: "1", Low: "1", Close: "1", Volume: "1"}}
		ser.mu.Unlock()
	}
	if err := s.EnsureChartReady(context.Background(), "RESTORED", chartrequirements.DefaultTimeframe); err != nil {
		t.Fatal(err)
	}
	select {
	case interval := <-fetched:
		t.Fatalf("readiness queued speculative tail: %s", interval)
	case <-time.After(25 * time.Millisecond):
	}
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "RESTORED", "interval": chartrequirements.DefaultTimeframe, "startTime": now - dayMs, "endTime": now}}
	if _, _, ok := s.HydrateProvenanceInfoRequest(body); ok {
		t.Fatal("expired proof served as verified")
	}
	select {
	case interval := <-fetched:
		if interval != chartrequirements.DefaultTimeframe {
			t.Fatalf("requested repair fetched %s", interval)
		}
	case <-time.After(time.Second):
		t.Fatal("requested tail did not repair")
	}
	deadline := time.Now().Add(time.Second)
	for {
		if _, proof, ok := s.HydrateProvenanceInfoRequest(body); ok && proof.VerifiedThroughMs >= now {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("requested repair did not produce valid proof")
		}
		time.Sleep(time.Millisecond)
	}
}

func TestBroadShortWarmLeavesPriorityLaneForScannerVerification(t *testing.T) {
	fetched := make(chan string, 2)
	s := New(func(ctx context.Context, coin, interval string, start, end int64) ([]Candle, error) {
		fetched <- coin
		return nil, nil
	}, 800)
	s.RegisterSeries("WARM", "4h", 8*60*60*1000)
	s.budget.admission <- struct{}{} // A retention fetch already owns this lane.
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	warmDone := make(chan error, 1)
	go func() { warmDone <- s.preloadSeriesDepth(ctx, "WARM", "4h", 8*60*60*1000) }()
	deadline := time.Now().Add(time.Second)
	for {
		s.budget.mu.Lock()
		queued := s.budget.normalWaiters > 0
		s.budget.mu.Unlock()
		if queued {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("broad warm entered verification lane")
		}
		time.Sleep(time.Millisecond)
	}
	now := time.Now().UnixMilli()
	repairCtx := infogovernor.WithLane(ctx, infogovernor.Enrichment)
	if _, err := s.fetchChunked(repairCtx, "SCANNER", "4h", now-8*60*60*1000, now); err != nil {
		t.Fatal(err)
	}
	if coin := <-fetched; coin != "SCANNER" {
		t.Fatalf("background warm preceded scanner: %s", coin)
	}
	cancel()
	if err := <-warmDone; err != context.Canceled {
		t.Fatalf("warm cancellation: %v", err)
	}
	<-s.budget.admission
}

func TestCachedScannerProofRenewsWhileDeeperRetentionWarmIsQueued(t *testing.T) {
	fetched := make(chan string, 4)
	s := New(func(ctx context.Context, coin, interval string, start, end int64) ([]Candle, error) {
		fetched <- coin
		return nil, nil
	}, 800)
	s.OnMarketWSReconnect()
	s.RegisterSeries("DEPTH", "4h", 700*dayMs)
	now := time.Now().UnixMilli()
	ser := s.getSeries("DEPTH", "4h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 601*dayMs
	ser.verifiedThroughMs = now - dayMs
	ser.degraded = true
	ser.candles = []Candle{{OpenMs: now - 2*ser.intervalMs, Interval: "4h", Open: "1", High: "1", Low: "1", Close: "1", Volume: "1"}}
	ser.mu.Unlock()
	s.budget.admission <- struct{}{}
	ctx, cancel := context.WithCancel(context.Background())
	s.lifecycleCtx = ctx
	defer cancel()
	done := make(chan struct{})
	go func() { s.WarmOnDemand("DEPTH", "4h"); close(done) }()
	deadline := time.Now().Add(time.Second)
	for {
		s.budget.mu.Lock()
		queued := s.budget.normalWaiters > 0
		s.budget.mu.Unlock()
		if queued {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("retention warm did not queue")
		}
		time.Sleep(time.Millisecond)
	}
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "DEPTH", "interval": "4h", "startTime": now - 600*dayMs, "endTime": now}}
	deadline = time.Now().Add(time.Second)
	for {
		if _, proof, ok := s.HydrateProvenanceInfoRequest(body); ok && proof.VerifiedThroughMs >= now {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("covered scanner proof blocked behind retention warm")
		}
		time.Sleep(time.Millisecond)
	}
	if len(fetched) != 1 {
		t.Fatalf("verification was not coalesced: %d fetches", len(fetched))
	}
	select {
	case <-done:
		t.Fatal("retention warm unexpectedly left its occupied lane")
	default:
	}
	cancel()
	<-done
	<-s.budget.admission
}
