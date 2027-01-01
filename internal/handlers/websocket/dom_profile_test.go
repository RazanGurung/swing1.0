package websocket

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/infrastructure/domprofile"
)

func profileManager(t *testing.T) (*WebSocketManager, *domprofile.Store) {
	t.Helper()
	store, err := domprofile.New(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	m := NewWebSocketManager(nil)
	m.SetDOMProfiles(store)
	return m, store
}
func TestProfileLeaseSurvivesBrowserCloseWithoutBookOrCandleOwnership(t *testing.T) {
	m, s := profileManager(t)
	client := &streamClient{id: "one", kind: marketStream, marketSessionID: "session"}
	m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 1, profileCoins: []string{"BTC", "ETH"}})
	if m.MarketTradeRefs["BTC"] != 2 || m.MarketBookRefs["BTC"] != 1 {
		t.Fatal("collector did not share existing trade feed")
	}
	s.SetConnected(true, time.Now().UnixMilli())
	s.MarkReady("BTC", time.Now().UnixMilli())
	m.clearClientMarketSubscriptions(client)
	if m.MarketTradeRefs["BTC"] != 1 || len(m.MarketBookRefs) != 0 || len(m.MarketCandleRefs) != 0 {
		t.Fatal("collector released with browser or retained book/candles")
	}
	if p, err := s.Snapshot("BTC", time.Now().UnixMilli()); err != nil || p.Status != "LIVE" {
		t.Fatal(err, p)
	}
}
func TestProfileCollectionSwitchAndStaleIntent(t *testing.T) {
	m, s := profileManager(t)
	client := &streamClient{id: "one", kind: marketStream, marketSessionID: "session"}
	m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 1, profileCoins: []string{"BTC", "ETH"}})
	m.applyClientMarketSubscriptionsLocked(client, "SOL", "1m", []string{"BTC", "SOL"}, nil, marketIntent{sessionID: "session", generation: 2, profileCoins: []string{"SOL"}})
	if len(s.Desired()) != 1 || s.Desired()[0] != "SOL" || m.profileLeases["BTC"] || m.MarketTradeRefs["BTC"] != 1 {
		t.Fatal("paused coin lease remained or browser ref changed")
	}
	result := m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 1, profileCoins: []string{"BTC", "ETH"}})
	if !result.Conflict || s.Desired()[0] != "SOL" {
		t.Fatal("stale browser intent changed collection")
	}
}
func TestProfileIngressCountsOnceBeforeFanoutAndFlowIdentityIncludesTime(t *testing.T) {
	m, s := profileManager(t)
	now := time.Now().UnixMilli()
	_ = s.SetDesired([]string{"BTC"}, now-100)
	s.SetConnected(true, now-100)
	s.MarkReady("BTC", now-100)
	m.armCoinFlow("BTC")
	frame := map[string]interface{}{"channel": "trades", "data": []interface{}{
		map[string]interface{}{"coin": "BTC", "time": float64(now - 2), "tid": float64(7), "px": "100", "sz": "2", "side": "B"},
		map[string]interface{}{"coin": "BTC", "time": float64(now - 1), "tid": float64(7), "px": "100", "sz": "3", "side": "A"},
	}}
	raw, _ := json.Marshal(frame)
	annotated := m.annotateTradesMessage(frame, raw)
	var envelope map[string]interface{}
	if json.Unmarshal(annotated, &envelope) != nil || envelope["_profile"] == nil {
		t.Fatal("no authoritative profile annotation")
	}
	m.annotateTradesMessage(frame, raw)
	p, err := s.Snapshot("BTC", now)
	if err != nil || p.Count != 2 || p.Buy != 2 || p.Sell != 3 {
		t.Fatal(err, p)
	}
	if flow := m.flowSnapshot("BTC"); flow.sampleCount != 2 {
		t.Fatal("flow lost same-tid different-time trade", flow)
	}
}
func TestProfileHTTPConditionalReadResetAndMissing(t *testing.T) {
	gin.SetMode(gin.TestMode)
	m, s := profileManager(t)
	now := time.Now().UnixMilli()
	_ = s.SetDesired([]string{"BTC"}, now)
	s.SetConnected(true, now)
	s.MarkReady("BTC", now)
	p, _ := s.Snapshot("BTC", now)
	router := gin.New()
	router.GET("/api/dom-profile", m.DOMProfileHandler)
	router.POST("/api/dom-profile/reset", m.DOMProfileResetHandler)
	w := httptest.NewRecorder()
	router.ServeHTTP(w, httptest.NewRequest("GET", "/api/dom-profile?coin=BTC&profileId="+p.ID+"&revision=2", nil))
	var snapshot domprofile.Snapshot
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &snapshot) != nil || snapshot.Full {
		t.Fatal(w.Code, w.Body.String())
	}
	body, _ := json.Marshal(map[string]string{"coin": "BTC", "profileId": p.ID})
	w = httptest.NewRecorder()
	req := httptest.NewRequest("POST", "/api/dom-profile/reset", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatal(w.Code, w.Body.String())
	}
	w = httptest.NewRecorder()
	req = httptest.NewRequest("POST", "/api/dom-profile/reset", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(w, req)
	if w.Code != http.StatusConflict {
		t.Fatal("stale reset not rejected", w.Code)
	}
	w = httptest.NewRecorder()
	router.ServeHTTP(w, httptest.NewRequest("GET", "/api/dom-profile?coin=ETH", nil))
	if w.Code != 404 {
		t.Fatal(w.Code)
	}
	if len(s.Desired()) != 1 {
		t.Fatal("HTTP read created collector")
	}
}

func TestProfileResetPolicyHTTPIsGlobalValidatedAndConflictSafe(t *testing.T) {
	gin.SetMode(gin.TestMode)
	m, s := profileManager(t)
	router := gin.New()
	router.GET("/api/dom-profile/reset-policy", m.DOMProfileResetPolicyHandler)
	router.POST("/api/dom-profile/reset-policy", m.DOMProfileResetPolicyHandler)
	w := httptest.NewRecorder()
	router.ServeHTTP(w, httptest.NewRequest("GET", "/api/dom-profile/reset-policy", nil))
	var p domprofile.ResetPolicy
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &p) != nil || p.Mode != "weekly" || p.Timezone != "UTC" {
		t.Fatal(w.Code, w.Body.String())
	}
	for _, tc := range []struct {
		body string
		code int
	}{
		{`{"mode":"daily","revision":1}`, 200},
		{`{"mode":"manual","revision":1}`, 409},
		{`{"mode":"local","revision":2}`, 400},
		{`{"mode":"weekly"}`, 400},
	} {
		w = httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/api/dom-profile/reset-policy", bytes.NewBufferString(tc.body))
		req.Header.Set("Content-Type", "application/json")
		router.ServeHTTP(w, req)
		if w.Code != tc.code {
			t.Fatal(tc.body, w.Code, w.Body.String())
		}
	}
	if s.ResetPolicy().Mode != "daily" || len(s.Desired()) != 0 {
		t.Fatal("global option was overwritten or created subscriptions")
	}
}
func TestProfileLeaseWatchlistOnlyChangesOnNewGeneration(t *testing.T) {
	m, s := profileManager(t)
	client := &streamClient{id: "one", kind: marketStream, marketSessionID: "session"}
	m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 1, profileCoins: []string{"BTC"}})
	result := m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 1, profileCoins: []string{"BTC", "ETH"}})
	if !result.Conflict || len(s.Desired()) != 1 {
		t.Fatal("same-generation collector change allowed")
	}
	result = m.applyClientMarketSubscriptionsLocked(client, "BTC", "1m", []string{"BTC", "ETH"}, nil, marketIntent{sessionID: "session", generation: 2, profileCoins: []string{"BTC", "ETH"}})
	if result.Conflict || len(s.Desired()) != 2 || m.MarketTradeRefs["ETH"] != 2 {
		t.Fatal("same browser membership did not update collector")
	}
}
