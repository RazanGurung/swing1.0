package websocket

import (
	"fmt"
	"math/rand"
	"reflect"
	"strings"
	"testing"

	"github.com/gorilla/websocket"
)

func TestFanoutEventIdentityAndLaneIsolation(t *testing.T) {
	m := NewWebSocketManager(nil)
	clients := []*streamClient{
		{kind: marketStream, conn: &websocket.Conn{}, sendCh: make(chan []byte, 3), doneCh: make(chan struct{})},
		{kind: marketStream, conn: &websocket.Conn{}, sendCh: make(chan []byte, 3), doneCh: make(chan struct{})},
		{kind: tradingStream, conn: &websocket.Conn{}, sendCh: make(chan []byte, 3), doneCh: make(chan struct{})},
	}
	for _, client := range clients {
		m.streamClients[client] = true
	}
	raw := []byte(`{"channel":"allMids","data":{"mids":{"BTC":"100"}}}`)
	m.BroadcastMarket(raw)
	a, b := <-clients[0].sendCh, <-clients[1].sendCh
	if string(a) != string(b) || !strings.Contains(string(a), `"eventId":1`) {
		t.Fatalf("one event must have one market identity: %s / %s", a, b)
	}
	if len(clients[2].sendCh) != 0 || strings.Contains(string(raw), "eventId") {
		t.Fatal("market broadcast changed its source or crossed lanes")
	}
	m.sendRawToClient(clients[0], []byte(`{"type":"snapshot"}`))
	if got := <-clients[0].sendCh; !strings.Contains(string(got), `"eventId":2`) {
		t.Fatalf("targeted snapshot reused broadcast identity: %s", got)
	}
	m.broadcastHeartbeat([]byte(`{"type":"heartbeat"}`))
	for _, client := range clients {
		want := `"eventId":3`
		if client.kind == tradingStream {
			want = `"eventId":1`
		}
		if got := <-client.sendCh; !strings.Contains(string(got), want) {
			t.Fatalf("heartbeat advanced the wrong lane: %s, want %s", got, want)
		}
	}
}

func TestFanoutOverflowDoesNotInterruptHealthyRecipient(t *testing.T) {
	m := NewWebSocketManager(nil)
	slow := &streamClient{kind: marketStream, conn: dialTestConn(t), sendCh: make(chan []byte, 1), doneCh: make(chan struct{})}
	healthy := &streamClient{kind: marketStream, conn: &websocket.Conn{}, sendCh: make(chan []byte, 1), doneCh: make(chan struct{})}
	slow.sendCh <- []byte(`{"old":true}`)
	m.streamClients[slow], m.streamClients[healthy] = true, true
	m.BroadcastMarket([]byte(`{"channel":"allMids","data":{}}`))
	if !clientIsClosed(slow) || clientIsClosed(healthy) || len(healthy.sendCh) != 1 {
		t.Fatal("slow-client overflow disrupted another recipient")
	}
	if got := <-healthy.sendCh; !strings.Contains(string(got), `"eventId":1`) {
		t.Fatalf("healthy recipient lost the shared event: %s", got)
	}
}

func TestFlowExpiryPreservesArrivalOrderAndProtectedIdentities(t *testing.T) {
	rng := rand.New(rand.NewSource(12))
	for trial := 0; trial < 200; trial++ {
		count := maxFlowSeenKeys + 1 + rng.Intn(50)
		window := rollingFlowWindow{seen: tradeIdentityFIFO{seen: map[string]struct{}{}}, live: map[string]struct{}{}}
		for index := 0; index < count; index++ {
			key := fmt.Sprint(index)
			window.seen.order = append(window.seen.order, key)
			window.seen.seen[key] = struct{}{}
			if rng.Intn(3) == 0 {
				window.live[key] = struct{}{}
			}
		}
		// Reference policy: evict the oldest non-live arrivals, never an
		// identity still retained by the timestamp-ordered public-print sample.
		want := []string{}
		dropped := 0
		for _, key := range window.seen.order {
			if _, protected := window.live[key]; !protected && dropped < count-maxFlowSeenKeys {
				dropped++
			} else {
				want = append(want, key)
			}
		}
		window.forgetExpiredIdentities()
		if !reflect.DeepEqual(window.seen.order, want) || len(window.seen.seen) != len(want) {
			t.Fatalf("trial %d changed replay retention", trial)
		}
		for _, key := range want {
			if _, ok := window.seen.seen[key]; !ok {
				t.Fatalf("trial %d forgot retained identity %s", trial, key)
			}
		}
	}
}
