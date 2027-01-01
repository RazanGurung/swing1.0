package exchange

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestAuditPartialVenueOrdersNotAuthoritative(t *testing.T) {
	h := NewHyperliquidAdapter()
	account := "0x1111111111111111111111111111111111111111"
	h.openOrdersCache[account] = openOrdersEntry{value: []interface{}{map[string]interface{}{"oid": float64(5), "coin": "xyz:CL"}}, time: time.Now()}
	h.builderDexes = []string{"xyz"}
	h.builderDexesAt = time.Now()
	h.httpClient = &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		var body map[string]interface{}
		if err := json.NewDecoder(req.Body).Decode(&body); err != nil {
			return nil, err
		}
		status, text := 200, `[{"oid":8,"coin":"BTC"}]`
		if body["dex"] == "xyz" {
			status, text = 503, `unavailable`
		}
		return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(text))}, nil
	})}
	orders, err := h.GetOpenOrders(context.Background(), account)
	if err != nil {
		return
	}
	for _, o := range orders {
		if o.(map[string]interface{})["coin"] == "xyz:CL" {
			return
		}
	}
	t.Fatalf("xyz 503 silently dropped cached xyz order: orders=%v error=%v cache=%v", orders, err, h.openOrdersCache[account].value)
}
