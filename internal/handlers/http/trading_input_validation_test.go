package http

import (
	"context"
	"fmt"
	"net/http"
	"testing"
	"time"

	domainerrors "hyperliquid-go/internal/domain/errors"
	"hyperliquid-go/internal/keycache"
	"hyperliquid-go/internal/services"
	"hyperliquid-go/internal/services/testutil"
	"hyperliquid-go/internal/signingsession"
)

func TestSetLeverageRejectsInvalidInputBeforeService(t *testing.T) {
	// No service is installed: an invalid request reaching it would panic.
	h := &AccountHandler{}
	for _, body := range []string{`{"coin":"BTC","leverage":0}`, `{"coin":"BTC","leverage":-1}`, `{"leverage":4}`, `{"coin":"BTC","leverage":4.5}`} {
		rec := postJSON(h.SetLeverage, body)
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("%s: status %d", body, rec.Code)
		}
	}
}

func TestScheduleCancelRejectsNearOrPastTimeBeforeService(t *testing.T) {
	h := &OrderHandler{}
	for _, ts := range []int64{0, -1, time.Now().UnixMilli() + 1000} {
		rec := postJSON(h.ScheduleCancel, fmt.Sprintf(`{"time":%d}`, ts))
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("%d: status %d", ts, rec.Code)
		}
	}
}

func TestPlaceTwapAndServiceErrorClassification(t *testing.T) {
	keycache.Clear()
	keycache.Cache(serverKey)
	t.Cleanup(func() {
		signingsession.Clear()
		keycache.Clear()
	})
	h := NewOrderHandler(newOrderService(testutil.NewMockExchange(), services.NewRateLimiter(100, time.Minute)))
	for _, body := range []string{
		`{"coin":"","isBuy":true,"sz":1,"minutes":10}`,
		`{"coin":"BTC","isBuy":true,"sz":0,"minutes":10}`,
		`{"coin":"BTC","isBuy":true,"sz":1,"minutes":2}`,
		`{"coin":"BTC","isBuy":true,"sz":1,"minutes":1500}`,
	} {
		rec := postJSON(h.PlaceTwap, body)
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("%s: status %d, want 400 (%s)", body, rec.Code, rec.Body.String())
		}
	}
	if got := classifyServiceErrorStatus(domainerrors.ErrRateLimitExceeded); got != http.StatusTooManyRequests {
		t.Fatalf("rate limit status = %d, want 429", got)
	}
	if got := classifyServiceErrorStatus(context.DeadlineExceeded); got != http.StatusGatewayTimeout {
		t.Fatalf("deadline status = %d, want 504", got)
	}
}
