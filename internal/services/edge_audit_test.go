package services

import (
	"context"
	"fmt"
	"hyperliquid-go/internal/infrastructure/typesafe"
	"io"
	"math"
	"net/http"
	"strings"
	"testing"
	"time"

	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/ports/cache"
	"hyperliquid-go/internal/services/testutil"
)

type edgeAuditExchange struct {
	*testutil.MockExchange
	book interface{}
	err  error
}

func (e edgeAuditExchange) GetL2Snapshot(context.Context, string, int, bool) (interface{}, error) {
	return e.book, e.err
}

func edgeAuditBook(bid, ask string) map[string]interface{} {
	return map[string]interface{}{"time": float64(time.Now().UnixMilli()), "levels": []interface{}{
		[]interface{}{map[string]interface{}{"px": bid, "sz": "10"}},
		[]interface{}{map[string]interface{}{"px": ask, "sz": "10"}},
	}}
}

func TestEdgeAuditRejectsUnknownBookLiquidity(t *testing.T) {
	prices := testutil.NewMockPriceCache()
	prices.Set("BTC", cache.PriceCacheEntry{Buy: 65000, Sell: 65010, Time: time.Now()})
	stale := edgeAuditBook("65000", "65010")
	stale["time"] = time.Now().Add(-time.Minute).UnixMilli()
	invalidTime := edgeAuditBook("65000", "65010")
	invalidTime["time"] = "bad-time"
	for _, tc := range []struct {
		name string
		book interface{}
		err  error
	}{
		{"failed-read", nil, fmt.Errorf("orderbook unavailable")},
		{"missing-book", nil, nil},
		{"empty-book", map[string]interface{}{}, nil},
		{"crossed", edgeAuditBook("65020", "65010"), nil},
		{"nonfinite", edgeAuditBook("65000", "Inf"), nil},
		{"stale", stale, nil},
		{"invalid-time", invalidTime, nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			svc := NewJevService(nil, edgeAuditExchange{testutil.NewMockExchange(), tc.book, tc.err}, prices, nil)
			result, err := svc.AuditPreTrade(context.Background(), "BTC", true, 10000)
			if err == nil || result != nil {
				t.Fatalf("unknown liquidity returned result=%+v err=%v", result, err)
			}
		})
	}
}

func TestEdgeAuditUsesBookInsteadOfStaleMark(t *testing.T) {
	prices := testutil.NewMockPriceCache()
	prices.Set("BTC", cache.PriceCacheEntry{Buy: 1, Sell: 2, Time: time.Now().Add(-time.Hour)})
	svc := NewJevService(nil, edgeAuditExchange{testutil.NewMockExchange(), edgeAuditBook("65000", "65010"), nil}, prices, nil)
	result, err := svc.AuditPreTrade(context.Background(), "BTC", true, 10000)
	if err != nil || !result.Approved || result.MidPrice != 65005 {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	for _, size := range []float64{math.NaN(), math.Inf(1), -1, 0} {
		if result, err := svc.AuditPreTrade(context.Background(), "BTC", true, size); err == nil || result != nil {
			t.Fatalf("accepted invalid size %v", size)
		}
	}
}

func TestEdgeAuditBulkValidatesEveryOrderAndOwnsNetwork(t *testing.T) {
	t.Chdir(t.TempDir())
	ex := testutil.NewMockExchange()
	calls := 0
	ex.PlaceBulkOrdersFunc = func(orders []models.OrderRequest) ([]interface{}, error) {
		calls++
		for _, order := range orders {
			if !order.Testnet || order.Mainnet {
				t.Fatalf("batch network not propagated: %+v", order)
			}
		}
		return []interface{}{map[string]interface{}{"resting": map[string]interface{}{"oid": 1}}}, nil
	}
	svc := NewOrderService(ex, nil, nil, NewRateLimiter(100, time.Minute), nil, nil)
	valid := models.OrderRequest{Coin: "BTC", Sz: 100, LimitPx: 65000}
	for _, bad := range []models.OrderRequest{
		{Coin: "BTC", Sz: -1}, {Coin: "BTC", Sz: math.NaN()},
		{Coin: "BTC", Sz: 100, LimitPx: -1}, {Coin: "BTC", Sz: 100, SlPct: 101},
		{Coin: " ", Sz: 100},
	} {
		result, err := svc.PlaceBulkOrders(context.Background(), models.BulkOrderRequest{PrivateKey: strings.Repeat("a", 64), Orders: []models.OrderRequest{valid, bad}})
		if err == nil || result == nil || result.Error == "" || calls != 0 {
			t.Fatalf("invalid batch dispatched: result=%+v err=%v calls=%d", result, err, calls)
		}
	}
	_, err := svc.PlaceBulkOrders(context.Background(), models.BulkOrderRequest{PrivateKey: strings.Repeat("a", 64), Testnet: true, Orders: []models.OrderRequest{valid}})
	if err != nil || calls != 1 {
		t.Fatalf("valid batch: err=%v calls=%d", err, calls)
	}
}

func TestEdgeAuditMalformedAcceptanceRemainsAmbiguous(t *testing.T) {
	for _, raw := range []interface{}{nil, map[string]interface{}{}, map[string]interface{}{"resting": map[string]interface{}{"oid": 1.5}}} {
		result := normalizeExchangeOrderResult(raw, 0)
		if result.Accepted || !result.Ambiguous {
			t.Fatalf("malformed result reported rejection: %+v", result)
		}
		result = normalizeExchangeBulkStatus(raw, 0)
		if result.Accepted || !result.Ambiguous {
			t.Fatalf("malformed bulk status: %+v", result)
		}
	}
	if result := normalizeExchangeOrderResult(map[string]interface{}{"error": "rejected", "resting": map[string]interface{}{"oid": 10}}, 0); result.Accepted || result.Ambiguous {
		t.Fatalf("explicit rejection became acceptance: %+v", result)
	}
}

func TestEdgeAuditLiquidityRejectsUnknownAndNonfiniteInputs(t *testing.T) {
	for _, field := range []string{"markPx", "openInterest", "dayNtlVlm"} {
		for _, value := range []interface{}{nil, "NaN", "+Inf", -1.0} {
			row := map[string]interface{}{"markPx": 100.0, "openInterest": 1e6, "dayNtlVlm": 1e8}
			row[field] = value
			if meetsLiquidityFloor(row) {
				t.Fatalf("%s=%v qualified", field, value)
			}
		}
	}
	t.Setenv("PEZ_EDGE_AUDIT_FLOAT", "Inf")
	if value := envFloatDefault("PEZ_EDGE_AUDIT_FLOAT", 3); value != 3 {
		t.Fatalf("nonfinite env accepted: %v", value)
	}
}

func TestEdgeAuditMispricingPreservesSourceAge(t *testing.T) {
	now := mustTime(t, "2026-06-27T10:00:00Z")
	row := liquidCtx("NVDA", "102", "101")
	row["_sourceAsOfMs"] = now.Add(-time.Minute).UnixMilli()
	mock := &testutil.MockExchange{GetAssetCtxsFunc: func(dex string) ([]interface{}, error) { return []interface{}{row}, nil }}
	svc := NewMarketDataService(mock, nil, nil, nil, MarketNewsOptions{})
	candidates, _, err := svc.collectMispricingCandidates(context.Background(), now)
	if err != nil || len(candidates) != 1 || candidates[0].entry.AsOfMs != now.Add(-time.Minute).UnixMilli() {
		t.Fatalf("source age renewed: %+v %v", candidates, err)
	}
	row["_sourceAsOfMs"] = "NaN"
	candidates, _, _ = svc.collectMispricingCandidates(context.Background(), now)
	if len(candidates) != 0 {
		t.Fatal("invalid source timestamp accepted")
	}
}

func TestEdgeAuditDistantLiquidityCannotApproveThinTouch(t *testing.T) {
	book := edgeAuditBook("100", "100.1")
	book["levels"] = []interface{}{
		[]interface{}{map[string]interface{}{"px": "100", "sz": "0.01"}, map[string]interface{}{"px": "90", "sz": "100000"}},
		[]interface{}{map[string]interface{}{"px": "100.1", "sz": "0.01"}, map[string]interface{}{"px": "110", "sz": "100000"}},
	}
	svc := NewJevService(nil, edgeAuditExchange{testutil.NewMockExchange(), book, nil}, nil, nil)
	audit, err := svc.AuditPreTrade(context.Background(), "BTC", true, 1000)
	if err != nil || audit.Approved || audit.Depth50Bps > 2 || audit.PermissionVerdict != "deny" {
		t.Fatalf("distant liquidity approved: %+v %v", audit, err)
	}
	delete(book, "time")
	if _, err := svc.AuditPreTrade(context.Background(), "BTC", true, 1000); err == nil {
		t.Fatal("missing source timestamp accepted")
	}
}

func TestEdgeAuditCompletedOrdersDoNotBecomeOpenOrders(t *testing.T) {
	runtime := NewAccountRuntime()
	svc := NewOrderService(testutil.NewMockExchange(), nil, nil, NewRateLimiter(100, time.Minute), nil, runtime)
	account := "0x" + strings.Repeat("a", 40)
	req := models.OrderRequest{Coin: "BTC", Sz: 100, LimitPx: 100, ReduceOnly: true}
	svc.registerAcceptedOrders(account, []models.OrderRequest{req}, []interface{}{map[string]interface{}{"filled": map[string]interface{}{"oid": 1, "totalSz": "1", "avgPx": "100"}}})
	if len(runtime.GetSnapshot(account).Orders) != 0 {
		t.Fatal("completed order became open")
	}
	req.LimitPx = 0
	svc.registerAcceptedOrders(account, []models.OrderRequest{req}, []interface{}{map[string]interface{}{"resting": map[string]interface{}{"oid": 2}}})
	if len(runtime.GetSnapshot(account).Orders) != 0 {
		t.Fatal("USD market size became coin quantity")
	}
	req.LimitPx = 100
	svc.registerAcceptedOrders(account, []models.OrderRequest{req}, []interface{}{map[string]interface{}{"resting": map[string]interface{}{"oid": 3}}})
	orders := runtime.GetSnapshot(account).Orders
	if len(orders) != 1 || orders[0].(map[string]interface{})["reduceOnly"] != true {
		t.Fatalf("resting flags lost: %+v", orders)
	}
}

func TestEdgeAuditProtectionPriceMustRemainPositive(t *testing.T) {
	svc := NewOrderService(nil, nil, nil, NewRateLimiter(100, time.Minute), nil, nil)
	req := models.OrderRequest{PrivateKey: strings.Repeat("a", 64), Coin: "BTC", Sz: 100, IsBuy: true, SlPct: 100}
	if err := svc.validate(req); err == nil {
		t.Fatal("zero long stop allowed")
	}
	req.IsBuy, req.SlPct, req.TpPct = false, 0, 100
	if err := svc.validate(req); err == nil {
		t.Fatal("zero short take profit allowed")
	}
}

func TestEdgeAuditUnknownAcceptanceJournalIsTruthful(t *testing.T) {
	t.Chdir(t.TempDir())
	mock := testutil.NewMockExchange()
	mock.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { return map[string]interface{}{}, nil }
	svc := NewOrderService(mock, nil, nil, NewRateLimiter(100, time.Minute), nil, nil)
	journal, err := NewExecutionJournal("journal.jsonl", 10)
	if err != nil {
		t.Fatal(err)
	}
	defer journal.Close()
	svc.SetJournal(journal)
	result, err := svc.PlaceOrder(context.Background(), models.OrderRequest{PrivateKey: strings.Repeat("a", 64), Coin: "BTC", Sz: 100})
	if err != nil || !result.Ambiguous {
		t.Fatalf("unknown result: %+v %v", result, err)
	}
	rows := journal.GetEntries("", "", 1)
	if len(rows) != 1 || rows[0].Status != "ambiguous" || rows[0].Success || rows[0].OrderType != "MARKET" {
		t.Fatalf("misleading journal: %+v", rows)
	}
}

type edgeAuditTransport func(*http.Request) (*http.Response, error)

func (fn edgeAuditTransport) RoundTrip(req *http.Request) (*http.Response, error) { return fn(req) }

func TestEdgeAuditInvalidTypedDecisionsUseMeasuredFallback(t *testing.T) {
	for _, answers := range []string{`{}`, `{"slippage_risk":{"type":"choice","choice":"acceptable"},"toxic_flow":{"type":"choice"}}`} {
		client := typesafe.NewClient("test-key", "https://typesafe.example", "jev-latest", &http.Client{Transport: edgeAuditTransport(func(req *http.Request) (*http.Response, error) {
			raw := `{"model":"fixture","answers":` + answers + `}`
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(raw)), Header: make(http.Header)}, nil
		})})
		svc := NewJevService(client, edgeAuditExchange{testutil.NewMockExchange(), edgeAuditBook("65000", "65010"), nil}, nil, nil)
		result, err := svc.AuditPreTrade(context.Background(), "BTC", true, 10000)
		if err != nil || !strings.Contains(result.Model, "autonomous-fallback") {
			t.Fatalf("invalid decision trusted: %+v %v", result, err)
		}
	}
}

func TestEdgeAuditExtraBulkStatusesRemainUnresolved(t *testing.T) {
	t.Chdir(t.TempDir())
	mock := testutil.NewMockExchange()
	mock.PlaceBulkOrdersFunc = func([]models.OrderRequest) ([]interface{}, error) {
		return []interface{}{map[string]interface{}{"resting": map[string]interface{}{"oid": 1}}, map[string]interface{}{"resting": map[string]interface{}{"oid": 2}}}, nil
	}
	runtime := NewAccountRuntime()
	svc := NewOrderService(mock, nil, nil, NewRateLimiter(100, time.Minute), nil, runtime)
	result, err := svc.PlaceBulkOrders(context.Background(), models.BulkOrderRequest{PrivateKey: strings.Repeat("a", 64), Orders: []models.OrderRequest{{Coin: "BTC", Sz: 100, LimitPx: 65000}}})
	if err != nil || !result.Ambiguous || len(result.Statuses) != 1 || result.Statuses[0].Accepted {
		t.Fatalf("extra statuses accepted: %+v %v", result, err)
	}
}
