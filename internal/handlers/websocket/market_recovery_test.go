package websocket

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func fillMarketBudget(m *WebSocketManager) {
	for m.marketSubscriptionCountLocked() < maxMarketSubscriptions {
		m.MarketCandleRefs[fmt.Sprintf("HELD%d|1h", len(m.MarketCandleRefs))] = 1
	}
}

func TestMarketRecoverySharedFeedsAtCapacity(t *testing.T) {
	m := NewWebSocketManager(nil)
	a, b := &streamClient{id: "a", kind: marketStream}, &streamClient{id: "b", kind: marketStream}
	m.streamClients[a], m.streamClients[b] = true, true
	m.UpdateMarketSubscriptions("a", "BTC", "1m", []string{"BTC", "ETH"})
	fillMarketBudget(m)
	result := m.UpdateMarketSubscriptions("b", "BTC", "1m", []string{"BTC", "ETH"})
	if result.Rejected || len(result.DroppedTradeCoins) != 0 || len(result.AcceptedTradeCoins) != 2 || m.marketSubscriptionCountLocked() != maxMarketSubscriptions {
		t.Fatalf("shared feeds charged as new capacity: count=%d result=%+v", m.marketSubscriptionCountLocked(), result)
	}
}

func TestMarketRecoveryRejectsActiveFeedWhenNoCapacity(t *testing.T) {
	m := NewWebSocketManager(nil)
	client := &streamClient{id: "a", kind: marketStream}
	m.streamClients[client] = true
	fillMarketBudget(m)
	result := m.UpdateMarketSubscriptions("a", "BTC", "2h", []string{"BTC"})
	if !result.Rejected || !client.market.isEmpty() || m.marketSubscriptionCountLocked() != maxMarketSubscriptions {
		t.Fatalf("capacity failure mutated refs: count=%d result=%+v", m.marketSubscriptionCountLocked(), result)
	}
}

func TestMarketRecoveryReleasesOldSelectionWithinBudget(t *testing.T) {
	m := NewWebSocketManager(nil)
	client := &streamClient{id: "a", kind: marketStream}
	m.streamClients[client] = true
	m.UpdateMarketSubscriptions("a", "BTC", "2h", []string{"BTC"})
	fillMarketBudget(m)
	result := m.UpdateMarketSubscriptions("a", "ETH", "2h", []string{"ETH"})
	if result.Rejected || client.market.Coin != "ETH" || m.MarketTradeRefs["BTC"] != 0 || m.marketSubscriptionCountLocked() != maxMarketSubscriptions {
		t.Fatalf("same-update releases not admitted: count=%d result=%+v", m.marketSubscriptionCountLocked(), result)
	}
}

func TestMarketRecoveryNoClosedClientReferences(t *testing.T) {
	m := NewWebSocketManager(nil)
	client := &streamClient{id: "a", kind: marketStream}
	m.streamClients[client] = true
	m.UpdateMarketSubscriptions("a", "BTC", "1m", []string{"BTC"})
	m.closeStreamClient(client)
	delete(m.streamClients, client)
	m.clearClientMarketSubscriptions(client)
	result := m.applyClientMarketSubscriptionsWithIndicators(client, "ETH", "1m", []string{"ETH"}, nil)
	if !result.Conflict || len(m.MarketTradeRefs) != 0 || len(m.MarketBookRefs) != 0 || len(m.MarketCandleRefs) != 0 {
		t.Fatalf("closed client acquired refs: books=%v candles=%v trades=%v result=%+v", m.MarketBookRefs, m.MarketCandleRefs, m.MarketTradeRefs, result)
	}
}

func TestMarketRecoveryManyClientsStayWithinBudget(t *testing.T) {
	m := NewWebSocketManager(nil)
	for i := 0; i < 5; i++ {
		id := fmt.Sprintf("tab%d", i)
		m.streamClients[&streamClient{id: id, kind: marketStream}] = true
		coins := make([]string, 100)
		for j := range coins {
			coins[j] = fmt.Sprintf("COIN%d", i*100+j)
		}
		result := m.UpdateMarketSubscriptions(id, coins[0], "2h", coins)
		if m.marketSubscriptionCountLocked() > maxMarketSubscriptions {
			t.Fatalf("count=%d result=%+v", m.marketSubscriptionCountLocked(), result)
		}
		if i >= 3 && !result.Rejected {
			t.Fatalf("unreclaimable active feed accepted: %+v", result)
		}
	}
}

func marketRecoveryPost(m *WebSocketManager, ctx context.Context, session string, generation uint64, coin string) int {
	payload, _ := json.Marshal(map[string]interface{}{"clientId": "tab", "sessionId": session, "generation": generation, "coin": coin, "interval": "2h", "tradeCoins": []string{coin}})
	req := httptest.NewRequest("POST", "/api/market-subscribe", strings.NewReader(string(payload))).WithContext(ctx)
	req.Header.Set("Content-Type", "application/json")
	recorder := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(recorder)
	c.Request = req
	m.MarketSubscribeHandler(c)
	return recorder.Code
}

func TestMarketRecoveryFencesCanceledReorderedAndOldSocketPosts(t *testing.T) {
	m := NewWebSocketManager(nil)
	client := &streamClient{id: "tab", kind: marketStream, marketSessionID: "current"}
	m.streamClients[client] = true
	if status := marketRecoveryPost(m, context.Background(), "current", 2, "BTC"); status != 200 {
		t.Fatalf("current intent status=%d", status)
	}
	canceled, cancel := context.WithCancel(context.Background())
	cancel()
	for _, tc := range []struct {
		ctx        context.Context
		session    string
		generation uint64
		coin       string
	}{
		{context.Background(), "current", 1, "ETH"},
		{context.Background(), "prior-socket", 10, "ETH"},
		{canceled, "current", 3, "ETH"},
		{context.Background(), "current", 2, "ETH"},
		{context.Background(), "", 0, "ETH"},
	} {
		if status := marketRecoveryPost(m, tc.ctx, tc.session, tc.generation, tc.coin); status != 409 || client.market.Coin != "BTC" {
			t.Fatalf("superseded request committed: status=%d state=%+v", status, client.market)
		}
	}
	if status := marketRecoveryPost(m, context.Background(), "current", 2, "BTC"); status != 200 {
		t.Fatalf("idempotent retry status=%d", status)
	}
}

func TestMarketRecoveryCanceledLegacyPostDoesNotCommit(t *testing.T) {
	m := NewWebSocketManager(nil)
	client := &streamClient{id: "tab", kind: marketStream}
	m.streamClients[client] = true
	m.UpdateMarketSubscriptions("tab", "BTC", "2h", []string{"BTC"})
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if status := marketRecoveryPost(m, ctx, "", 0, "ETH"); status != 409 || client.market.Coin != "BTC" {
		t.Fatalf("canceled legacy post status=%d state=%+v", status, client.market)
	}
}
