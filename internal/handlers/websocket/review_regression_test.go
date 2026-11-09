package websocket

import (
	"context"
	"encoding/json"
	"github.com/gin-gonic/gin"
	ws "github.com/gorilla/websocket"
	exchangeport "hyperliquid-go/internal/ports/exchange"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

type auditSnapshotFetcher struct {
	calls   atomic.Int32
	entered chan struct{}
	release chan struct{}
}

func (f *auditSnapshotFetcher) GetAccount(ctx context.Context, account string) (map[string]interface{}, error) {
	n := f.calls.Add(1)
	if n == 1 && f.entered != nil {
		close(f.entered)
		select {
		case <-f.release:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return map[string]interface{}{"marginSummary": map[string]interface{}{"accountValue": n}, "assetPositions": []interface{}{}}, nil
}
func (f *auditSnapshotFetcher) GetOpenOrders(context.Context, string) ([]interface{}, error) {
	return []interface{}{}, nil
}
func (f *auditSnapshotFetcher) GetBuilderDexes(context.Context) ([]string, error) { return nil, nil }
func (f *auditSnapshotFetcher) GetBuilderDexState(context.Context, string, string, bool) (exchangeport.BuilderDexState, error) {
	return exchangeport.BuilderDexState{}, nil
}
func TestAuditInitialSnapshotTimestampReflectsStart(t *testing.T) {
	gin.SetMode(gin.TestMode)
	m := NewWebSocketManager(nil)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	m.SetLifecycleContext(ctx)
	f := &auditSnapshotFetcher{entered: make(chan struct{}), release: make(chan struct{})}
	m.accountFetcher = f
	account := "0x1111111111111111111111111111111111111111"
	m.UserAccountAddr = account
	router := gin.New()
	router.GET("/stream", m.TradingStreamHandler)
	server := httptest.NewServer(router)
	defer server.Close()
	conn, _, err := ws.DefaultDialer.Dial("ws"+strings.TrimPrefix(server.URL, "http")+"/stream?account="+account, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	defer func() {
		select {
		case <-f.release:
		default:
			close(f.release)
		}
	}()
	select {
	case <-f.entered:
	case <-time.After(time.Second):
		t.Fatal("initial fetch did not begin")
	}
	m.RequestAccountRefresh(account)
	conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	readSnapshot := func(wantInitial bool) float64 {
		for {
			_, raw, err := conn.ReadMessage()
			if err != nil {
				t.Fatal(err)
			}
			var msg map[string]interface{}
			if err := json.Unmarshal(raw, &msg); err != nil {
				t.Fatal(err)
			}
			if msg["channel"] != "webData2" {
				continue
			}
			data, _ := msg["data"].(map[string]interface{})
			stamp, _ := data["accountSnapshotAt"].(float64)
			initial := msg["type"] == "initialState"
			if stamp > 0 && initial == wantInitial {
				return stamp
			}
		}
	}
	freshAt := readSnapshot(false)
	time.Sleep(5 * time.Millisecond)
	close(f.release)
	initialAt := readSnapshot(true)
	if initialAt >= freshAt {
		t.Fatalf("old initial snapshot stamped newer than post-event refresh: initial=%.0f fresh=%.0f", initialAt, freshAt)
	}
}

func TestRefreshRetirementConsumesDirtyOrReleasesOwnership(t *testing.T) {
	m := NewWebSocketManager(nil)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	m.SetLifecycleContext(ctx)
	f := &auditSnapshotFetcher{}
	m.accountFetcher = f
	account := "0x1111111111111111111111111111111111111111"
	m.accountRefreshRunning[account] = true
	m.accountRefreshDirty[account] = true
	if m.finishAccountRefresh(account) || !m.accountRefreshRunning[account] || m.accountRefreshDirty[account] {
		t.Fatal("dirty worker was retired instead of requesting follow-up")
	}
	if !m.finishAccountRefresh(account) || m.accountRefreshRunning[account] {
		t.Fatal("clean worker did not release ownership atomically")
	}
	m.RequestAccountRefresh(account)
	deadline := time.Now().Add(time.Second)
	for f.calls.Load() == 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if f.calls.Load() != 1 {
		t.Fatal("event immediately after retirement could not start a new worker")
	}
}
