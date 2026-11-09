package candlecache

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
	"time"

	"hyperliquid-go/internal/infrastructure/hlratelimit"
	"hyperliquid-go/internal/infrastructure/infogovernor"
)

func TestHTTPPlanReturnsTheActualDispatchBoundary(t *testing.T) {
	for _, live := range []bool{false, true} {
		t.Run(map[bool]string{false: "fixed history", true: "live repair"}[live], func(t *testing.T) {
			var wire, admitted int64
			transport := hlratelimit.WrapTransport(delayAuditTransport(func(r *http.Request) (*http.Response, error) {
				var body struct {
					Req struct {
						End int64 `json:"endTime"`
					} `json:"req"`
				}
				if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
					t.Error(err)
				}
				wire = body.Req.End
				return delayAuditResponse(200), nil
			}))
			client := &http.Client{Transport: delayAuditTransport(func(r *http.Request) (*http.Response, error) {
				// Delay after construction but before the weighted dispatch callback.
				time.Sleep(30 * time.Millisecond)
				admitted = time.Now().UnixMilli()
				return transport.RoundTrip(r)
			})}
			target := time.Now().UnixMilli() - 1000
			plan := FetchPlan{Coin: "BTC", Interval: "5m", FromMs: target - 300000, ThroughMs: target, Live: live, LimitMs: target + 300000, Lane: infogovernor.Enrichment}
			result, err := NewHTTPFetcher(client, "https://api.hyperliquid.xyz", nil)(context.Background(), plan)
			if err != nil {
				t.Fatal(err)
			}
			if result.ThroughMs != wire {
				t.Fatalf("proof %d differs from wire %d", result.ThroughMs, wire)
			}
			if live && wire < admitted {
				t.Fatalf("live target %d predates dispatch admission %d", wire, admitted)
			}
			if !live && wire != target {
				t.Fatalf("historical boundary moved: %d != %d", wire, target)
			}
		})
	}
}

func TestHTTPAttemptDoesNotRetryInsideDispatchOwnership(t *testing.T) {
	attempts := 0
	client := &http.Client{Transport: delayAuditTransport(func(*http.Request) (*http.Response, error) { attempts++; return delayAuditResponse(503), nil })}
	_, err := NewHTTPFetcher(client, "https://attempt.invalid", nil)(context.Background(), FetchPlan{Coin: "BTC", Interval: "5m", FromMs: 1, ThroughMs: 300000, Lane: infogovernor.Background})
	if err == nil || attempts != 1 {
		t.Fatalf("attempts=%d error=%v", attempts, err)
	}
}

func TestTailPlannerCoversUncertainSeamsAndClampsToResidentDepth(t *testing.T) {
	width := int64(60000)
	now := int64(10000000)
	for _, tc := range []struct {
		name        string
		state       tailState
		lower, want int64
	}{
		{"overlap previous bucket", tailState{width, 1, now, now / width * width, 0}, 0, now/width*width - width},
		{"unresolved earlier seam", tailState{width, 1, now, now / width * width, 1000000}, 0, 1000000},
		{"sparse closed market", tailState{width, 1, now, 2000000, 0}, 0, 2000000 - width},
		{"resident lower bound", tailState{width, 3000000, now, 2000000, 1000000}, 0, 3000000},
		{"requested lower bound", tailState{width, 1, now, 2000000, 1000000}, 4000000, 4000000},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := tailStart(tc.state, now, tc.lower); got != tc.want {
				t.Fatalf("got %d want %d", got, tc.want)
			}
		})
	}
}
