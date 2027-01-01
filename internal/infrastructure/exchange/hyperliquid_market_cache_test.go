package exchange

import (
	"context"
	"hyperliquid-go/internal/domain/models"
	"io"
	"math"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestGetMidPriceUsesStreamCacheForStandardAndBuilderMarkets(t *testing.T) {
	h := NewHyperliquidAdapter()
	h.PrimeMids(map[string]float64{
		"BTC":      62500.5,
		"xyz:GOLD": 4050.25,
	})

	// A cancelled context proves both values return before any REST fallback.
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	for coin, want := range map[string]float64{"BTC": 62500.5, "xyz:GOLD": 4050.25} {
		got, err := h.getMidPrice(ctx, coin, false)
		if err != nil || got != want {
			t.Fatalf("getMidPrice(%q)=(%v,%v), want (%v,nil)", coin, got, err, want)
		}
	}
}

func TestGetHip3PriceRestFallbackMergesPrimedMids(t *testing.T) {
	h := NewHyperliquidAdapter()
	h.PrimeMids(map[string]float64{
		"BTC":      62500.5,
		"xyz:GOLD": 4050.25,
	})
	h.httpClient = &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		body := `[{"universe":[{"name":"xyz:GOLD","szDecimals":4}]},[{"markPx":"4060.5"}]]`
		return &http.Response{
			StatusCode: http.StatusOK,
			Body:       io.NopCloser(strings.NewReader(body)),
			Header:     make(http.Header),
		}, nil
	})}
	// Expire the stream TTL so the xyz REST fallback runs.
	h.hip3MidsMu.Lock()
	h.hip3MidsCache.time = h.hip3MidsCache.time.Add(-hip3MidsCacheTTL - 1)
	h.hip3MidsMu.Unlock()

	got, err := h.getHip3Price(context.Background(), mainnetAPIURL, "xyz:GOLD")
	if err != nil || got != 4060.5 {
		t.Fatalf("getHip3Price xyz:GOLD=(%v,%v), want (4060.5,nil)", got, err)
	}
	if mid, ok := h.cachedHip3Mid("BTC"); !ok || mid != 62500.5 {
		t.Fatalf("REST xyz fallback wiped primed BTC mid: ok=%t mid=%v", ok, mid)
	}
}

func TestEdgeAuditMidsDoNotRenewOtherCoinsOrCrossVenues(t *testing.T) {
	h := NewHyperliquidAdapter()
	h.PrimeMids(map[string]float64{"BTC": 60000, "xyz:GOLD": 4000})
	h.hip3MidsCache.times["BTC"] = time.Now().Add(-6 * time.Second)
	h.PrimeMids(map[string]float64{"xyz:GOLD": 4001, "BAD": math.Inf(1)})
	for _, coin := range []string{"BTC", "GOLD", "xyz:BTC", "BAD"} {
		if mid, ok := h.cachedHip3Mid(coin); ok {
			t.Fatalf("unsafe cached %s=%v", coin, mid)
		}
	}
}

func TestEdgeAuditMidsIsolateTestnet(t *testing.T) {
	h := NewHyperliquidAdapter()
	h.PrimeMids(map[string]float64{"BTC": 60000, "xyz:GOLD": 4000})
	h.httpClient = &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		if req.URL.Host != "api.hyperliquid-testnet.xyz" {
			t.Fatalf("wrong network %s", req.URL)
		}
		raw := `{"BTC":"100"}`
		body, _ := io.ReadAll(req.Body)
		if strings.Contains(string(body), "metaAndAssetCtxs") {
			raw = `[{"universe":[{"name":"xyz:GOLD"}]},[{"markPx":"200"}]]`
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(raw)), Header: make(http.Header)}, nil
	})}
	for coin, want := range map[string]float64{"BTC": 100, "xyz:GOLD": 200} {
		got, err := h.GetMidPrice(context.Background(), coin, true)
		if err != nil || got != want {
			t.Fatalf("testnet %s=%v,%v want %v", coin, got, err, want)
		}
	}
	if mid, _ := h.cachedHip3Mid("xyz:GOLD"); mid != 4000 {
		t.Fatalf("testnet poisoned mainnet: %v", mid)
	}
}

func TestEdgeAuditMixedMarketLaddersValidateEachCoin(t *testing.T) {
	h := NewHyperliquidAdapter()
	h.PrimeMids(map[string]float64{"xyz:GOLD": 4000, "xyz:TSLA": 300})
	reqs := []models.OrderRequest{{Coin: "xyz:GOLD"}, {Coin: "xyz:TSLA"}}
	if err := h.validateHip3ExecutionInputs(context.Background(), reqs, []float64{4000, 300}, []float64{1, 1}, false); err != nil {
		t.Fatal(err)
	}
	if err := h.validateHip3ExecutionInputs(context.Background(), reqs, []float64{4000, 10000}, []float64{1, 1}, false); err == nil {
		t.Fatal("second market stale ladder allowed")
	}
}
