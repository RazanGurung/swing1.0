package main

import (
	"github.com/gin-gonic/gin"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestBothCandleBoundariesRejectInvalidReadsBeforeIO(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/chart-candles", chartCandleHandler)
	router.POST("/api/hl", proxyHL)
	for _, body := range []string{
		`{"coin":"BTC","interval":"2m","startTime":1,"endTime":2}`,
		`{"coin":"BTC","interval":"1m","startTime":2,"endTime":1}`,
		`{"coin":"BTC","interval":"1m","startTime":1,"endTime":2,"dex":"xyz"}`,
		`{"coin":"../BTC","interval":"1m","startTime":1,"endTime":2}`,
	} {
		for _, route := range []string{"/api/chart-candles", "/api/hl"} {
			payload := body
			if route == "/api/hl" {
				payload = `{"type":"candleSnapshot","req":` + body + `}`
			}
			rec := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodPost, route, strings.NewReader(payload))
			req.Header.Set("Content-Type", "application/json")
			router.ServeHTTP(rec, req)
			if rec.Code != http.StatusBadRequest {
				t.Fatalf("%s %s -> %d %s", route, payload, rec.Code, rec.Body.String())
			}
		}
	}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/chart-candles", strings.NewReader(`{"coin":"BTC","interval":"1m","startTime":1,"endTime":2,"urgency":"urgent"}`))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusBadRequest {
		t.Fatal("unknown urgency accepted")
	}
	for _, interval := range []string{"1m", "3m", "3d", "1M"} {
		if err := validateChartCandleRequest("xyz:CL", interval, 0, 100, "xyz"); err != nil {
			t.Fatalf("valid interval rejected: %s %v", interval, err)
		}
	}
	if err := validateProxyCandleRequest(map[string]interface{}{"req": map[string]interface{}{"coin": "BTC", "interval": "1m", "startTime": 1.5, "endTime": 3.0}}); err == nil {
		t.Fatal("fractional timestamp truncated")
	}
}
