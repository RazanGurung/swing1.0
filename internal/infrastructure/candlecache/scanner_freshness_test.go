package candlecache

import (
	"context"
	"encoding/json"
	"testing"
	"time"
)

func TestClosedReadDoesNotRequireFreshFormingVolume(t *testing.T) {
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { return nil, context.Canceled }, 4000)
	now := time.Now().UnixMilli()
	width := int64(time.Hour / time.Millisecond)
	boundary := now / width * width
	s.RegisterSeries("CLOSED", "1h", 100*dayMs)
	ser := s.getSeries("CLOSED", "1h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 101*dayMs
	ser.verifiedThroughMs = now - 20*60*1000
	ser.verifiedFromMs = boundary - width
	ser.feedUnavailable = true
	ser.degraded = true
	ser.candles = []Candle{{OpenMs: boundary - width, Interval: "1h", Open: "100", High: "101", Low: "99", Close: "100", Volume: "10"},
		{OpenMs: boundary, Interval: "1h", Open: "100", High: "101", Low: "99", Close: "100", Volume: "20"}}
	ser.mu.Unlock()
	payload, proof, ok := s.ServeClosedInfoRequest(snapshotBody("CLOSED", "1h", now-90*dayMs, now))
	if !ok || proof.VerifiedThroughMs != now-20*60*1000 {
		t.Fatal("closed history demanded live-tail freshness or invented verification")
	}
	var rows []Candle
	if err := json.Unmarshal(payload, &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 1 || rows[0].OpenMs != boundary-width {
		t.Fatalf("forming bucket leaked into closed-only read: %+v", rows)
	}
}

func TestScannerRESTFreshnessDoesNotDependOnCandleWidth(t *testing.T) {
	width := int64(4 * time.Hour / time.Millisecond)
	boundary := int64(1800000000000)
	for _, tc := range []struct {
		name          string
		verified, now int64
		want          bool
	}{
		{"recent", boundary + 1000, boundary + 2000, true},
		{"old partial", boundary + 1000, boundary + 180000, false},
		{"boundary requires finalization", boundary - 1000, boundary + 1000, false},
		{"missing proof", 0, boundary + 1000, false},
		{"future proof", boundary + 2000, boundary + 1000, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := restTailVerified(width, tc.verified, tc.now); got != tc.want {
				t.Fatalf("fresh=%v want %v", got, tc.want)
			}
		})
	}
}

func TestHydrationRepairsOldPartialDespiteLiveLookingTimestamp(t *testing.T) {
	fetched := make(chan struct{}, 1)
	s := New(func(ctx context.Context, coin, interval string, start, end int64) ([]Candle, error) {
		select {
		case fetched <- struct{}{}:
		default:
		}
		return nil, nil
	}, 4000)
	s.OnMarketWSReconnect()
	now := time.Now().UnixMilli()
	width := int64(4 * time.Hour / time.Millisecond)
	s.RegisterSeries("STALE", "4h", 600*dayMs)
	ser := s.getSeries("STALE", "4h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 601*dayMs
	ser.verifiedThroughMs = now - 16*60*1000
	ser.candles = []Candle{{OpenMs: now / width * width, CloseMs: now/width*width + width - 1, Open: "100", High: "101", Low: "99", Close: "100", Volume: "10", Interval: "4h", Symbol: "STALE"}}
	ser.mu.Unlock()
	if _, _, ok := s.HydrateVerifiedInfoRequest(snapshotBody("STALE", "4h", now-600*dayMs, now)); ok {
		t.Fatal("old partial served as verified")
	}
	select {
	case <-fetched:
	case <-time.After(2 * time.Second):
		t.Fatal("missing tail repair")
	}
}

func TestScannerClosedHistorySurvivesShedFeedPastLiveEstimateExpiry(t *testing.T) {
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { return nil, context.Canceled }, 4000)
	now := time.Now().UnixMilli()
	width := int64(4 * time.Hour / time.Millisecond)
	// Choose a proof after the current boundary, outside the live-tail policy.
	if now-now/width*width < 5*60*1000 {
		t.Skip("current bucket is too young for this case")
	}
	s.RegisterSeries("SHED", "4h", 600*dayMs)
	ser := s.getSeries("SHED", "4h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 601*dayMs
	ser.verifiedThroughMs = now - 4*60*1000
	ser.feedUnavailable = true
	ser.degraded = true
	ser.candles = []Candle{{OpenMs: now / width * width, CloseMs: now/width*width + width - 1, Open: "100", High: "101", Low: "99", Close: "100", Volume: "10", Interval: "4h", Symbol: "SHED"}}
	ser.mu.Unlock()
	body := snapshotBody("SHED", "4h", now-600*dayMs, now)
	if _, proof, ok := s.HydrateProvenanceInfoRequest(body); !ok || proof.VerifiedThroughMs != now-4*60*1000 {
		t.Fatal("verified history was withheld after the forming estimate expired")
	}
	if _, _, ok := s.ServeVerifiedInfoRequest(body); ok {
		t.Fatal("interactive live chart used an old tail from a shed feed")
	}
}

func TestDeepPassthroughCannotCreateFictitiousBudgetDebt(t *testing.T) {
	if weight := passthroughCandleWeight("1m", 1, 600*dayMs); weight != 103 {
		t.Fatalf("one capped upstream request charged %d, want 103", weight)
	}
	if weight := passthroughCandleWeight("4h", 1, 120*14400000+1); weight != 22 {
		t.Fatalf("short range charged %d, want 22", weight)
	}
	clock := time.Unix(0, 0)
	var slept time.Duration
	budget := newWeightBudget(800, func() time.Time { return clock }, func(d time.Duration) { clock = clock.Add(d); slept += d })
	budget.charge(passthroughCandleWeight("1m", 1, 600*dayMs))
	if err := budget.wait(context.Background(), 20); err != nil {
		t.Fatal(err)
	}
	if slept > time.Second {
		t.Fatalf("repair blocked behind phantom span debt for %v", slept)
	}
}

func TestCurrentBucketOnlyRESTCannotFinalizePreviousPartial(t *testing.T) {
	width := int64(4 * time.Hour / time.Millisecond)
	boundary := int64(1800000000000)
	if scannerHistoryVerified(width, boundary+1000, boundary+2000, boundary) {
		t.Fatal("current-bucket-only REST finalized the preceding partial")
	}
	if !scannerHistoryVerified(width, boundary+1000, boundary+2000, boundary-width) {
		t.Fatal("overlapping prior-bar range was rejected")
	}
}

func TestHydrationRenewsProofBeforeClosedHistoryExpires(t *testing.T) {
	fetched := make(chan struct{}, 1)
	s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) {
		select {
		case fetched <- struct{}{}:
		default:
		}
		return nil, context.Canceled
	}, 4000)
	now := time.Now().UnixMilli()
	width := int64(4 * time.Hour / time.Millisecond)
	if now-now/width*width < 15*60*1000 {
		t.Skip("bucket is too young for this case")
	}
	s.RegisterSeries("RENEW", "4h", 600*dayMs)
	ser := s.getSeries("RENEW", "4h")
	ser.mu.Lock()
	ser.coverageStartMs = now - 601*dayMs
	ser.verifiedThroughMs = now - 14*60*1000 - 1
	ser.verifiedFromMs = now - 3*width
	ser.candles = []Candle{{OpenMs: now / width * width, Interval: "4h", Open: "100", High: "101", Low: "99", Close: "100", Volume: "10"}}
	ser.mu.Unlock()
	if _, _, ok := s.HydrateProvenanceInfoRequest(snapshotBody("RENEW", "4h", now-600*dayMs, now)); ok {
		t.Fatal("near-expiry proof returned unchanged instead of scheduling renewal")
	}
	select {
	case <-fetched:
	case <-time.After(time.Second):
		t.Fatal("proof was not renewed before expiry")
	}
}
