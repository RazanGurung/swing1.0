package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/infrastructure/candlecache"
)

func TestChartRepairRetentionProofAndWireContract(t *testing.T) {
	oldStore, oldClient := runtime.candleStore, candleHTTPClient
	runtime.candleStore = nil
	t.Cleanup(func() { runtime.candleStore, candleHTTPClient = oldStore, oldClient })
	now := time.Now().UnixMilli()
	start := now - 10*24*60*60*1000
	first := now - 4999*60000
	rows := make([]candlecache.Candle, 5000)
	for i := range rows {
		rows[i] = candlecache.Candle{OpenMs: first + int64(i)*60000, Symbol: "BTC", Interval: "1m", Open: "100", High: "101", Low: "99", Close: "100", Volume: "1", Trades: 1}
	}
	payload, _ := json.Marshal(rows)
	candleHTTPClient = &http.Client{Transport: proxyResponseTransport(func(req *http.Request) (*http.Response, error) {
		var sent map[string]interface{}
		if err := json.NewDecoder(req.Body).Decode(&sent); err != nil {
			t.Fatal(err)
		}
		if _, exists := sent["repairFromTime"]; exists {
			t.Fatal("local repair policy leaked upstream")
		}
		return &http.Response{StatusCode: 200, Header: make(http.Header), Body: io.NopCloser(bytes.NewReader(payload))}, nil
	})}
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	body, _ := json.Marshal(map[string]interface{}{"coin": "BTC", "interval": "1m", "startTime": start, "endTime": now, "repairFromTime": start})
	w := httptest.NewRecorder()
	req := httptest.NewRequest("POST", "/api/chart-candles", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(w, req)
	if w.Code != 200 {
		t.Fatalf("status=%d body=%s", w.Code, w.Body.String())
	}
	var proof candlecache.CandleProvenance
	if err := json.Unmarshal([]byte(w.Header().Get("X-PEZ-Candle-Provenance")), &proof); err != nil {
		t.Fatal(err)
	}
	if proof.VerifiedFromMs != first || proof.TruncatedBeforeMs != first || proof.VerifiedThroughMs != now {
		t.Fatalf("cap response claimed unavailable history: %+v", proof)
	}
}

func TestChartRepairRejectsInvalidBoundary(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	for _, boundary := range []int64{-1, 99, 200, 201} {
		body, _ := json.Marshal(map[string]interface{}{"coin": "BTC", "interval": "1m", "startTime": 100, "endTime": 200, "repairFromTime": boundary})
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/api/chart-candles", bytes.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		router.ServeHTTP(w, req)
		if w.Code != 400 {
			t.Fatalf("boundary %d status=%d", boundary, w.Code)
		}
	}
}

func TestChartRepairStoreRequiresCoveringVerification(t *testing.T) {
	oldStore := runtime.candleStore
	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) { return nil, nil }, 4000)
	runtime.candleStore = store
	t.Cleanup(func() { runtime.candleStore = oldStore })
	store.OnMarketWSReconnect()
	store.RegisterSeries("BTC", "1m", 86400000)
	now := time.Now().UnixMilli()
	start := now - 600000
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "BTC", "interval": "1m", "startTime": start, "endTime": now - 1000}}
	store.MergePassthroughCandles(body, []candlecache.Candle{{OpenMs: now - 60000, Symbol: "BTC", Interval: "1m", Open: "100", High: "101", Low: "99", Close: "100", Volume: "1", Trades: 1}})
	body["req"].(map[string]interface{})["endTime"] = now
	if _, _, ok := serveStoredChartCandles(body); !ok {
		t.Fatal("resident preview should still paint")
	}
	body["repairFromTime"] = start
	if _, _, ok := serveStoredChartCandles(body); ok {
		t.Fatal("old proof certified a new recovery target")
	}
	store.MergePassthroughCandles(body, []candlecache.Candle{{OpenMs: now - 60000, Symbol: "BTC", Interval: "1m", Open: "100", High: "101", Low: "99", Close: "100", Volume: "1", Trades: 1}})
	if _, _, ok := serveStoredChartCandles(body); !ok {
		t.Fatal("covering verification should complete recovery")
	}
}
