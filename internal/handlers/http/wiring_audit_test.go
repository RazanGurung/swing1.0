package http

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/services"
	"hyperliquid-go/internal/services/testutil"
)

func TestAccountHTTPKeepsOrderAcceptedDuringRESTRead(t *testing.T) {
	exchange := testutil.NewMockExchange()
	old := map[string]interface{}{"oid": int64(1), "coin": "BTC", "limitPx": "100"}
	started, release := make(chan struct{}), make(chan struct{})
	exchange.GetAccountFunc = func(string) (map[string]interface{}, error) {
		return map[string]interface{}{"assetPositions": []interface{}{}}, nil
	}
	exchange.GetOpenOrdersFunc = func(string) ([]interface{}, error) {
		close(started)
		<-release
		return []interface{}{old}, nil
	}
	runtime := services.NewAccountRuntime()
	runtime.UpdateOrdersFromSnapshot("owner", []interface{}{old}, true)
	service := services.NewAccountService(exchange, testutil.NewMockMetadataCache(), runtime)
	handler := NewAccountHandler(service, runtime, services.NewCachedAccountService(time.Minute))
	recorder := httptest.NewRecorder()
	ctx, _ := gin.CreateTestContext(recorder)
	ctx.Request = httptest.NewRequest("POST", "/api/account", strings.NewReader(`{"address":"owner","mainnet":true,"force":true}`))
	ctx.Request.Header.Set("Content-Type", "application/json")
	done := make(chan struct{})
	go func() { defer close(done); handler.GetAccount(ctx) }()
	<-started
	runtime.RegisterAcceptedOrders("owner", []interface{}{map[string]interface{}{"oid": int64(2), "coin": "ETH", "limitPx": "200"}})
	close(release)
	<-done
	var body struct {
		Orders   []interface{} `json:"orders"`
		Revision int64         `json:"orderRevision"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	latest := runtime.GetSnapshot("owner")
	if recorder.Code != 200 || len(body.Orders) != 2 || body.Revision != latest.Revision {
		t.Fatalf("HTTP response rewound accepted runtime: status=%d body=%s latest=%+v", recorder.Code, recorder.Body, latest)
	}
}
