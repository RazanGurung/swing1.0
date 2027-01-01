package services

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"hyperliquid-go/internal/accountcache"
	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/services/testutil"
	"hyperliquid-go/internal/signingsession"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

const auditOwnerA = "0x1111111111111111111111111111111111111111"
const auditOwnerB = "0x2222222222222222222222222222222222222222"

func auditService(t *testing.T) (*OrderService, *testutil.MockExchange) {
	t.Helper()
	t.Chdir(t.TempDir())
	accountcache.Clear()
	t.Cleanup(accountcache.Clear)
	m := testutil.NewMockExchange()
	m.GetAddressFromPrivateKeyFunc = func(string) (string, error) { return auditOwnerA, nil }
	service := NewOrderService(m, testutil.NewMockPriceCache(), testutil.NewMockMetadataCache(), NewRateLimiter(1000, time.Minute), nil, NewAccountRuntime())
	ctx, cancel := context.WithCancel(context.Background())
	service.SetLifecycleContext(ctx)
	t.Cleanup(func() { waitAuditProtectionIdle(t, service); cancel() })
	return service, m
}
func auditReq() models.OrderRequest {
	return models.OrderRequest{PrivateKey: strings.Repeat("1", 64), Coin: "BTC", IsBuy: true, Sz: 100, LimitPx: 100, SlPct: 1, Mainnet: true}
}
func auditFill() []interface{} {
	return []interface{}{map[string]interface{}{"oid": float64(777), "tid": float64(17), "px": "100", "sz": "0.5", "coin": "BTC"}}
}
func auditResting() interface{} {
	return map[string]interface{}{"resting": map[string]interface{}{"oid": float64(777)}}
}
func TestAuditEarlyFillBeforePlacementAck(t *testing.T) {
	s, m := auditService(t)
	var triggers atomic.Int32
	m.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { triggers.Add(1); return nil }
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) {
		s.ProcessUserFills(context.Background(), auditOwnerA, auditFill())
		return auditResting(), nil
	}
	result, err := s.PlaceOrder(context.Background(), auditReq())
	if err != nil || !result.Accepted {
		t.Fatalf("setup: %v %v", result, err)
	}
	s.retryIncompleteProtectionAttachesOnce(context.Background())
	deadline := time.Now().Add(time.Second)
	for triggers.Load() == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if triggers.Load() == 0 {
		t.Fatalf("entry accepted; fill delivered before ack; subsequent retry sweep placed 0 protection orders")
	}
}
func TestAuditDelayedFillAfterCancel(t *testing.T) {
	for _, via := range []string{"confirmed-cancel", "order-update"} {
		t.Run(via, func(t *testing.T) {
			s, m := auditService(t)
			var triggers atomic.Int32
			m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { return auditResting(), nil }
			m.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { triggers.Add(1); return nil }
			if _, err := s.PlaceOrder(context.Background(), auditReq()); err != nil {
				t.Fatal(err)
			}
			if via == "confirmed-cancel" {
				if err := s.CancelOrder(context.Background(), strings.Repeat("1", 64), "BTC", 777, false); err != nil {
					t.Fatal(err)
				}
			} else {
				s.ProcessOrderUpdates(auditOwnerA, []interface{}{map[string]interface{}{"order": map[string]interface{}{"oid": float64(777)}, "status": "canceled"}})
			}
			s.ProcessUserFills(context.Background(), auditOwnerA, auditFill())
			if triggers.Load() == 0 {
				t.Fatal("delayed partial fill after cancellation received 0 protection orders")
			}
		})
	}
}
func TestAuditCanonicalInjectionReplacesFields(t *testing.T) {
	snapshot := AccountRuntimeSnapshot{HasSnapshot: true, Revision: 4, OrderFresh: true, Orders: []interface{}{map[string]interface{}{"oid": 777, "coin": "xyz:CL"}}}
	raw := []byte(`{"channel":"webData2","data":{"orders":[],"orderRevision":1,"ordersFresh":false}}`)
	var decoded struct {
		Data struct {
			Orders        []interface{}
			OrderRevision int
			OrdersFresh   bool
		}
	}
	out := injectOrdersIntoWebData2(raw, snapshot)
	if err := json.Unmarshal(out, &decoded); err != nil {
		t.Fatal(err)
	}
	if len(decoded.Data.Orders) != 1 || decoded.Data.OrderRevision != 4 || !decoded.Data.OrdersFresh {
		t.Fatalf("decoded canonical data was overwritten: %s", out)
	}
}
func TestAuditBotCapturedOwnerAfterSwitch(t *testing.T) {
	s, m := auditService(t)
	accountcache.Cache(auditOwnerB)
	capturedKey := ""
	m.GetMidPriceFunc = func(string, bool) (float64, error) { return 112, nil }
	m.PlaceBulkOrdersFunc = func(orders []models.OrderRequest) ([]interface{}, error) {
		out := []interface{}{}
		for i, req := range orders {
			capturedKey = req.PrivateKey
			out = append(out, map[string]interface{}{"resting": map[string]interface{}{"oid": float64(700 + i)}})
		}
		return out, nil
	}
	bot := NewBotService(s, m, nil, "")
	bot.candleSnapshotFetcher = func(context.Context, string, string, int64, int64) ([]byte, error) {
		candles := []map[string]interface{}{}
		now := time.Now()
		for i := 0; i < 20; i++ {
			px := 100 + float64(i)
			candles = append(candles, map[string]interface{}{"t": now.Add(-time.Duration(20-i) * 24 * time.Hour).UnixMilli(), "h": px + 2, "l": px - 2, "c": px, "v": 1000 + i*10})
		}
		return json.Marshal(candles)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	session := &botSession{ctx: ctx, cancel: cancel, privateKey: strings.Repeat("1", 64), account: auditOwnerA, strategy: "vwap", coin: "BTC", config: normalizeBotConfig(models.BotConfig{}), startedAt: time.Now()}
	bot.session = session
	if err := bot.runCycle(session); err != nil {
		t.Fatalf("setup cycle: %v", err)
	}
	a, b := s.accountRuntime.GetSnapshot(auditOwnerA), s.accountRuntime.GetSnapshot(auditOwnerB)
	if capturedKey != session.privateKey {
		t.Fatal("setup: wrong signer")
	}
	if len(a.Orders) == 0 || len(b.Orders) > 0 {
		t.Fatalf("bot retained signer A but runtime ownership: A=%d orders, B=%d orders", len(a.Orders), len(b.Orders))
	}
	m.BulkCancelOrdersFunc = func(pk string, cancels []models.CancelEntry, testnet bool) ([]int64, error) {
		if pk != session.privateKey {
			t.Fatal("bot cleanup signer changed")
		}
		var oids []int64
		for _, entry := range cancels {
			oids = append(oids, entry.Oid)
		}
		return oids, nil
	}
	if err := bot.cancelSessionOrders(ctx, session, session.privateKey); err != nil {
		t.Fatal(err)
	}
	if len(s.accountRuntime.GetSnapshot(auditOwnerA).Orders) != 0 || len(s.accountRuntime.GetSnapshot(auditOwnerB).Orders) != 0 {
		t.Fatal("bot cleanup changed another account or left A orders")
	}

}
func TestAuditFillProcessingDoesNotWaitForExchange(t *testing.T) {
	s, m := auditService(t)
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { return auditResting(), nil }
	if _, err := s.PlaceOrder(context.Background(), auditReq()); err != nil {
		t.Fatal(err)
	}
	entered, release, done := make(chan struct{}), make(chan struct{}), make(chan struct{})
	m.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { close(entered); <-release; return nil }
	go func() { s.EnqueueUserFills(auditOwnerA, auditFill()); close(done) }()
	select {
	case <-entered:
	case <-time.After(time.Second):
		t.Fatal("no attach call")
	}
	blocked := false
	select {
	case <-done:
	case <-time.After(30 * time.Millisecond):
		blocked = true
	}
	close(release)
	<-done
	if blocked {
		t.Fatal("fill ingestion remained blocked until exchange protection request completed")
	}
}

func waitAuditTriggers(t *testing.T, count *atomic.Int32, want int32) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for count.Load() < want && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if count.Load() != want {
		t.Fatalf("protection calls=%d want=%d", count.Load(), want)
	}
}

func TestProtectedEntryPersistenceFailurePreventsDispatch(t *testing.T) {
	s, m := auditService(t)
	calls := 0
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { calls++; return auditResting(), nil }
	if err := os.Mkdir(pendingProtectionFile, 0700); err != nil {
		t.Fatal(err)
	}
	req := auditReq()
	result, err := s.PlaceOrder(context.Background(), req)
	if err == nil || result.Accepted || calls != 0 {
		t.Fatalf("persistence failure dispatched entry: result=%v err=%v calls=%d", result, err, calls)
	}
}

func TestPendingProtectionRestoresAndReconcilesLostAcknowledgement(t *testing.T) {
	s, m := auditService(t)
	var calls atomic.Int32
	req := auditReq()
	req.Cloid = "0x1234567890abcdef1234567890abcdef"
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) {
		s.ProcessUserFills(context.Background(), auditOwnerA, auditFill())
		return nil, errors.New("exchange request failed: timeout after commit")
	}
	result, err := s.PlaceOrder(context.Background(), req)
	if err == nil || !result.Ambiguous {
		t.Fatal("setup must be ambiguous")
	}
	data, err := os.ReadFile(pendingProtectionFile)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), req.PrivateKey) {
		t.Fatal("persisted signing key")
	}
	var persisted map[string]map[string]persistedProtection
	if err := json.Unmarshal(data, &persisted); err != nil {
		t.Fatal(err)
	}
	pending := persisted[auditOwnerA][fmt.Sprintf("%d", pendingProtectionID(req.Cloid))]
	if len(pending.PendingFills) != 1 || pending.EntryCloid != req.Cloid {
		t.Fatalf("early fill or intent was not durable: %+v", pending)
	}
	restored := NewOrderService(m, testutil.NewMockPriceCache(), testutil.NewMockMetadataCache(), NewRateLimiter(100, time.Minute), nil, NewAccountRuntime())
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	restored.SetLifecycleContext(ctx)
	identity, _ := signingsession.Activate(req.PrivateKey, auditOwnerA)
	defer signingsession.Clear()
	_ = identity
	m.GetOrderStatusFunc = func(owner, cloid string) (map[string]interface{}, error) {
		if owner != auditOwnerA || cloid != req.Cloid {
			t.Fatal("wrong reconciliation identity")
		}
		return map[string]interface{}{"status": "order", "order": map[string]interface{}{"order": map[string]interface{}{"oid": float64(777)}, "status": "filled"}}, nil
	}
	m.GetFillsFunc = func(string, int64) ([]interface{}, error) { return auditFill(), nil }
	m.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error { calls.Add(1); return nil }
	restored.retryIncompleteProtectionAttachesOnce(ctx)
	waitAuditTriggers(t, &calls, 1)
	restored.ProcessUserFills(ctx, auditOwnerA, auditFill())
	if calls.Load() != 1 {
		t.Fatal("reconciled fill duplicated protection")
	}
	waitAuditProtectionIdle(t, restored)
}

func TestPendingProtectionKeepsAmbiguousUnknownOrder(t *testing.T) {
	s, m := auditService(t)
	req := auditReq()
	req.Cloid = "0x1234567890abcdef1234567890abcdef"
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { return nil, errors.New("exchange request failed") }
	s.PlaceOrder(context.Background(), req)
	s.retryIncompleteProtectionAttachesOnce(context.Background())
	s.protectMu.Lock()
	_, ok := s.protectionByID[auditOwnerA][pendingProtectionID(req.Cloid)]
	s.protectMu.Unlock()
	if !ok {
		t.Fatal("unknown order discarded ambiguous protection intent")
	}
}

func TestProtectionWorkerBoundAndOverflowRetention(t *testing.T) {
	s, m := auditService(t)
	s.protectionQueue = make(chan protectionWork, 1)
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { return auditResting(), nil }
	if _, err := s.PlaceOrder(context.Background(), auditReq()); err != nil {
		t.Fatal(err)
	}
	entered := make(chan struct{}, 8)
	release := make(chan struct{})
	var calls, active, peak atomic.Int32
	m.PlaceTriggerOrderFunc = func(models.TriggerOrderRequest) error {
		n := active.Add(1)
		for old := peak.Load(); n > old; old = peak.Load() {
			if peak.CompareAndSwap(old, n) {
				break
			}
		}
		entered <- struct{}{}
		<-release
		active.Add(-1)
		calls.Add(1)
		return nil
	}
	for i := 0; i < 2; i++ {
		fill := auditFill()[0].(map[string]interface{})
		fill["tid"] = float64(20 + i)
		s.EnqueueUserFills(auditOwnerA, []interface{}{fill})
		select {
		case <-entered:
		case <-time.After(time.Second):
			t.Fatal("worker never dispatched")
		}
	}
	for i := 2; i < 5; i++ {
		fill := auditFill()[0].(map[string]interface{})
		fill["tid"] = float64(20 + i)
		s.EnqueueUserFills(auditOwnerA, []interface{}{fill})
	}
	s.protectMu.Lock()
	units := len(s.protectionByID[auditOwnerA][777].Attaches)
	s.protectMu.Unlock()
	if units != 5 || peak.Load() > 2 {
		t.Fatalf("lost work or unbounded requests: units=%d peak=%d", units, peak.Load())
	}
	close(release)
	s.retryIncompleteProtectionAttachesOnce(context.Background())
	waitAuditTriggers(t, &calls, 5)
}

func TestDeclaredLimitCannotBecomeMarketOrder(t *testing.T) {
	s, m := auditService(t)
	calls := 0
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) { calls++; return auditResting(), nil }
	for _, px := range []float64{0, -1} {
		req := auditReq()
		req.OrderType = "limit"
		req.LimitPx = px
		result, err := s.PlaceOrder(context.Background(), req)
		if err == nil || result.Accepted {
			t.Fatal("invalid declared limit accepted")
		}
	}
	if calls != 0 {
		t.Fatal("invalid declared limit dispatched")
	}
}

func TestProtectionBackfillPaginatesPastUnrelatedFirstPage(t *testing.T) {
	s, m := auditService(t)
	base := time.Now().UnixMilli()
	calls := 0
	s.protectionByID[auditOwnerA] = map[int64]protectionRequest{777: {PrivateKey: auditReq().PrivateKey, Coin: "BTC", IsEntryBuy: true, SlPct: 1, CreatedAt: time.Now(), RecoverFills: true}}
	m.GetFillsFunc = func(owner string, since int64) ([]interface{}, error) {
		calls++
		if calls == 1 {
			var rows []interface{}
			for i := 0; i < 500; i++ {
				rows = append(rows, map[string]interface{}{"oid": float64(999), "tid": float64(5000 + i), "time": float64(base + int64(i)), "coin": "ETH", "px": "100", "sz": "1"})
			}
			return rows, nil
		}
		if since != base+499 {
			t.Errorf("pagination cursor=%d want=%d", since, base+499)
		}
		fill := auditFill()[0].(map[string]interface{})
		fill["time"] = float64(base + 500)
		return []interface{}{fill}, nil
	}
	s.backfillProtectionFills(context.Background())
	s.protectMu.Lock()
	entry := s.protectionByID[auditOwnerA][777]
	s.protectMu.Unlock()
	if calls != 2 || len(entry.Attaches) != 1 || entry.RecoverFills {
		t.Fatalf("backfill tail lost: calls=%d units=%d recovering=%v", calls, len(entry.Attaches), entry.RecoverFills)
	}
}

// Wait for durable completion before t.Chdir restores the process directory;
// observing an exchange callback alone does not mean its persistence is done.
func waitAuditProtectionIdle(t *testing.T, service *OrderService) {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for {
		service.protectMu.Lock()
		idle := len(service.protectionSlots) == 0
		for _, entries := range service.protectionByID {
			for _, entry := range entries {
				for _, unit := range entry.Attaches {
					if !unit.fullyAttached() || unit.TP.Attempting || unit.SL.Attempting {
						idle = false
					}
				}
			}
		}
		service.protectMu.Unlock()
		if idle {
			return
		}
		if time.Now().After(deadline) {
			t.Fatal("protection test worker did not finish durable persistence")
		}
		time.Sleep(time.Millisecond)
	}
}
