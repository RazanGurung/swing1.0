package websocket

import (
	"fmt"
	"strings"
	"testing"

	"github.com/gorilla/websocket"
)

func BenchmarkMarketFanout(b *testing.B) {
	for _, tabs := range []int{1, 4, 8} {
		b.Run(fmt.Sprintf("tabs-%d", tabs), func(b *testing.B) {
			m := NewWebSocketManager(nil)
			clients := make([]*streamClient, tabs)
			for i := range clients {
				clients[i] = &streamClient{kind: marketStream, conn: &websocket.Conn{}, sendCh: make(chan []byte, 1), doneCh: make(chan struct{})}
				m.streamClients[clients[i]] = true
			}
			payload := []byte(`{"channel":"allMids","data":{"mids":{"BTC":"100"}},"padding":"` + strings.Repeat("x", 16384) + `"}`)
			b.ReportAllocs()
			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				m.BroadcastMarket(payload)
				for _, client := range clients {
					<-client.sendCh
				}
			}
		})
	}
}

func BenchmarkFlowIdentityExpiry(b *testing.B) {
	keys := make([]string, 8192)
	for i := range keys {
		keys[i] = fmt.Sprintf("trade-%06d", i)
	}
	window := rollingFlowWindow{}
	for i := 0; i < maxFlowSeenKeys; i++ {
		window.addTrade(flowTrade{key: keys[i], timeMs: int64(i), notional: 1, isBuy: true})
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		index := i + maxFlowSeenKeys
		window.addTrade(flowTrade{key: keys[index%len(keys)], timeMs: int64(index), notional: 1, isBuy: true})
	}
}
