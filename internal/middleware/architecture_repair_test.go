package middleware

import (
	"github.com/gin-gonic/gin"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMutationOriginRejectedBeforeHandler(t *testing.T) {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(CORS(nil))
	calls := 0
	r.POST("/api/order", func(c *gin.Context) { calls++; c.Status(200) })
	for _, test := range []struct {
		origin string
		method string
		want   int
	}{{"https://untrusted.invalid", "POST", 403}, {"null", "POST", 403}, {"https://untrusted.invalid", "OPTIONS", 403}, {"http://127.0.0.1:5002", "POST", 200}, {"http://localhost:5002", "POST", 403}, {"http://rebind.invalid:5002", "POST", 403}, {"", "POST", 200}} {
		req := httptest.NewRequest(test.method, "http://127.0.0.1:5002/api/order", strings.NewReader(`{"coin":"BTC"}`))
		req.Header.Set("Origin", test.origin)
		req.Header.Set("Content-Type", "text/plain")
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		if w.Code != test.want {
			t.Errorf("%s %s: %d", test.method, test.origin, w.Code)
		}
	}
	if calls != 2 {
		t.Fatalf("side effects=%d", calls)
	}
}
func TestVaryMerge(t *testing.T) {
	h := http.Header{}
	h.Set("Vary", "Origin")
	AddVary(h, "Accept-Encoding")
	AddVary(h, "origin")
	if got := strings.Join(h.Values("Vary"), ", "); got != "Origin, Accept-Encoding" {
		t.Fatal(got)
	}
}
