package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/infrastructure/candlecache"
)

func TestCVDScanHandlerReturnsCompactBackendReadings(t *testing.T) {
	if cvdLookbackDays != 90 {
		t.Fatalf("cvdLookbackDays = %v, want 90", cvdLookbackDays)
	}
	previousStore := runtime.candleStore
	t.Cleanup(func() { runtime.candleStore = previousStore })

	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) {
		return nil, context.Canceled
	}, 400)
	store.OnMarketWSReconnect()
	runtime.candleStore = store
	now := time.Now().Truncate(time.Hour)
	historyDays := int(cvdLookbackDays) + 2
	start := now.Add(-time.Duration(historyDays) * 24 * time.Hour)
	candles := make([]candlecache.Candle, 0, historyDays*24+1)
	previous := 100.0
	for i := 0; i <= historyDays*24; i++ {
		openTime := start.Add(time.Duration(i) * time.Hour)
		closeValue := 100 + 8*math.Sin(float64(i)/9)
		candles = append(candles, candlecache.Candle{
			OpenMs:   openTime.UnixMilli(),
			CloseMs:  openTime.Add(time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1h",
			Open:     fmt.Sprintf("%f", previous),
			High:     fmt.Sprintf("%f", math.Max(previous, closeValue)+1),
			Low:      fmt.Sprintf("%f", math.Min(previous, closeValue)-1),
			Close:    fmt.Sprintf("%f", closeValue),
			Volume:   "10",
		})
		previous = closeValue
	}
	body := map[string]interface{}{
		"type": "candleSnapshot",
		"req": map[string]interface{}{
			"coin": "BTC", "interval": "1h",
			"startTime": start.UnixMilli(), "endTime": now.UnixMilli(),
		},
	}
	payload, _ := json.Marshal(candles)
	store.MergePassthrough(body, payload)
	store.OnCandleFeedDropped("BTC", "1h")

	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/cvd-scan", cvdScanHandler)
	req := httptest.NewRequest(http.MethodPost, "/api/cvd-scan", bytes.NewBufferString(`{"coins":["BTC","BTC"]}`))
	req.Header.Set("Content-Type", "application/json")
	resp := httptest.NewRecorder()
	router.ServeHTTP(resp, req)
	if resp.Code != http.StatusOK {
		t.Fatalf("status = %d body=%s", resp.Code, resp.Body.String())
	}
	var decoded struct {
		Readings  []cvdScanReading `json:"readings"`
		Requested int              `json:"requested"`
		Errors    int              `json:"errors"`
	}
	if err := json.Unmarshal(resp.Body.Bytes(), &decoded); err != nil {
		t.Fatal(err)
	}
	if decoded.Requested != 1 || decoded.Errors != 0 || len(decoded.Readings) != 1 {
		t.Fatalf("unexpected response: %+v body=%s", decoded, resp.Body.String())
	}
	if decoded.Readings[0].Coin != "BTC" || decoded.Readings[0].BarTime <= 0 || !decoded.Readings[0].Finalized {
		t.Fatalf("unexpected reading: %+v", decoded.Readings[0])
	}
	before := decoded.Readings[0]
	if before.WeeklyCVD != nil {
		weeklyBefore := *before.WeeklyCVD
		before.WeeklyCVD = &weeklyBefore
	}
	if len(before.ResultID) != 64 || before.ResultID != cvdScanResultID(before) || before.ComputedAtMs <= 0 {
		t.Fatalf("missing derived result identity: %+v", before)
	}
	weekStart := candlecache.MondayUtcWeekStart(now)
	if now.Equal(weekStart) {
		if decoded.Readings[0].WeeklyCVD != nil {
			t.Fatalf("current week has no closed bar yet: %+v", decoded.Readings[0].WeeklyCVD)
		}
	} else if decoded.Readings[0].WeeklyCVD == nil || decoded.Readings[0].WeeklyCVD.WeekStartMs != weekStart.UnixMilli() {
		t.Fatalf("wrong or missing weekly boundary: %+v", decoded.Readings[0].WeeklyCVD)
	}

	// The independently repaired 5m dependency changes oscillator and weekly
	// delta without changing the 1h source revision or finalized-bar boundary.
	fiveMinuteStart := now.Add(-14 * 24 * time.Hour)
	fiveMinute := make([]candlecache.Candle, 14*24*12)
	for i := range fiveMinute {
		openTime := fiveMinuteStart.Add(time.Duration(i) * 5 * time.Minute)
		fiveMinute[i] = candlecache.Candle{OpenMs: openTime.UnixMilli(),
			CloseMs: openTime.Add(5*time.Minute).UnixMilli() - 1,
			Symbol:  "BTC", Interval: "5m", Open: "100", High: "102", Low: "98", Close: "99", Volume: "500"}
	}
	fiveMinutePayload, _ := json.Marshal(fiveMinute)
	store.MergePassthrough(map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{
		"coin": "BTC", "interval": "5m", "startTime": fiveMinuteStart.UnixMilli(), "endTime": time.Now().UnixMilli(),
	}}, fiveMinutePayload)
	requestAfter := httptest.NewRequest(http.MethodPost, "/api/cvd-scan", bytes.NewBufferString(`{"coins":["BTC"]}`))
	requestAfter.Header.Set("Content-Type", "application/json")
	responseAfter := httptest.NewRecorder()
	router.ServeHTTP(responseAfter, requestAfter)
	if responseAfter.Code != http.StatusOK {
		t.Fatalf("repair scan status=%d body=%s", responseAfter.Code, responseAfter.Body.String())
	}
	if err := json.Unmarshal(responseAfter.Body.Bytes(), &decoded); err != nil {
		t.Fatal(err)
	}
	if len(decoded.Readings) != 1 {
		t.Fatalf("missing repaired reading: %s", responseAfter.Body.String())
	}
	after := decoded.Readings[0]
	if after.SourceRevision != before.SourceRevision || after.BarTime != before.BarTime || !after.Finalized {
		t.Fatalf("dependency repair must retain the finalized 1h source identity: before=%+v after=%+v", before, after)
	}
	if after.Value == before.Value || after.DeltaMethod != "composite-ohlcv" || after.EnrichmentCoverage <= before.EnrichmentCoverage {
		t.Fatalf("5m repair did not reach published oscillator: before=%+v after=%+v", before, after)
	}
	if before.WeeklyCVD != nil && (after.WeeklyCVD == nil || after.WeeklyCVD.CurrentCVD == before.WeeklyCVD.CurrentCVD) {
		t.Fatalf("5m repair did not reach weekly delta: before=%+v after=%+v", before.WeeklyCVD, after.WeeklyCVD)
	}
	if after.ResultID == before.ResultID || after.ResultID != cvdScanResultID(after) || after.ComputedAtMs < before.ComputedAtMs {
		t.Fatalf("dependent correction must have a new result identity: before=%+v after=%+v", before, after)
	}
}

func TestCVDScanResultIDIgnoresObservationTime(t *testing.T) {
	reading := cvdScanReading{Coin: "BTC", BarTime: 3600, Value: 0.4, Finalized: true, SourceRevision: 42}
	first := cvdScanResultID(reading)
	reading.ResultID = first
	reading.ComputedAtMs = 12345
	if cvdScanResultID(reading) != first {
		t.Fatal("unchanged derived output must retain its identity across polling times")
	}
	reading.Value = -0.6
	if cvdScanResultID(reading) == first {
		t.Fatal("a changed derived value must change identity even at the same source revision")
	}
}

func TestNormalizeCVDScanCoins(t *testing.T) {
	got := normalizeCVDScanCoins([]string{" BTC ", "BTC", "xyz:GOLD", "", string(make([]byte, 65))})
	if len(got) != 2 || got[0] != "BTC" || got[1] != "xyz:GOLD" {
		t.Fatalf("normalized = %v", got)
	}
}

func TestWeeklyCVDHistoryCoveredUsesFullRangeNotRecentSuffix(t *testing.T) {
	now := time.Date(2026, 10, 1, 15, 0, 0, 0, time.UTC)
	prevWeekStart := candlecache.MondayUtcWeekStart(now).AddDate(0, 0, -7).UnixMilli()
	proof := candlecache.CandleProvenance{
		CoverageStartMs:   prevWeekStart - int64(time.Hour/time.Millisecond),
		VerifiedFromMs:    now.Add(-18 * time.Hour).UnixMilli(),
		VerifiedThroughMs: now.UnixMilli(),
	}
	if !weeklyCVDHistoryCovered(proof, now) {
		t.Fatal("a recent suffix verification must not hide covered weekly history")
	}
	proof.CoverageStartMs = prevWeekStart + 1
	if weeklyCVDHistoryCovered(proof, now) {
		t.Fatal("missing start of previous week must suppress weekly CVD")
	}
	proof.CoverageStartMs = prevWeekStart - 1
	proof.GapFromMs = prevWeekStart + 1
	if weeklyCVDHistoryCovered(proof, now) {
		t.Fatal("a history gap must suppress weekly CVD")
	}
}

func TestCVDScanHandlerRejectsTooManyUniqueCoins(t *testing.T) {
	coins := make([]string, maxCVDScanCoins+1)
	for i := range coins {
		coins[i] = fmt.Sprintf("COIN%d", i)
	}
	payload, err := json.Marshal(map[string]interface{}{"coins": coins})
	if err != nil {
		t.Fatal(err)
	}

	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/cvd-scan", cvdScanHandler)
	req := httptest.NewRequest(http.MethodPost, "/api/cvd-scan", bytes.NewReader(payload))
	req.Header.Set("Content-Type", "application/json")
	resp := httptest.NewRecorder()
	router.ServeHTTP(resp, req)

	if resp.Code != http.StatusBadRequest {
		t.Fatalf("status = %d body=%s", resp.Code, resp.Body.String())
	}
	if resp.Body.String() != `{"error":"too many scan coins"}` {
		t.Fatalf("body = %s", resp.Body.String())
	}
}
