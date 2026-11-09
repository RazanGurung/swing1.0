package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"hyperliquid-go/internal/infrastructure/candlecache"
)

func TestResidentHistoryRefreshesOnlySuffix(t *testing.T) {
	now := time.Now().UnixMilli()
	width := int64(time.Hour / time.Millisecond)
	start := now - 190*24*width
	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) { return nil, nil }, 1000000)
	store.OnMarketWSReconnect()
	store.RegisterSeries("GRAM", "1h", 190*24*width)
	old := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "GRAM", "interval": "1h", "startTime": start - width, "endTime": now - 300000}}
	current := candlecache.Candle{OpenMs: now / width * width, CloseMs: now/width*width + width - 1, Symbol: "GRAM", Interval: "1h", Open: "1", High: "2", Low: "1", Close: "2", Volume: "10", Trades: 10}
	first := current
	first.OpenMs = start
	first.CloseMs = start + width - 1
	store.MergePassthroughCandles(old, []candlecache.Candle{first, current})
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "GRAM", "interval": "1h", "startTime": start, "endTime": now}}
	if data, _, ok := store.ServeChartInfoRequest(body); !ok || len(data) <= 2 {
		t.Fatal("resident history precondition not met")
	}
	var sentStart int64
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Req struct {
				StartTime int64 `json:"startTime"`
			} `json:"req"`
		}
		json.NewDecoder(r.Body).Decode(&req)
		sentStart = req.Req.StartTime
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode([]candlecache.Candle{current})
	}))
	defer upstream.Close()
	previous := runtime.candleStore
	runtime.candleStore = store
	defer func() { runtime.candleStore = previous }()
	payload, _, _, _, _, err := passthroughCandleSnapshot(context.Background(), upstream.URL, candlePassthroughSem, body)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("resident span=190d stale proof=5m upstream span=%dh", (now-sentStart)/width)
	if sentStart <= start || now-sentStart > 2*width+300000 {
		t.Error("stale-tail refresh requested full resident display history instead of a bounded suffix")
	}
	var rows []candlecache.Candle
	if err := json.Unmarshal(payload, &rows); err != nil || len(rows) != 2 || rows[0].OpenMs != first.OpenMs {
		t.Fatalf("suffix response lost resident historical rows: %s (%v)", payload, err)
	}
}

func TestTailRepairFallsBackToFullHistoryWhenGapChanges(t *testing.T) {
	now := time.Now().UnixMilli()
	width := int64(time.Hour / time.Millisecond)
	current := now / width * width
	start := now - 190*24*width
	store := candlecache.New(func(context.Context, string, string, int64, int64) ([]candlecache.Candle, error) { return nil, nil }, 1000000)
	store.OnMarketWSReconnect()
	store.RegisterSeries("GRAM", "1h", 190*24*width)
	makeRow := func(open int64) candlecache.Candle {
		return candlecache.Candle{OpenMs: open, CloseMs: open + width - 1, Symbol: "GRAM", Interval: "1h", Open: "1", High: "2", Low: "1", Close: "2", Volume: "10", Trades: 10}
	}
	first, old, tail := makeRow(start), makeRow(current-4*width), makeRow(current)
	body := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "GRAM", "interval": "1h", "startTime": start, "endTime": now}}
	seeded := map[string]interface{}{"type": "candleSnapshot", "req": map[string]interface{}{"coin": "GRAM", "interval": "1h", "startTime": start - width, "endTime": now - 300000}}
	store.MergePassthroughCandles(seeded, []candlecache.Candle{first, old})
	var starts []int64
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Req struct {
				Start int64 `json:"startTime"`
			} `json:"req"`
		}
		json.NewDecoder(r.Body).Decode(&req)
		starts = append(starts, req.Req.Start)
		rows := []candlecache.Candle{tail}
		if len(starts) == 1 {
			// A real-time jump creates a new generation while the suffix is in flight.
			store.ApplyWSCandle(map[string]interface{}{"data": map[string]interface{}{"t": tail.OpenMs, "T": tail.CloseMs, "s": "GRAM", "i": "1h", "o": "1", "h": "2", "l": "1", "c": "2", "v": "10", "n": 10}})
		} else {
			rows = []candlecache.Candle{first, old, tail}
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(rows)
	}))
	defer upstream.Close()
	previous := runtime.candleStore
	runtime.candleStore = store
	defer func() { runtime.candleStore = previous }()
	payload, _, _, _, _, err := passthroughCandleSnapshot(context.Background(), upstream.URL, make(chan struct{}, 1), body)
	if err != nil {
		t.Fatal(err)
	}
	if len(starts) != 2 || starts[0] <= start || starts[1] != start {
		t.Fatalf("fallback did not restore full request: %v", starts)
	}
	var rows []candlecache.Candle
	json.Unmarshal(payload, &rows)
	if len(rows) != 3 || rows[0].OpenMs != start {
		t.Fatalf("returned a suffix instead of the full history: %s", payload)
	}
}
