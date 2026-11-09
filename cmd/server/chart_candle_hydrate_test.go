package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strconv"
	"testing"
	"time"

	"hyperliquid-go/internal/infrastructure/candlecache"

	"github.com/gin-gonic/gin"
)

func TestChartCandleHydrateIsNoOpWhenStoreDisabled(t *testing.T) {
	gin.SetMode(gin.TestMode)
	previousStore := runtime.candleStore
	runtime.candleStore = nil
	t.Cleanup(func() { runtime.candleStore = previousStore })

	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	now := time.Now().UnixMilli()
	body, _ := json.Marshal(map[string]interface{}{
		"coin": "BTC", "interval": "4h", "startTime": now - 600*24*60*60*1000,
		"endTime": now, "urgency": "hydrate",
	})
	req := httptest.NewRequest(http.MethodPost, "/api/chart-candles", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)

	if w.Code != http.StatusNoContent {
		t.Fatalf("status = %d, want 204; body=%s", w.Code, w.Body.String())
	}
}

func TestChartCandleHydrateReturnsPendingForColdStore(t *testing.T) {
	gin.SetMode(gin.TestMode)
	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) {
		return nil, nil
	}, 4000)
	store.OnMarketWSReconnect()
	previousStore := runtime.candleStore
	runtime.candleStore = store
	t.Cleanup(func() { runtime.candleStore = previousStore })

	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	now := time.Now().UnixMilli()
	body, _ := json.Marshal(map[string]interface{}{
		"coin": "BTC", "interval": "4h", "startTime": now - 600*24*60*60*1000,
		"endTime": now, "urgency": "hydrate",
	})
	req := httptest.NewRequest(http.MethodPost, "/api/chart-candles", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)

	if w.Code != http.StatusAccepted {
		t.Fatalf("status = %d, want 202; body=%s", w.Code, w.Body.String())
	}
	if got := w.Header().Get("Retry-After"); got != "1" {
		t.Fatalf("Retry-After = %q, want 1", got)
	}
}

func testChartCandleProof(t *testing.T, urgency string) {
	gin.SetMode(gin.TestMode)
	now := time.Now().UnixMilli()
	start := now - 24*60*60*1000
	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) {
		return nil, nil
	}, 4000)
	store.OnMarketWSReconnect()
	store.RegisterSeries("BTC", "4h", 600*24*60*60*1000)
	candles := []candlecache.Candle{{
		OpenMs: now - 4*60*60*1000, CloseMs: now - 1, Symbol: "BTC", Interval: "4h",
		Open: "100", Close: "101", High: "102", Low: "99", Volume: "10", Trades: 2,
	}}
	payload, _ := json.Marshal(candles)
	store.MergePassthrough(map[string]interface{}{
		"type": "candleSnapshot",
		"req": map[string]interface{}{
			"coin": "BTC", "interval": "4h", "startTime": start, "endTime": now,
		},
	}, payload)
	previousStore := runtime.candleStore
	runtime.candleStore = store
	t.Cleanup(func() { runtime.candleStore = previousStore })

	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	body, _ := json.Marshal(map[string]interface{}{
		"coin": "BTC", "interval": "4h", "startTime": start,
		"endTime": now, "urgency": urgency,
	})
	req := httptest.NewRequest(http.MethodPost, "/api/chart-candles", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200; body=%s", w.Code, w.Body.String())
	}
	if got := w.Header().Get("X-PEZ-Candle-Verified-Through"); got != strconv.FormatInt(now, 10) {
		t.Fatalf("verification header=%q want %d", got, now)
	}
	var proof candlecache.CandleProvenance
	if err := json.Unmarshal([]byte(w.Header().Get("X-PEZ-Candle-Provenance")), &proof); err != nil {
		t.Fatal(err)
	}
	if proof.VerifiedFromMs != start || proof.VerifiedThroughMs != now || proof.FetchedAtMs <= 0 || proof.Revision == 0 {
		t.Fatalf("missing or inconsistent proof: %+v", proof)
	}
	if w.Header().Get("X-PEZ-Candle-Max-Age") != "900000" || w.Header().Get("X-PEZ-Candle-Live-Max-Age") != "120000" {
		t.Fatal("missing policy")
	}
	if got := w.Header().Get("X-PEZ-Candle-Store"); got != "1" {
		t.Fatalf("X-PEZ-Candle-Store = %q, want 1", got)
	}
}

func TestChartCandleHydrateRejectsInvalidRange(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	body := []byte(`{"coin":"BTC","interval":"4h","startTime":20,"endTime":10,"urgency":"hydrate"}`)
	req := httptest.NewRequest(http.MethodPost, "/api/chart-candles", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want 400", w.Code)
	}
}

func TestChartCandleHydrateServesSafeStoreHit(t *testing.T) { testChartCandleProof(t, "hydrate") }
func TestChartCandleVisibleServesVerification(t *testing.T) { testChartCandleProof(t, "visible") }

func TestPassthroughCandleProofWithoutStore(t *testing.T) {
	previous := runtime.candleStore
	runtime.candleStore = nil
	t.Cleanup(func() { runtime.candleStore = previous })
	now := time.Now().UnixMilli()
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`[{"t":1,"T":2,"o":"100","h":"101","l":"99","c":"100","v":"1"}]`))
	}))
	defer upstream.Close()
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "BTC", "interval": "4h", "startTime": now - 86400000, "endTime": now}}
	var proof candlecache.CandleProvenance
	payload, cached, canceled, _, _, err := passthroughCandleSnapshot(context.Background(), upstream.URL, chartPrefetchSem, body, &proof)
	if err != nil || cached || canceled || len(payload) == 0 {
		t.Fatalf("passthrough: %v", err)
	}
	if proof.VerifiedThroughMs != now || proof.VerifiedFromMs != now-86400000 || proof.FetchedAtMs < now {
		t.Fatalf("proof: %+v", proof)
	}
}
