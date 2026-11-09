package websocket

import (
	"context"
	"strings"
	"testing"

	gorillaws "github.com/gorilla/websocket"
)

func TestUserHandshakeCannotRestoreClearedSession(t *testing.T) {
	m := NewWebSocketManager(nil)
	key := strings.Repeat("1", 64)
	account := "0x" + strings.Repeat("2", 40)
	m.SetUserSession(key, account)
	epoch := m.userSessionEpoch
	m.ClearUserSession()
	if m.adoptUserConnection(context.Background(), &gorillaws.Conn{}, key, account, account, epoch) {
		t.Fatal("handshake restored the cleared signing session")
	}
	if m.UserWsConn != nil || m.UserAccountAddr != "" || m.UserWsKey != "" {
		t.Fatal("rejected handshake changed cleared session state")
	}
}

func TestUserHandshakeRejectsPreviousGenerationEvenAfterSwitchingBack(t *testing.T) {
	m := NewWebSocketManager(nil)
	key := strings.Repeat("1", 64)
	first := "0x" + strings.Repeat("2", 40)
	second := "0x" + strings.Repeat("3", 40)
	m.SetUserSession(key, first)
	epoch := m.userSessionEpoch
	m.SetUserSession(key, second)
	m.SetUserSession(key, first)
	if m.adoptUserConnection(context.Background(), &gorillaws.Conn{}, key, first, first, epoch) {
		t.Fatal("handshake from a previous generation was adopted")
	}
	if m.UserWsConn != nil || m.UserAccountAddr != first {
		t.Fatal("rejected handshake changed the current account")
	}
}

func TestUserHandshakeAdoptsOnlyActiveUncancelledGeneration(t *testing.T) {
	m := NewWebSocketManager(nil)
	key := strings.Repeat("1", 64)
	account := "0x" + strings.Repeat("2", 40)
	m.SetUserSession(key, account)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	conn := &gorillaws.Conn{}
	if m.adoptUserConnection(ctx, conn, key, account, account, m.userSessionEpoch) {
		t.Fatal("cancelled lifecycle adopted a connection")
	}
	if !m.adoptUserConnection(context.Background(), conn, key, account, account, m.userSessionEpoch) {
		t.Fatal("current session could not adopt its connection")
	}
	if m.UserWsConn != conn || m.UserAccountAddr != account {
		t.Fatal("adopted connection was not committed")
	}
}
