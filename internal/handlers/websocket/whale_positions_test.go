package websocket

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

const testWhaleAddress = "0x1111111111111111111111111111111111111111"

func positionTestTracker(before, after float64) (*whalePositionTracker, int64) {
	now := time.Now().UnixMilli()
	p := newWhalePositionTracker()
	p.quotes["BTC"] = whalePositionQuote{100_000, now}
	p.wallets[":"+testWhaleAddress] = &trackedWhaleWallet{address: testWhaleAddress, coins: map[string]int64{"BTC": now}, lastSeen: now,
		history: []positionObservation{{now - 60_000, map[string]float64{"BTC": before}}, {now, map[string]float64{"BTC": after}}}}
	return p, now
}

func TestWhalePositionChangesSeparateAddReduceCloseAndFlip(t *testing.T) {
	cases := []struct {
		name                                                      string
		before, after, longAdd, shortAdd, longReduce, shortReduce float64
		direction                                                 string
	}{
		{"long addition", 1, 3, 200_000, 0, 0, 0, "long"},
		{"short addition", -1, -3, 0, 200_000, 0, 0, "short"},
		{"short covering", -3, -1, 0, 0, 0, 200_000, "none"},
		{"long selling", 3, 1, 0, 0, 200_000, 0, "none"},
		{"long close", 3, 0, 0, 0, 300_000, 0, "none"},
		{"short close", -3, 0, 0, 0, 0, 300_000, "none"},
		{"new long", 0, 2, 200_000, 0, 0, 0, "long"},
		{"flip long to short", 2, -3, 0, 300_000, 200_000, 0, "short"},
		{"flip short to long", -2, 3, 300_000, 0, 0, 200_000, "long"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p, now := positionTestTracker(tc.before, tc.after)
			got := p.snapshot("BTC", now)
			if got["status"] != "ready" || got["direction"] != tc.direction || got["longAddedUsd"] != tc.longAdd || got["shortAddedUsd"] != tc.shortAdd || got["longReducedUsd"] != tc.longReduce || got["shortReducedUsd"] != tc.shortReduce {
				t.Fatalf("wrong position decomposition: %v", got)
			}
		})
	}
}

func TestWhalePositionGrowthExcludesPriceRevaluationAndCancelledAdds(t *testing.T) {
	p, now := positionTestTracker(2, 2)
	p.quotes["BTC"] = whalePositionQuote{150_000, now}
	if got := p.snapshot("BTC", now); got["longAddedUsd"] != 0.0 || got["direction"] != "none" {
		t.Fatalf("revaluation became growth: %v", got)
	}
	w := p.wallets[":"+testWhaleAddress]
	w.history = []positionObservation{{now - 120_000, map[string]float64{"BTC": 2}}, {now - 60_000, map[string]float64{"BTC": 4}}, {now, map[string]float64{"BTC": 2}}}
	if got := p.snapshot("BTC", now); got["longAddedUsd"] != 0.0 {
		t.Fatalf("interim addition survived reversal: %v", got)
	}
}

func TestWhalePositionSignedQuantityConservationAcross441Cases(t *testing.T) {
	for before := -10; before <= 10; before++ {
		for after := -10; after <= 10; after++ {
			p, now := positionTestTracker(float64(before), float64(after))
			got := p.snapshot("BTC", now)
			signedChange := got["longAddedUsd"].(float64) - got["longReducedUsd"].(float64) - got["shortAddedUsd"].(float64) + got["shortReducedUsd"].(float64)
			if signedChange != float64(after-before)*100_000 {
				t.Fatalf("lost quantity before=%d after=%d snapshot=%v", before, after, got)
			}
			if _, err := json.Marshal(got); err != nil {
				t.Fatal(err)
			}
		}
	}
}

func TestWhalePositionUnknownStaleFailureAndGapNeverClaimGrowth(t *testing.T) {
	p, now := positionTestTracker(1, 3)
	w := p.wallets[":"+testWhaleAddress]
	w.failed = true
	if got := p.snapshot("BTC", now); got["verifiedWallets"] != 0 || got["longAddedUsd"] != 0.0 || got["status"] != "unavailable" {
		t.Fatalf("failure reused evidence: %v", got)
	}
	w.failed = false
	if got := p.snapshot("BTC", now+91_000); got["verifiedWallets"] != 0 || got["status"] != "stale" {
		t.Fatalf("stale evidence: %v", got)
	}
	p.applyObservationLocked(w, positionObservation{now + 400_000, map[string]float64{"BTC": 5}})
	if len(w.history) != 1 {
		t.Fatal("long outage must reset baseline")
	}
	w.lastSeen = now + 400_000
	w.coins["BTC"] = w.lastSeen
	p.quotes["BTC"] = whalePositionQuote{100_000, w.lastSeen}
	if got := p.snapshot("BTC", w.lastSeen); got["status"] != "warming" || got["direction"] != "none" {
		t.Fatalf("single observation claimed growth: %v", got)
	}
}

func TestDecodeWhalePositionsRejectsMalformedAndAcceptsCompleteEmpty(t *testing.T) {
	now := time.Now().UnixMilli()
	for _, rows := range []string{`null`, `{}`, `[{"position":{"coin":"BTC","szi":"NaN"}}]`, `[{"position":{"coin":"BTC"}}]`, `[{"position":{"coin":"xyz:CL","szi":"1"}}]`, `[{"position":{"coin":"BTC","szi":"1"}},{"position":{"coin":"BTC","szi":"2"}}]`} {
		if _, err := decodeWhalePositions([]byte(fmt.Sprintf(`{"time":%d,"assetPositions":%s}`, now, rows)), "", now); err == nil {
			t.Fatalf("accepted %s", rows)
		}
	}
	for _, body := range []string{`{}`, `{"assetPositions":[]}`, fmt.Sprintf(`{"time":%d,"assetPositions":[]}`, now-91_000), fmt.Sprintf(`{"time":%d,"assetPositions":[]}`, now+6000)} {
		if _, err := decodeWhalePositions([]byte(body), "", now); err == nil {
			t.Fatalf("accepted invalid state %s", body)
		}
	}
	if observation, err := decodeWhalePositions([]byte(fmt.Sprintf(`{"time":%d,"assetPositions":[]}`, now)), "", now); err != nil || len(observation.sizes) != 0 {
		t.Fatalf("valid flat account failed %v", err)
	}
	if observation, err := decodeWhalePositions([]byte(fmt.Sprintf(`{"time":%d,"assetPositions":[{"position":{"coin":"xyz:CL","szi":"-5"}}]}`, now)), "xyz", now); err != nil || observation.sizes["xyz:CL"] != -5 {
		t.Fatalf("HIP-3 failed %v", err)
	}
}

func whalePrint(coin, address string, now int64) []interface{} {
	return []interface{}{map[string]interface{}{"coin": coin, "px": "100000", "sz": "1", "time": float64(now), "users": []interface{}{address, testWhaleAddress}}}
}

func TestWhalePositionObservationIsBoundedFreshAndDoesNotInventWallets(t *testing.T) {
	p := newWhalePositionTracker()
	now := time.Now().UnixMilli()
	for i := 2; i < 80; i++ {
		p.observe("BTC", whalePrint("BTC", fmt.Sprintf("0x%040x", i), now), now)
	}
	if len(p.wallets) != whalePositionWalletCap {
		t.Fatalf("wallet cap %d", len(p.wallets))
	}
	p.observe("@1", whalePrint("@1", testWhaleAddress, now), now)
	p.observe("cash:BTC", whalePrint("cash:BTC", testWhaleAddress, now), now)
	p.observe("SOL", whalePrint("SOL", "0xbad", now-100_000), now)
	if _, exists := p.quotes["SOL"]; exists {
		t.Fatal("stale print accepted")
	}
	if len(p.wallets) != whalePositionWalletCap {
		t.Fatal("invalid coins changed discovery")
	}
	q := newWhalePositionTracker()
	trades := whalePrint("BTC", testWhaleAddress, now)
	delete(trades[0].(map[string]interface{}), "users")
	q.observe("BTC", trades, now)
	if len(q.wallets) != 0 {
		t.Fatal("anonymous trade invented position identity")
	}
	p.snapshot("BTC", now+whalePositionWindow.Milliseconds()+1)
	if len(p.wallets) != 0 || len(p.quotes) != 0 {
		t.Fatal("expired cohort not pruned")
	}
}

func TestWhalePositionPollingIsReadOnlyDexScopedAndBacksOff(t *testing.T) {
	p, now := positionTestTracker(1, 2)
	w := p.wallets[":"+testWhaleAddress]
	w.history = nil
	requests := 0
	server := httptest.NewServer(http.HandlerFunc(func(response http.ResponseWriter, request *http.Request) {
		requests++
		var body map[string]string
		json.NewDecoder(request.Body).Decode(&body)
		if request.Method != "POST" || body["type"] != "clearinghouseState" || body["user"] != testWhaleAddress || body["dex"] != "" {
			t.Errorf("unexpected request %v", body)
		}
		if requests == 1 {
			fmt.Fprintf(response, `{"time":%d,"assetPositions":[{"position":{"coin":"BTC","szi":"2"}}]}`, time.Now().UnixMilli())
			return
		}
		response.Header().Set("Retry-After", "120")
		response.WriteHeader(429)
	}))
	defer server.Close()
	p.url = server.URL
	p.client = server.Client()
	p.pollOnce(context.Background(), now)
	if len(w.history) != 1 {
		t.Fatal("baseline not recorded")
	}
	p.pollOnce(context.Background(), now+1000)
	if requests != 1 {
		t.Fatal("per-wallet refresh limit ignored")
	}
	p.pollOnce(context.Background(), now+60_001)
	p.pollOnce(context.Background(), now+61_000)
	if requests != 2 || !w.failed || p.backoffUntil < now+120_000 {
		t.Fatal("429 did not suppress further polling")
	}
}

func TestWhalePositionSnapshotConcurrencyAndCancelledWorker(t *testing.T) {
	p := newWhalePositionTracker()
	now := time.Now().UnixMilli()
	var wg sync.WaitGroup
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for n := 0; n < 100; n++ {
				p.observe("BTC", whalePrint("BTC", testWhaleAddress, now), now)
				p.snapshot("BTC", now)
			}
		}()
	}
	wg.Wait()
	ctx, cancel := context.WithCancel(context.Background())
	stop := make(chan struct{})
	p.start(ctx, stop)
	p.start(ctx, stop)
	cancel()
	select {
	case <-p.done:
	case <-time.After(time.Second):
		t.Fatal("worker did not cancel")
	}
}

func TestWhalePositionFlowAnnotationCarriesEvidenceWithoutNetwork(t *testing.T) {
	m := NewWebSocketManager(nil)
	armFlow(m, "BTC")
	now := time.Now().UnixMilli()
	message := map[string]interface{}{"channel": "trades", "data": whalePrint("BTC", testWhaleAddress, now)}
	raw, _ := json.Marshal(message)
	annotated := m.annotateTradesMessage(message, raw)
	if !strings.Contains(string(annotated), `"whalePositionGrowth"`) || !strings.Contains(string(annotated), `"status":"warming"`) {
		t.Fatalf("position metadata missing: %s", annotated)
	}
	if len(m.whalePositions.wallets) != 1 {
		t.Fatal("self-match duplicate must not create duplicate wallets")
	}
}

func auditAddPositionWallet(p *whalePositionTracker, now int64, id int, before, after float64) {
	address := fmt.Sprintf("0x%040x", id)
	p.wallets[":"+address] = &trackedWhaleWallet{address: address, coins: map[string]int64{"BTC": now}, lastSeen: now,
		history: []positionObservation{{now - 60_000, map[string]float64{"BTC": before}}, {now, map[string]float64{"BTC": after}}}}
}

func TestWhalePositionAuditOffsettingReductionsSuppressDirectionalGrowth(t *testing.T) {
	for _, reduction := range []float64{1, 10} {
		p, now := positionTestTracker(1, 2)
		auditAddPositionWallet(p, now, 2, 20, 20-reduction)
		if got := p.snapshot("BTC", now); got["direction"] != "none" {
			t.Fatalf("offsetting reductions falsely claimed long growth: %v", got)
		}
	}
	p, now := positionTestTracker(1, 2)
	auditAddPositionWallet(p, now, 2, 3, 2.51)
	auditAddPositionWallet(p, now, 3, 3, 2.51)
	got := p.snapshot("BTC", now)
	if got["direction"] != "none" || got["longReducedUsd"] != 0.0 || math.Abs(got["longNetUsd"].(float64)-2000) > 1e-7 {
		t.Fatalf("small reductions inflated net growth: %v", got)
	}
}

func TestWhalePositionAuditTwoWalletNetConservationAcross81Cases(t *testing.T) {
	for b1 := -1; b1 <= 1; b1++ {
		for a1 := -1; a1 <= 1; a1++ {
			for b2 := -1; b2 <= 1; b2++ {
				for a2 := -1; a2 <= 1; a2++ {
					p, now := positionTestTracker(float64(b1), float64(a1))
					auditAddPositionWallet(p, now, 2, float64(b2), float64(a2))
					got := p.snapshot("BTC", now)
					longNet, shortNet := got["longNetUsd"].(float64), got["shortNetUsd"].(float64)
					if longNet-shortNet != float64(a1-b1+a2-b2)*100000 {
						t.Fatalf("net quantity lost: %v", got)
					}
					if got["direction"] == "long" && longNet <= 0 || got["direction"] == "short" && shortNet <= 0 {
						t.Fatalf("contraction became growth: %v", got)
					}
					if _, err := json.Marshal(got); err != nil {
						t.Fatal(err)
					}
				}
			}
		}
	}
}

func TestWhalePositionAuditReplayDoesNotRollBackParticipantAge(t *testing.T) {
	p := newWhalePositionTracker()
	now := time.Now().UnixMilli()
	p.observe("BTC", whalePrint("BTC", testWhaleAddress, now), now)
	p.observe("BTC", whalePrint("BTC", testWhaleAddress, now-80_000), now)
	w := p.wallets[":"+testWhaleAddress]
	if w.lastSeen != now || w.coins["BTC"] != now {
		t.Fatal("replay rolled back discovery freshness")
	}
	q := newWhalePositionTracker()
	trades := whalePrint("BTC", testWhaleAddress, now)
	trades[0].(map[string]interface{})["s"] = "SOL"
	q.observe("BTC", trades, now)
	if len(q.wallets) != 0 || len(q.quotes) != 0 {
		t.Fatal("conflicting asset identity accepted")
	}
}

func TestWhalePositionAuditRetryAfterHTTPDateIsHonored(t *testing.T) {
	p, now := positionTestTracker(1, 2)
	server := httptest.NewServer(http.HandlerFunc(func(response http.ResponseWriter, request *http.Request) {
		response.Header().Set("Retry-After", time.Now().Add(120*time.Second).UTC().Format(http.TimeFormat))
		response.WriteHeader(http.StatusTooManyRequests)
	}))
	defer server.Close()
	p.url, p.client = server.URL, server.Client()
	p.pollOnce(context.Background(), now)
	if p.backoffUntil < now+119_000 || p.backoffUntil > now+121_000 {
		t.Fatalf("date backoff ignored: %d", p.backoffUntil-now)
	}
}

func TestWhalePositionAuditStopCancelsInFlightRead(t *testing.T) {
	p, _ := positionTestTracker(1, 2)
	started := make(chan struct{})
	server := httptest.NewServer(http.HandlerFunc(func(response http.ResponseWriter, request *http.Request) {
		io.Copy(io.Discard, request.Body)
		request.Body.Close()
		close(started)
		<-request.Context().Done()
	}))
	defer server.Close()
	p.url, p.client = server.URL, server.Client()
	stop := make(chan struct{})
	p.start(context.Background(), stop)
	select {
	case <-started:
	case <-time.After(4 * time.Second):
		t.Fatal("worker did not start poll")
	}
	close(stop)
	select {
	case <-p.done:
	case <-time.After(time.Second):
		t.Fatal("shutdown retained an in-flight read")
	}
}

func TestWhalePositionAuditWalletPollingFairnessAtCap(t *testing.T) {
	p := newWhalePositionTracker()
	now := time.Now().UnixMilli()
	for i := 1; i <= whalePositionWalletCap; i++ {
		auditAddPositionWallet(p, now, i, 1, 2)
	}
	seen := map[string]int{}
	server := httptest.NewServer(http.HandlerFunc(func(response http.ResponseWriter, request *http.Request) {
		var body map[string]string
		json.NewDecoder(request.Body).Decode(&body)
		seen[body["user"]]++
		fmt.Fprintf(response, `{"time":%d,"assetPositions":[]}`, time.Now().UnixMilli())
	}))
	defer server.Close()
	p.url, p.client = server.URL, server.Client()
	for i := 0; i < 48; i++ {
		p.pollOnce(context.Background(), now+int64(i)*whalePositionPoll.Milliseconds())
	}
	if len(seen) != whalePositionWalletCap {
		t.Fatalf("starved wallet sample: %d", len(seen))
	}
	for address, count := range seen {
		if count != 2 {
			t.Fatalf("unfair polls %s: %d", address, count)
		}
	}
}

func BenchmarkWhalePositionCappedTradeAnnotation(b *testing.B) {
	p := newWhalePositionTracker()
	now := time.Now().UnixMilli()
	for id := 1; id <= whalePositionWalletCap; id++ {
		auditAddPositionWallet(p, now, id, 1, 2)
		wallet := p.wallets[":"+fmt.Sprintf("0x%040x", id)]
		for coin := 1; coin < whalePositionCoinCap; coin++ {
			wallet.coins[fmt.Sprintf("C%d", coin)] = now
		}
	}
	for coin := 1; coin < whalePositionCoinCap; coin++ {
		p.quotes[fmt.Sprintf("C%d", coin)] = whalePositionQuote{1, now}
	}
	trades := whalePrint("BTC", fmt.Sprintf("0x%040x", 1), now)
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		p.observe("BTC", trades, now)
		if _, err := json.Marshal(p.snapshot("BTC", now)); err != nil {
			b.Fatal(err)
		}
	}
}
