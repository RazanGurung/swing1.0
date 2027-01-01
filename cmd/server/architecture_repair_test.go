package main

import (
	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/config"
	httpHandlers "hyperliquid-go/internal/handlers/http"
	"hyperliquid-go/internal/handlers/websocket"
	"hyperliquid-go/internal/middleware"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestCompressionQualityAndVary(t *testing.T) {
	gin.SetMode(gin.TestMode)
	file := filepath.Join(t.TempDir(), "a.js")
	for _, ext := range []string{"", ".br", ".gz"} {
		if err := os.WriteFile(file+ext, []byte("fixture"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	r := gin.New()
	handler := func(c *gin.Context) { c.Header("Vary", "Origin"); servePrecompressedFile(c, file) }
	r.GET("/a.js", handler)
	r.HEAD("/a.js", handler)
	for _, test := range []struct {
		header, encoding string
		code             int
	}{{"br;q=0, gzip;q=1", "gzip", 200}, {"x-br-disabled", "", 200}, {"", "", 200}, {"br;q=0.8, gzip;q=0.9, identity;q=0.1", "gzip", 200}, {"*;q=0", "", 406}, {"BR;q=1, gzip;q=0", "br", 200}, {"br;q=bogus, identity;q=0", "", 406}} {
		req := httptest.NewRequest("GET", "/a.js", nil)
		req.Header.Set("Accept-Encoding", test.header)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		if w.Code != test.code || w.Header().Get("Content-Encoding") != test.encoding {
			t.Errorf("%q => %d %s", test.header, w.Code, w.Header().Get("Content-Encoding"))
		}
		if vary := strings.Join(w.Header().Values("Vary"), ","); !strings.Contains(vary, "Origin") || !strings.Contains(vary, "Accept-Encoding") {
			t.Fatal(vary)
		}
	}
	for _, test := range []struct {
		method, header, value string
		code                  int
	}{{"HEAD", "", "", 200}, {"GET", "Range", "bytes=0-2", 206}, {"GET", "If-Modified-Since", time.Now().Add(time.Hour).UTC().Format(http.TimeFormat), 304}} {
		req := httptest.NewRequest(test.method, "/a.js", nil)
		req.Header.Set(test.header, test.value)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		if w.Code != test.code {
			t.Fatalf("%+v => %d", test, w.Code)
		}
		if test.method == "HEAD" && w.Body.Len() != 0 {
			t.Fatal("HEAD returned body")
		}
	}
}
func TestProxyCacheExpiresAndBoundsUniqueKeys(t *testing.T) {
	proxyInfoCacheMu.Lock()
	old := proxyInfoCache
	proxyInfoCache = map[string]proxyInfoCacheEntry{}
	proxyInfoCacheMu.Unlock()
	defer func() { proxyInfoCacheMu.Lock(); proxyInfoCache = old; proxyInfoCacheMu.Unlock() }()
	for i := 0; i < 1000; i++ {
		key := time.Unix(int64(i), 0).String()
		setProxyInfoCache(key, []byte("[]"), time.Second)
		proxyInfoCacheMu.Lock()
		e := proxyInfoCache[key]
		e.expiresAt = time.Now().Add(-time.Second)
		proxyInfoCache[key] = e
		proxyInfoCacheMu.Unlock()
		if _, ok := getProxyInfoCache(key); ok {
			t.Fatal("expired hit")
		}
	}
	if len(proxyInfoCache) != 0 {
		t.Fatal("expired residency")
	}
	for i := 0; i < 1000; i++ {
		setProxyInfoCache(time.Unix(int64(i), 0).String(), []byte("[]"), time.Hour)
	}
	if len(proxyInfoCache) > proxyInfoMaxEntries {
		t.Fatalf("cache entries=%d", len(proxyInfoCache))
	}
	setProxyInfoCache("oversize", make([]byte, proxyInfoMaxBytes+1), time.Hour)
	if _, ok := getProxyInfoCache("oversize"); ok {
		t.Fatal("oversized entry retained")
	}
}

func TestSetupRouterProtectedRoutesMatchPolicy(t *testing.T) {
	gin.SetMode(gin.TestMode)
	oldWS := runtime.wsManager
	runtime.wsManager = &websocket.WebSocketManager{}
	defer func() { runtime.wsManager = oldWS }()

	r := setupRouter(
		&config.Config{},
		&httpHandlers.OrderHandler{},
		&httpHandlers.AccountHandler{},
		&httpHandlers.MarketHandler{},
		&httpHandlers.BotHandler{},
		&httpHandlers.JevHandler{},
		&httpHandlers.ResearchHandler{},
		func(c *gin.Context) {},
	)
	protected := middleware.ProtectedAPIRoutes()
	registered := make(map[middleware.RouteMethod]bool)
	publicReadPosts := map[string]bool{
		"/api/scale-preview":     true,
		"/api/account":           true,
		"/api/fills":             true,
		"/api/active-asset-data": true,
		"/api/order-preview":     true,
		"/api/l2-snapshot":       true,
	}
	for _, info := range r.Routes() {
		key := middleware.RouteMethod{Method: info.Method, Route: info.Path}
		registered[key] = true
		if strings.HasPrefix(info.Path, "/api/copilot/") {
			t.Fatalf("unexpected ungoverned /api/copilot alias registered: %s %s", info.Method, info.Path)
		}
		needsToken := strings.HasPrefix(info.Path, "/api/jev/") ||
			((info.Method == http.MethodPost || info.Method == http.MethodPut || info.Method == http.MethodDelete || info.Method == http.MethodPatch) && !publicReadPosts[info.Path])
		if needsToken {
			if _, ok := protected[key]; !ok {
				t.Fatalf("route %s %s missing from ProtectedAPIRoutes()", info.Method, info.Path)
			}
		}
	}
	for key := range protected {
		if !registered[key] {
			t.Fatalf("ProtectedAPIRoutes() entry %s %s is not registered on setupRouter", key.Method, key.Route)
		}
	}
}
