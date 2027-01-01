package services

import (
	"context"
	"encoding/json"
	"fmt"
	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/services/testutil"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Regression fixtures use a public throwaway key, temporary persistence, and a mock exchange.
const repairDummyKey = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

func repairBotFixture(t *testing.T) (*BotService, *botSession, *testutil.MockExchange) {
	t.Helper()
	t.Chdir(t.TempDir()) // No production persistence, keys, bot or network.
	ex := testutil.NewMockExchange()
	ex.GetMidPriceFunc = func(string, bool) (float64, error) { return 112, nil }
	osvc := NewOrderService(ex, testutil.NewMockPriceCache(), testutil.NewMockMetadataCache(), NewRateLimiter(1000, time.Minute), nil, NewAccountRuntime())
	bot := NewBotService(osvc, ex, nil, filepath.Join(t.TempDir(), "bot.json"))
	bot.SetCandleSnapshotFetcher(func(context.Context, string, string, int64, int64) ([]byte, error) {
		rows := make([]map[string]interface{}, 20)
		for i := range rows {
			rows[i] = map[string]interface{}{"t": time.Now().Add(-time.Duration(20-i) * 24 * time.Hour).UnixMilli(), "h": 102 + i, "l": 98 + i, "c": 100 + i, "v": 1000 + i*10}
		}
		return json.Marshal(rows)
	})
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	s := &botSession{ctx: ctx, cancel: cancel, privateKey: repairDummyKey, account: "audit", strategy: "rvwap-short-bollinger", coin: "BTC", orderIDs: []int64{101, 202}, config: normalizeBotConfig(models.BotConfig{OrdersPerSide: 2, OrderSize: 15, BidSkew: 1, AskSkew: 1}), signalCh: make(chan struct{}, 1)}
	bot.session = s
	return bot, s, ex
}

func TestBotRetainsUnconfirmedCancellation(t *testing.T) {
	bot, s, ex := repairBotFixture(t)
	ex.BulkCancelOrdersFunc = func(string, []models.CancelEntry, bool) ([]int64, error) { return []int64{101}, nil }
	if err := bot.cancelSessionOrders(context.Background(), s, repairDummyKey); err == nil || len(s.orderIDs) != 1 || s.orderIDs[0] != 202 {
		t.Fatalf("err=%v ids=%v", err, s.orderIDs)
	}
}
func TestBotHaltsReplacementAfterCancelFailure(t *testing.T) {
	bot, s, ex := repairBotFixture(t)
	placed := 0
	ex.BulkCancelOrdersFunc = func(string, []models.CancelEntry, bool) ([]int64, error) {
		return nil, fmt.Errorf("cancellation unavailable")
	}
	ex.PlaceBulkOrdersFunc = func([]models.OrderRequest) ([]interface{}, error) { placed++; return nil, nil }
	if err := bot.runCycle(s); err == nil || placed != 0 || len(s.orderIDs) != 2 {
		t.Fatalf("err=%v placed=%d ids=%v", err, placed, s.orderIDs)
	}
}
func TestBotStopDrainsLateAcceptance(t *testing.T) {
	bot, s, ex := repairBotFixture(t)
	entered := make(chan struct{})
	finish := make(chan struct{})
	done := make(chan error, 1)
	stopped := make(chan struct{})
	lateCancelled := false
	ex.BulkCancelOrdersFunc = func(_ string, reqs []models.CancelEntry, _ bool) ([]int64, error) {
		ids := make([]int64, len(reqs))
		for i, r := range reqs {
			ids[i] = r.Oid
			if r.Oid == 999 {
				lateCancelled = true
			}
		}
		return ids, nil
	}
	ex.PlaceBulkOrdersFunc = func(reqs []models.OrderRequest) ([]interface{}, error) {
		close(entered)
		<-finish
		rows := make([]interface{}, len(reqs))
		for i := range rows {
			rows[i] = map[string]interface{}{"resting": map[string]interface{}{"oid": 999 + i}}
		}
		return rows, nil
	}
	go func() { done <- bot.runCycle(s) }()
	<-entered
	go func() { bot.Stop(context.Background(), repairDummyKey); close(stopped) }()
	waitFor(t, time.Second, func() bool { bot.mu.RLock(); defer bot.mu.RUnlock(); return s.stopping })
	if status := bot.Status(); !status.Stopping || status.Running {
		t.Fatalf("stop cleanup hidden: %+v", status)
	}
	close(finish)
	if err := <-done; err != context.Canceled {
		t.Fatalf("cycle: %v", err)
	}
	<-stopped
	if bot.Status().Running || !lateCancelled {
		t.Fatalf("running=%v lateCancelled=%v", bot.Status().Running, lateCancelled)
	}
	bot.Stop(context.Background(), repairDummyKey)
}
func TestBotPersistsUnknownPlacementBeforeDispatch(t *testing.T) {
	bot, s, ex := repairBotFixture(t)
	ex.BulkCancelOrdersFunc = func(_ string, reqs []models.CancelEntry, _ bool) ([]int64, error) {
		ids := make([]int64, len(reqs))
		for i, r := range reqs {
			ids[i] = r.Oid
		}
		return ids, nil
	}
	ex.PlaceBulkOrdersFunc = func(reqs []models.OrderRequest) ([]interface{}, error) {
		state, err := bot.loadState()
		if err != nil || state == nil || len(state.PendingCloids) != len(reqs) {
			t.Fatalf("ownership not persisted: %v %+v", err, state)
		}
		for i, r := range reqs {
			if r.Cloid != state.PendingCloids[i] {
				t.Fatal("wire ownership mismatch")
			}
		}
		return nil, fmt.Errorf("http 502: lost response")
	}
	if err := bot.runCycle(s); err == nil || len(s.pendingCloids) == 0 {
		t.Fatalf("err=%v pending=%v", err, s.pendingCloids)
	}
	ex.CancelByCloidFunc = func(string, string, string, bool) error { return fmt.Errorf("cancel confirmation unavailable") }
	bot.Stop(context.Background(), repairDummyKey)
	if bot.Status().Running || len(s.pendingCloids) == 0 {
		t.Fatal("unknown ownership discarded")
	}
	state, err := bot.loadState()
	if err != nil || state == nil || state.Running || len(state.PendingCloids) == 0 {
		t.Fatalf("unsafe persisted recovery: %+v %v", state, err)
	}
}
func TestProtectionRequiresEveryLegStatus(t *testing.T) {
	_, _, ex := repairBotFixture(t)
	ex.PlaceTriggerOrdersFunc = func([]models.TriggerOrderRequest) []error { return []error{nil} }
	svc := NewOrderService(ex, nil, nil, NewRateLimiter(1000, time.Minute), nil, nil)
	u := protectionAttachUnit{Tid: "repair", AvgPx: 100, SzCoin: 1, TP: protectionLeg{Required: true}, SL: protectionLeg{Required: true}}
	got := svc.attemptProtectionAttachUnit(context.Background(), "repair", models.OrderRequest{PrivateKey: repairDummyKey, Coin: "BTC", IsBuy: true, TpPct: 2, SlPct: 1}, u, true, true, time.Now())
	if !got.TP.Done || got.SL.Done || got.SL.LastError == "" {
		t.Fatalf("incomplete result marked complete: %+v", got)
	}
}
func TestExecutionJournalNotionalAndLegacyUnits(t *testing.T) {
	bot, _, ex := repairBotFixture(t)
	ex.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) {
		return map[string]interface{}{"resting": map[string]interface{}{"oid": 101}}, nil
	}
	j, err := NewExecutionJournal(filepath.Join(t.TempDir(), "journal.jsonl"), 100)
	if err != nil {
		t.Fatal(err)
	}
	defer j.Close()
	bot.orderService.SetJournal(j)
	result, err := bot.orderService.PlaceOrder(context.Background(), models.OrderRequest{PrivateKey: repairDummyKey, Coin: "BTC", IsBuy: true, Sz: 100, LimitPx: 50000})
	if err != nil || !result.Accepted {
		t.Fatalf("%+v %v", result, err)
	}
	if got := j.GetSummary().TotalVolumeUsd; got != 100 {
		t.Fatalf("notional=%g", got)
	}
	if err := j.Record(models.JournalEntry{Action: "PLACE_ORDER", Sz: 100, LimitPx: 50000, Success: true, RealizedSlippageBps: 50}); err != nil {
		t.Fatal(err)
	}
	if got := j.GetSummary(); got.TotalVolumeUsd != 100 || got.LegacyAmbiguousEntries != 1 || got.AvgSlippageBps != 0 {
		t.Fatalf("legacy rows guessed: %+v", got)
	}
}
func TestBrentLondonAndSundaySession(t *testing.T) {
	s := SessionFor("xyz:BRENTOIL")
	for _, test := range []struct {
		at   string
		open bool
	}{{"2026-09-29T21:30:00Z", true}, {"2026-09-29T22:30:00Z", false}, {"2026-09-27T21:59:00Z", false}, {"2026-09-27T22:00:00Z", true}, {"2026-03-17T00:30:00Z", false}, {"2026-03-17T01:00:00Z", true}, {"2026-10-27T00:30:00Z", false}} {
		at, _ := time.Parse(time.RFC3339, test.at)
		if got := s.IsOpen(at); got != test.open {
			t.Errorf("%s open=%v", test.at, got)
		}
	}
	at, _ := time.Parse(time.RFC3339, "2026-09-29T22:30:00Z")
	closeAt, ok := s.LastClose(at)
	if !ok || closeAt.Format(time.RFC3339) != "2026-09-29T22:00:00Z" {
		t.Fatalf("close=%v ok=%v", closeAt, ok)
	}
}

func TestUnknownProtectionReconcilesAcceptanceWithoutDuplicate(t *testing.T) {
	_, _, ex := repairBotFixture(t)
	svc := NewOrderService(ex, nil, nil, NewRateLimiter(1000, time.Minute), nil, nil)
	u := protectionAttachUnit{Tid: "lost", AvgPx: 100, SzCoin: 1, SL: protectionLeg{Required: true, Unknown: true}}
	req := models.OrderRequest{PrivateKey: repairDummyKey, Coin: "BTC", IsBuy: true, SlPct: 1, Mainnet: true}
	ensureProtectionCloids("repair", req, &u)
	placed := 0
	ex.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { placed++; return nil }
	ex.GetOpenOrdersFunc = func(string) ([]interface{}, error) {
		return []interface{}{map[string]interface{}{"cloid": u.SL.Cloid}}, nil
	}
	got := svc.attemptProtectionAttachUnit(context.Background(), "repair", req, u, false, true, time.Now())
	if !got.SL.Done || got.SL.Unknown || placed != 0 {
		t.Fatalf("duplicate acceptance: %+v placements=%d", got, placed)
	}
	ex.GetOpenOrdersFunc = func(string) ([]interface{}, error) { return nil, nil }
	ex.CancelByCloidFunc = func(string, string, string, bool) error { return fmt.Errorf("not confirmed") }
	got = svc.attemptProtectionAttachUnit(context.Background(), "repair", req, u, false, true, time.Now())
	if got.SL.Done || !got.SL.Unknown || placed != 0 {
		t.Fatalf("unknown retry dispatched: %+v placements=%d", got, placed)
	}
}
func TestProtectionPersistsUnknownBeforeDispatchAndRetainsExpiredWork(t *testing.T) {
	_, _, ex := repairBotFixture(t)
	svc := NewOrderService(ex, nil, nil, NewRateLimiter(1000, time.Minute), nil, nil)
	req := models.OrderRequest{PrivateKey: repairDummyKey, Coin: "BTC", IsBuy: true, SlPct: 1, Mainnet: true}
	u := protectionAttachUnit{Tid: "durable", AvgPx: 100, SzCoin: 1, SL: protectionLeg{Required: true}}
	svc.protectionByID["repair"] = map[int64]protectionRequest{17: {Coin: "BTC", Mainnet: true, CreatedAt: time.Now().Add(-48 * time.Hour), Attaches: []protectionAttachUnit{u}}}
	ex.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error {
		data, err := os.ReadFile(pendingProtectionFile)
		if err != nil {
			t.Fatal(err)
		}
		var saved map[string]map[string]persistedProtection
		if err := json.Unmarshal(data, &saved); err != nil {
			t.Fatal(err)
		}
		if !saved["repair"]["17"].Attaches[0].SL.Unknown {
			t.Fatal("dispatch ownership not durable")
		}
		return fmt.Errorf("http 502: lost response")
	}
	svc.applyAttachAttempt(context.Background(), "repair", 17, u.Tid, req)
	restored := NewOrderService(ex, nil, nil, NewRateLimiter(1000, time.Minute), nil, nil)
	restored.loadPendingProtection()
	entry, ok := restored.protectionByID["repair"][17]
	if !ok || !entry.Attaches[0].SL.Unknown {
		t.Fatalf("expired unknown work discarded: %+v", entry)
	}
}
func TestBrentSettlementOnlyHolidayRemainsOpen(t *testing.T) {
	s := SessionFor("xyz:BRENTOIL")
	for _, at := range []string{"2026-01-19T21:00:00Z", "2026-02-16T21:00:00Z", "2027-01-18T21:00:00Z"} {
		now, _ := time.Parse(time.RFC3339, at)
		if !s.IsOpen(now) {
			t.Errorf("settlement-only holiday unexpectedly closed: %s", at)
		}
	}
}

func TestBulkMissingStatusKeepsUnknownOwnershipSeparate(t *testing.T) {
	bot, session, ex := repairBotFixture(t)
	ex.BulkCancelOrdersFunc = func(_ string, requests []models.CancelEntry, _ bool) ([]int64, error) {
		ids := make([]int64, len(requests))
		for i, r := range requests {
			ids[i] = r.Oid
		}
		return ids, nil
	}
	ex.PlaceBulkOrdersFunc = func([]models.OrderRequest) ([]interface{}, error) {
		return []interface{}{map[string]interface{}{"resting": map[string]interface{}{"oid": 999}}}, nil
	}
	if err := bot.runCycle(session); err == nil {
		t.Fatal("missing status reported success")
	}
	if len(session.orderIDs) != 1 || session.orderIDs[0] != 999 || len(session.pendingCloids) != 2 {
		t.Fatalf("known and unknown ownership conflated: ids=%v unknown=%v", session.orderIDs, session.pendingCloids)
	}
}
func TestJournalRotationRestoresArchiveAndBoundsOversize(t *testing.T) {
	t.Chdir(t.TempDir())
	j, err := NewExecutionJournal("journal.jsonl", 100)
	if err != nil {
		t.Fatal(err)
	}
	j.maxBytes = 1024
	for i := 0; i < 12; i++ {
		if err := j.Record(models.JournalEntry{Action: "PLACE_ORDER", Coin: "BTC", Success: true, Sz: 100, SchemaVersion: 2, SizeUnit: "usd", Phase: "submission"}); err != nil {
			t.Fatal(err)
		}
	}
	if err := j.Record(models.JournalEntry{Action: strings.Repeat("x", 2048)}); err == nil {
		t.Fatal("oversize entry accepted")
	}
	j.Close()
	restored, err := NewExecutionJournal("journal.jsonl", 100)
	if err != nil {
		t.Fatal(err)
	}
	defer restored.Close()
	if len(restored.entries) < 2 {
		t.Fatal("archive rows not restored")
	}
	for _, path := range []string{"journal.jsonl", "journal.jsonl.1"} {
		info, err := os.Stat(path)
		if err != nil || info.Size() > 1024 {
			t.Fatalf("unbounded journal: %s %v", path, err)
		}
	}
}

func TestProtectionDoesNotBorrowAnotherAccountsKey(t *testing.T) {
	_, _, ex := repairBotFixture(t)
	ex.GetAddressFromPrivateKeyFunc = func(string) (string, error) { return "0x2222222222222222222222222222222222222222", nil }
	calls := 0
	ex.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { calls++; return nil }
	svc := NewOrderService(ex, nil, nil, NewRateLimiter(1000, time.Minute), nil, nil)
	u := protectionAttachUnit{Tid: "restored", AvgPx: 100, SzCoin: 1, SL: protectionLeg{Required: true}}
	got := svc.attemptProtectionAttachUnit(context.Background(), "0x1111111111111111111111111111111111111111", models.OrderRequest{PrivateKey: repairDummyKey, Coin: "BTC", SlPct: 1, Mainnet: true}, u, false, true, time.Now())
	if calls != 0 || got.SL.Done || got.SL.LastError == "" {
		t.Fatalf("wrong owner dispatched: %+v calls=%d", got, calls)
	}
}
