package websocket

import (
	"encoding/json"
	"fmt"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestWhaleSampleExposureDuringWarmupAndFailure(t *testing.T) {
	p, now := positionTestTracker(3, 3)
	wallet := p.wallets[":"+testWhaleAddress]
	wallet.history = wallet.history[1:]
	got := p.snapshotWithSample("BTC", now)
	sample := got["sample"].(map[string]interface{})
	if got["verifiedWallets"] != 0 || sample["exposureWallets"] != 1 || sample["longExposureUsd"] != 300_000.0 {
		t.Fatalf("fresh current exposure should survive comparison warmup: %v", got)
	}
	if len(sample["events"].([]whalePositionEvent)) != 0 {
		t.Fatal("first observation invented an open")
	}
	wallet.failed = true
	sample = p.snapshotWithSample("BTC", now)["sample"].(map[string]interface{})
	if sample["exposureWallets"] != 0 || sample["longExposureUsd"] != 0.0 {
		t.Fatal("failed state retained exposure")
	}
	wallet.failed = false
	if p.snapshotWithSample("BTC", now+91_000)["sample"].(map[string]interface{})["exposureWallets"] != 0 {
		t.Fatal("stale quote/state retained exposure")
	}
}

func TestWhaleSampleBreadthConcentrationAndComparisonPeriods(t *testing.T) {
	p, now := positionTestTracker(1, 3)
	auditAddPositionWallet(p, now, 2, 1, 0)
	auditAddPositionWallet(p, now, 3, 0, 3)
	auditAddPositionWallet(p, now, 4, -1, -2)
	wallet := p.wallets[fmt.Sprintf(":0x%040x", 3)]
	wallet.history[0].timeMs = now - 120_000
	sample := p.snapshotWithSample("BTC", now)["sample"].(map[string]interface{})
	for key, want := range map[string]interface{}{"exposureWallets": 4, "comparisonWallets": 4, "longExposureUsd": 600_000.0,
		"shortExposureUsd": 200_000.0, "longReducingWallets": 1, "openedWallets": 1, "closedWallets": 1,
		"longLargestShare": 0.6, "shortLargestShare": 1.0, "longNetExLargestUsd": 100_000.0,
		"minSpanMs": int64(60_000), "maxSpanMs": int64(120_000)} {
		if sample[key] != want {
			t.Fatalf("%s got %v want %v", key, sample[key], want)
		}
	}
	if len(sample["wallets"].([]whaleSampleWallet)) != 4 {
		t.Fatal("full admitted sample missing")
	}
	// Removing a large contributor must preserve other wallets' small reductions.
	wallet.history[1].sizes["BTC"] = 0
	sample = p.snapshotWithSample("BTC", now)["sample"].(map[string]interface{})
	if sample["longNetExLargestUsd"] != -100_000.0 || sample["longLargestShare"] != 1.0 {
		t.Fatal("net denominator or offset reduction corrupted concentration")
	}
}

func TestWhaleEventsKeepReversalsDeduplicateAndResetGaps(t *testing.T) {
	p, now := positionTestTracker(1, 1)
	wallet := p.wallets[":"+testWhaleAddress]
	wallet.history = []positionObservation{{now - 120_000, map[string]float64{"BTC": 1}}}
	p.quotes["BTC"] = whalePositionQuote{100_000, now - 60_000}
	add := positionObservation{now - 60_000, map[string]float64{"BTC": 3}}
	p.applyObservationLocked(wallet, add)
	p.applyObservationLocked(wallet, add)
	p.quotes["BTC"] = whalePositionQuote{100_000, now}
	p.applyObservationLocked(wallet, positionObservation{now, map[string]float64{"BTC": 1}})
	got := p.snapshotWithSample("BTC", now)
	events := got["sample"].(map[string]interface{})["events"].([]whalePositionEvent)
	if got["longNetUsd"] != 0.0 || len(events) != 2 || events[0].Kind != "reduce-long" || events[1].Kind != "add-long" {
		t.Fatalf("round trip lost or replayed: %v events %v", got, events)
	}
	p.quotes["BTC"] = whalePositionQuote{100_000, now + 240_000}
	p.applyObservationLocked(wallet, positionObservation{now + 240_000, map[string]float64{"BTC": -3}})
	if len(p.events) != 2 {
		t.Fatal("outage invented a flip")
	}
	if len(p.snapshotWithSample("BTC", now+601_000)["sample"].(map[string]interface{})["events"].([]whalePositionEvent)) != 0 {
		t.Fatal("expired events retained")
	}
}

func TestWhaleEventKindsAndBounds(t *testing.T) {
	for _, tc := range []struct {
		before, after float64
		kind          string
	}{
		{0, 2, "open-long"}, {0, -2, "open-short"}, {2, 0, "close-long"}, {-2, 0, "close-short"},
		{2, -2, "flip-long-short"}, {-2, 2, "flip-short-long"}, {2, 3, "add-long"}, {-2, -3, "add-short"},
		{3, 2, "reduce-long"}, {-3, -2, "reduce-short"}, {2, 2, ""},
	} {
		if positionChangeKind(tc.before, tc.after) != tc.kind {
			t.Fatalf("bad kind: %v", tc)
		}
	}
	p, now := positionTestTracker(1, 1)
	wallet := p.wallets[":"+testWhaleAddress]
	for i := 0; i < 140; i++ {
		stamp := now + int64(i+1)*60_000
		p.quotes["BTC"] = whalePositionQuote{100_000, stamp}
		p.applyObservationLocked(wallet, positionObservation{stamp, map[string]float64{"BTC": float64(i%2 + 1)}})
	}
	if len(p.events) > whalePositionEventCap {
		t.Fatal("unbounded event retention")
	}
	if len(p.snapshotWithSample("BTC", now+140*60_000)["sample"].(map[string]interface{})["events"].([]whalePositionEvent)) > whalePositionCoinEventCap {
		t.Fatal("unbounded coin payload")
	}
}

func TestWhaleIndependentPublishRoutesWithoutTradeAndAdvancesRevision(t *testing.T) {
	m := NewWebSocketManager(nil)
	p, now := positionTestTracker(1, 3)
	m.whalePositions = p
	m.MarketTradeRefs["BTC"] = 1
	client := func(kind streamKind, coin string) *streamClient {
		return &streamClient{kind: kind, conn: &websocket.Conn{}, sendCh: make(chan []byte, 4), doneCh: make(chan struct{}),
			market: marketSubscriptionState{TradeCoins: map[string]bool{coin: true}}}
	}
	wanted, other, trading := client(marketStream, "BTC"), client(marketStream, "ETH"), client(tradingStream, "BTC")
	for _, c := range []*streamClient{wanted, other, trading} {
		m.streamClients[c] = true
	}
	m.broadcastWhalePositions()
	if len(wanted.sendCh) != 1 || len(other.sendCh) != 0 || len(trading.sendCh) != 0 {
		t.Fatal("wallet routing violated subscription lane")
	}
	var first, second struct {
		Channel string
		Data    struct {
			Revision uint64
			Sample   json.RawMessage
		}
	}
	if err := json.Unmarshal(<-wanted.sendCh, &first); err != nil {
		t.Fatal(err)
	}
	m.broadcastWhalePositions()
	if err := json.Unmarshal(<-wanted.sendCh, &second); err != nil {
		t.Fatal(err)
	}
	if first.Channel != "whalePositions" || first.Data.Revision >= second.Data.Revision || len(first.Data.Sample) == 0 {
		t.Fatal("independent view/revision missing")
	}
	if _, full := p.snapshot("BTC", now)["sample"]; full {
		t.Fatal("full sample bloated compact trade annotation")
	}
}

func BenchmarkWhaleFullSample(b *testing.B) {
	p, now := positionTestTracker(1, 3)
	for i := 2; i <= 24; i++ {
		auditAddPositionWallet(p, now, i, -1, 2)
	}
	b.ReportAllocs()
	for b.Loop() {
		_, _ = json.Marshal(p.snapshotWithSample("BTC", time.Now().UnixMilli()))
	}
}
