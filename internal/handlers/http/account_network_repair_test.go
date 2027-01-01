package http

import (
	"github.com/gin-gonic/gin"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestUnsupportedAccountNetworkRejectedBeforeUpstream(t *testing.T) {
	gin.SetMode(gin.TestMode)
	h := &AccountHandler{}
	for _, handle := range []gin.HandlerFunc{h.GetAccount, h.GetFills, h.GetActiveAssetData, h.OrderPreview} {
		for _, network := range []string{`"mainnet":false`, `"testnet":true`} {
			r := gin.New()
			r.Use(gin.Recovery())
			r.POST("/read", handle)
			req := httptest.NewRequest("POST", "/read", strings.NewReader(`{"address":"0x0123456789012345678901234567890123456789","coin":"BTC",`+network+`}`))
			req.Header.Set("Content-Type", "application/json")
			w := httptest.NewRecorder()
			r.ServeHTTP(w, req)
			if w.Code != 400 || !strings.Contains(w.Body.String(), "mainnet only") {
				t.Fatalf("unsupported network reached upstream: %d %s", w.Code, w.Body.String())
			}
		}
	}
}
