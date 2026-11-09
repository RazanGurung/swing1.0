package services

import (
	"context"
	"fmt"
	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/ports/cache"
	"testing"
	"time"

	"hyperliquid-go/internal/services/testutil"
	"hyperliquid-go/pkg/utils"
)

func auditOrder(oid int64, coin string) interface{} {
	return map[string]interface{}{"oid": oid, "coin": coin, "limitPx": "100", "sz": "1"}
}

func TestDelayedRESTSnapshotCannotEraseAcceptedOrder(t *testing.T) {
	r := NewAccountRuntime()
	r.UpdateOrdersFromSnapshot("owner", []interface{}{auditOrder(1, "BTC")}, true)
	read := r.GetSnapshot("owner")
	r.RegisterAcceptedOrders("owner", []interface{}{auditOrder(2, "ETH")})
	latest := r.GetSnapshot("owner")
	got := r.UpdateOrdersFromSnapshotAtRevision("owner", read.Orders, true, read.Revision)
	if len(got.Orders) != 2 || got.Revision != latest.Revision {
		t.Fatalf("late read rewound runtime: %+v", got)
	}
	next := r.UpdateOrdersFromSnapshotAtRevision("owner", []interface{}{}, true, got.Revision)
	if len(next.Orders) != 0 {
		t.Fatalf("a read begun after the update must still reconcile: %+v", next)
	}
}

func TestDelayedBuilderSnapshotFencesOnlyItsOwnDEX(t *testing.T) {
	r := NewAccountRuntime()
	before := r.UpdateOrdersFromSnapshot("owner", []interface{}{auditOrder(1, "xyz:CL"), auditOrder(2, "abc:X")}, true)
	r.RegisterAcceptedOrders("owner", []interface{}{auditOrder(3, "xyz:CL")})
	got, changed := r.ReconcileBuilderDexOrdersIfUnchanged("owner", "xyz", []interface{}{}, before)
	if changed || len(got.Orders) != 3 {
		t.Fatalf("old xyz read erased acceptance: %+v", got)
	}
	got, changed = r.ReconcileBuilderDexOrdersIfUnchanged("owner", "abc", []interface{}{}, before)
	if !changed || len(got.Orders) != 2 {
		t.Fatalf("independent abc read was discarded: %+v", got)
	}
}

func TestIdenticalUpstreamOrdersRestoreFreshness(t *testing.T) {
	r := NewAccountRuntime()
	r.UpdateOrdersFromSnapshot("owner", []interface{}{auditOrder(1, "BTC")}, true)
	stale := r.MarkOrdersStale("owner")
	got := r.UpdateOrdersFromUpstreamSnapshot("owner", stale.Orders, true)
	if !got.OrderFresh || got.Revision <= stale.Revision {
		t.Fatalf("fresh stream left stale flag pinned: %+v", got)
	}
	same := r.UpdateOrdersFromUpstreamSnapshot("owner", got.Orders, true)
	if same.Revision != got.Revision {
		t.Fatalf("identical fresh ticks churn revisions")
	}
}

func TestPreviewUsesIntegerLotMetadataAndAllBuilderDEXes(t *testing.T) {
	meta := testutil.NewMockMetadataCache()
	meta.SetDecimals("abc:X", 0)
	meta.SetMaxLeverage("abc:X", 10)
	svc := NewAccountService(testutil.NewMockExchange(), meta, nil)
	got, err := svc.OrderPreview(context.Background(), "", "abc:X", true, 250, 100, 5, 1000, 800)
	if err != nil {
		t.Fatal(err)
	}
	if got["positionSize"] != float64(2) || got["initialMargin"] != float64(40) {
		t.Fatalf("preview did not floor integer lots: %+v", got)
	}
	want := utils.LiquidationPriceIsolatedAtEntry(100, 5, 10, true)
	if got["liquidationPx"] != want {
		t.Fatalf("builder preview used cross-margin math: got %v want %v", got["liquidationPx"], want)
	}
	if cachedSizeDecimals(meta, "UNKNOWN", 3) != 3 {
		t.Fatal("missing metadata lost its fallback")
	}
}

func TestJevPreservesSmallPricePrecisionWithIntegerLots(t *testing.T) {
	meta := testutil.NewMockMetadataCache()
	meta.SetDecimals("abc:X", 0)
	svc := &JevService{metadataCache: meta}
	if got := svc.normalizePrice("abc:X", 0.012345); got != 0.012345 {
		t.Fatalf("zero decimals metadata was ignored: %v", got)
	}
}

func TestPreviewKnownZeroCollateralDoesNotFanOut(t *testing.T) {
	exch := testutil.NewMockExchange()
	exch.GetAccountFunc = func(string) (map[string]interface{}, error) {
		t.Fatal("known zero collateral must not trigger account reads")
		return nil, nil
	}
	service := NewAccountService(exch, nil, nil)
	preview, err := service.OrderPreview(context.Background(), "owner", "BTC", true, 100, 10, 2, 0, 0, true)
	if err != nil || preview["advisory"] != true || preview["liquidationSource"] != "estimate" || preview["availableAfter"] != float64(0) {
		t.Fatalf("unexpected advisory: %+v %v", preview, err)
	}
}

func TestAccountBurstCacheSharesNormalizedOwner(t *testing.T) {
	c := NewCachedAccountService(time.Minute)
	c.Set(" 0xAbCd ", gin.H{"state": map[string]interface{}{"balance": 1}})
	if _, ok := c.GetFresh("0xabcd", time.Minute); !ok {
		t.Fatal("normalized fresh read missed")
	}
	if _, ok := c.Get("0xABCD"); !ok {
		t.Fatal("normalized stale read missed")
	}
	if _, ok := c.GetLastKnown(" 0xabcd "); !ok {
		t.Fatal("normalized fallback missed")
	}
	if len(c.byAddr) != 1 {
		t.Fatal("case variants duplicated owners")
	}
}

func TestJevPriceUsesCurrentBookAndRejectsUnagedFallback(t *testing.T) {
	prices := testutil.NewMockPriceCache()
	exch := testutil.NewMockExchange()
	calls := 0
	exch.GetMidPriceFunc = func(string, bool) (float64, error) { calls++; return 150, nil }
	s := &JevService{exchange: exch, priceCache: prices}
	prices.Set("BTC", cache.PriceCacheEntry{Buy: 999, Sell: 999, Time: time.Now().Add(-time.Hour)})
	if got := s.resolveAnalysisMid(context.Background(), "BTC", 100, 102); got != 101 || calls != 0 {
		t.Fatalf("book lost to stale cache: %v calls=%d", got, calls)
	}
	if got := s.resolveAnalysisMid(context.Background(), "BTC", 102, 100); got != 150 || calls != 1 {
		t.Fatalf("crossed book/stale cache accepted: %v", got)
	}
	prices.Set("BTC", cache.PriceCacheEntry{Buy: 120, Sell: 122, Time: time.Now()})
	if got := s.resolveAnalysisMid(context.Background(), "BTC", 0, 0); got != 121 || calls != 1 {
		t.Fatalf("fresh cache fallback failed: %v", got)
	}
	prices.Set("BTC", cache.PriceCacheEntry{Buy: 777, Sell: 777})
	if got := s.resolveAnalysisMid(context.Background(), "BTC", 0, 0); got != 150 {
		t.Fatalf("unaged cache accepted: %v", got)
	}
}

func TestRuntimePrunesIdleEmptyOwnersWithoutLosingLiveOrders(t *testing.T) {
	r := NewAccountRuntime()
	old := r.UpdateOrdersFromSnapshot("idle", []interface{}{}, true)
	r.UpdateOrdersFromSnapshot("active", []interface{}{auditOrder(1, "BTC")}, true)
	r.accounts["idle"].lastUsed = time.Now().Add(-time.Hour)
	r.accounts["active"].lastUsed = time.Now().Add(-time.Hour)
	for i := 0; i < 300; i++ {
		key := fmt.Sprintf("empty-%d", i)
		r.UpdateOrdersFromSnapshot(key, []interface{}{}, true)
		r.accounts[key].lastUsed = time.Now().Add(-3 * time.Minute)
	}
	if _, exists := r.accounts["idle"]; exists {
		t.Fatal("idle owner retained")
	}
	if len(r.GetSnapshot("active").Orders) != 1 || len(r.accounts) > 256 {
		t.Fatal("pruning lost live orders or exceeded safe idle bound")
	}
	next := r.UpdateOrdersFromSnapshot("idle", []interface{}{}, true)
	if next.Revision <= old.Revision {
		t.Fatal("eviction/revisit rewound revision")
	}
}

func TestAccountBurstCacheCannotRewindNewerSourceSnapshot(t *testing.T) {
	c := NewCachedAccountService(time.Minute)
	c.Set("owner", gin.H{"state": map[string]interface{}{"accountSnapshotAt": int64(200), "balance": 2}})
	c.Set("OWNER", gin.H{"state": map[string]interface{}{"accountSnapshotAt": int64(100), "balance": 1}})
	got, ok := c.GetFresh("owner", time.Minute)
	if !ok || got["state"].(map[string]interface{})["balance"] != 2 {
		t.Fatalf("cache rewound: %+v", got)
	}
}
