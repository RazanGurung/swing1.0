package http

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/accountcache"
	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/services"
	"hyperliquid-go/internal/services/testutil"
	"hyperliquid-go/internal/signingsession"
)

func postWithSession(handler gin.HandlerFunc, identity signingsession.Identity, body string) *httptest.ResponseRecorder {
	router := gin.New()
	router.POST("/mutation", handler)
	req := httptest.NewRequest(http.MethodPost, "/mutation", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-PEZ-Session", identity.ID)
	req.Header.Set("X-PEZ-Account", identity.Account)
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, req)
	return rec
}

func TestMutationRejectsMissingStaleAndReusedAccountSessions(t *testing.T) {
	t.Chdir(t.TempDir())
	t.Cleanup(signingsession.Clear)
	const accountA = "0x1111111111111111111111111111111111111111"
	a, _ := signingsession.Activate(strings.Repeat("1", 64), accountA)
	m := testutil.NewMockExchange()
	calls := 0
	m.PlaceOrderFunc = func(models.OrderRequest) (interface{}, error) {
		calls++
		return map[string]interface{}{"resting": map[string]interface{}{"oid": 1}}, nil
	}
	h := NewOrderHandler(newOrderService(m, services.NewRateLimiter(100, time.Minute)))
	body := `{"coin":"BTC","isBuy":true,"sz":100,"limitPx":100,"orderType":"limit","privateKey":"` + strings.Repeat("3", 64) + `"}`
	if rec := postWithSession(h.PlaceOrder, signingsession.Identity{}, body); rec.Code != http.StatusConflict {
		t.Fatal(rec.Code, rec.Body.String())
	}
	signingsession.Activate(strings.Repeat("2", 64), "0x2222222222222222222222222222222222222222")
	if rec := postWithSession(h.PlaceOrder, a, body); rec.Code != http.StatusConflict {
		t.Fatal(rec.Code, rec.Body.String())
	}
	signingsession.Activate(strings.Repeat("1", 64), accountA)
	if rec := postWithSession(h.PlaceOrder, a, body); rec.Code != http.StatusConflict {
		t.Fatal(rec.Code, rec.Body.String())
	}
	if calls != 0 {
		t.Fatalf("rejected sessions dispatched %d orders", calls)
	}
	current := signingsession.Current()
	if rec := postWithSession(h.PlaceOrder, current, body); rec.Code != http.StatusOK {
		t.Fatal(rec.Code, rec.Body.String())
	}
	if calls != 1 {
		t.Fatal("valid signing session was not dispatched")
	}
}

func TestCapturedMutationKeepsFundedOwnerDuringAccountSwitch(t *testing.T) {
	t.Chdir(t.TempDir())
	t.Cleanup(signingsession.Clear)
	t.Cleanup(accountcache.Clear)
	const a = "0x1111111111111111111111111111111111111111"
	const b = "0x2222222222222222222222222222222222222222"
	identity, _ := signingsession.Activate(serverKey, a)
	runtime := services.NewAccountRuntime()
	m := testutil.NewMockExchange()
	m.PlaceOrderFunc = func(req models.OrderRequest) (interface{}, error) {
		if req.PrivateKey != serverKey {
			t.Fatal("captured signer replaced")
		}
		signingsession.Activate(strings.Repeat("2", 64), b)
		accountcache.Cache(b)
		return map[string]interface{}{"resting": map[string]interface{}{"oid": float64(31)}}, nil
	}
	s := services.NewOrderService(m, testutil.NewMockPriceCache(), testutil.NewMockMetadataCache(), services.NewRateLimiter(100, time.Minute), nil, runtime)
	h := NewOrderHandler(s)
	rec := postWithSession(h.PlaceOrder, identity, `{"coin":"BTC","isBuy":true,"sz":100,"limitPx":100,"orderType":"limit"}`)
	if rec.Code != http.StatusOK || len(runtime.GetSnapshot(a).Orders) != 1 || len(runtime.GetSnapshot(b).Orders) != 0 {
		t.Fatal("in-flight order reassigned", rec.Body.String())
	}
}

func TestAllSignedHandlersRequireSession(t *testing.T) {
	t.Chdir(t.TempDir())
	t.Cleanup(signingsession.Clear)
	signingsession.Clear()
	os := newOrderService(testutil.NewMockExchange(), services.NewRateLimiter(100, time.Minute))
	o := NewOrderHandler(os)
	a := NewAccountHandler(services.NewAccountService(testutil.NewMockExchange(), testutil.NewMockMetadataCache(), services.NewAccountRuntime()), services.NewAccountRuntime(), nil)
	b := NewBotHandler(services.NewBotService(os, testutil.NewMockExchange(), nil, ""))
	for name, handler := range map[string]gin.HandlerFunc{"order": o.PlaceOrder, "bulk": o.PlaceBulkOrders, "cancel": o.CancelOrder, "bulk-cancel": o.BulkCancel, "trigger": o.PlaceTrigger, "modify": o.ModifyOrder, "bulk-modify": o.BulkModifyOrders, "twap": o.PlaceTwap, "cancel-twap": o.CancelTwap, "cloid": o.CancelByCloid, "schedule": o.ScheduleCancel, "close": a.ClosePosition, "leverage": a.SetLeverage, "margin": a.UpdateMargin, "bot-start": b.Start, "bot-stop": b.Stop} {
		t.Run(name, func(t *testing.T) {
			rec := postWithSession(handler, signingsession.Identity{}, `{"coin":"BTC","leverage":1}`)
			if rec.Code != http.StatusConflict {
				t.Fatal(rec.Code, rec.Body.String())
			}
		})
	}
}
