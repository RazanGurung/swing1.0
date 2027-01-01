package websocket

import (
	"reflect"
	"testing"
)

func TestMarketBookSubscriptionPayloads(t *testing.T) {
	got := marketBookSubscriptionPayloads("xyz:GOLD")
	want := []map[string]interface{}{
		{"type": "bbo", "coin": "xyz:GOLD"},
		{"type": "l2Book", "coin": "xyz:GOLD", "fast": true},
		{"type": "l2Book", "coin": "xyz:GOLD"},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("subscriptions = %#v, want %#v", got, want)
	}
}

func TestFastBookFeedsReferenceCounting(t *testing.T) {
	m := NewWebSocketManager(nil)
	var subscribes, unsubscribes []map[string]interface{}
	write := func(method string, payload map[string]interface{}) {
		if method == "subscribe" {
			subscribes = append(subscribes, payload)
		} else {
			unsubscribes = append(unsubscribes, payload)
		}
	}
	m.incrementBookRef("BTC", write)
	m.incrementBookRef("BTC", write)
	if len(subscribes) != 3 {
		t.Fatalf("two clients created %d subscriptions, want 3 shared feeds", len(subscribes))
	}
	if got := m.marketSubscriptionCountLocked(); got != 5 {
		t.Fatalf("count = %d, want three book feeds + two allMids", got)
	}
	m.decrementBookRef("BTC", write)
	if len(unsubscribes) != 0 {
		t.Fatal("first client unsubscribed the second client's book")
	}
	m.decrementBookRef("BTC", write)
	if !reflect.DeepEqual(subscribes, unsubscribes) {
		t.Fatalf("unsubscribe payloads differ: %#v versus %#v", subscribes, unsubscribes)
	}
	if len(m.MarketBookRefs) != 0 {
		t.Fatal("book references retained after both clients left")
	}
}

func TestMarketBboRoutesOnlyToSubscribedCoins(t *testing.T) {
	client := &streamClient{kind: marketStream, market: buildMarketSubscriptionState("BTC", "4h", []string{"BTC", "ETH"})}
	for _, coin := range []string{"BTC", "ETH"} {
		if !clientWantsMarketMessageFast(client, "bbo", coin, "") {
			t.Fatalf("missing quote route for %s", coin)
		}
	}
	if clientWantsMarketMessageFast(client, "bbo", "SOL", "") {
		t.Fatal("unsubscribed SOL quote was admitted")
	}
}
