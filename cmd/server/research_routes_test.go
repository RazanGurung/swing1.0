package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"hyperliquid-go/internal/config"
	httpHandlers "hyperliquid-go/internal/handlers/http"
	"hyperliquid-go/internal/handlers/websocket"
	"hyperliquid-go/internal/research"

	"github.com/gin-gonic/gin"
)

func researchTestRouter(t *testing.T, cfg *config.Config, svc *research.Service) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)
	oldWS := runtime.wsManager
	runtime.wsManager = &websocket.WebSocketManager{}
	t.Cleanup(func() { runtime.wsManager = oldWS })
	return setupRouter(cfg,
		&httpHandlers.OrderHandler{}, &httpHandlers.AccountHandler{}, &httpHandlers.MarketHandler{},
		&httpHandlers.BotHandler{}, &httpHandlers.JevHandler{},
		httpHandlers.NewResearchHandler(svc), func(c *gin.Context) {})
}

func get(r http.Handler, path, token string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(http.MethodGet, path, nil)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	return rec
}

// Every research route is GET-only, so the Research Lab cannot mutate state or
// reach any order path.
func TestResearchRoutesAreReadOnly(t *testing.T) {
	r := researchTestRouter(t, &config.Config{}, nil)
	n := 0
	for _, info := range r.Routes() {
		if strings.HasPrefix(info.Path, "/api/research/") {
			n++
			if info.Method != http.MethodGet {
				t.Fatalf("research route %s %s must be GET-only", info.Method, info.Path)
			}
		}
	}
	// The expected total is read from the committed inventory, which TestRouteInventoryMatchesTheRouter forces to equal the router: a route can neither appear nor
	// disappear without that file changing in review.
	raw, err := os.ReadFile(filepath.Join("..", "..", "deploy", "releases", "route-inventory-v2.json"))
	if err != nil {
		t.Fatalf("route inventory: %v", err)
	}
	var inv struct {
		Total int `json:"total_research_routes"`
	}
	if err := json.Unmarshal(raw, &inv); err != nil {
		t.Fatal(err)
	}
	if n != inv.Total {
		t.Fatalf("router has %d research routes, the committed inventory lists %d", n, inv.Total)
	}
	for _, method := range []string{http.MethodPost, http.MethodPut, http.MethodDelete, http.MethodPatch} {
		req := httptest.NewRequest(method, "/api/research/status", nil)
		rec := httptest.NewRecorder()
		r.ServeHTTP(rec, req)
		if rec.Code != http.StatusNotFound && rec.Code != http.StatusMethodNotAllowed {
			t.Fatalf("%s /api/research/status = %d", method, rec.Code)
		}
	}
}

func TestResearchRoutesRequireTokenWhenConfigured(t *testing.T) {
	r := researchTestRouter(t, &config.Config{APIToken: "s3cret"}, research.NewService(research.Config{}))
	for _, p := range []string{"status", "activity", "hypotheses", "experiments", "findings",
		"model-evaluations", "performance", "paper-trading", "data-sources", "resources",
		"analytical-models", "analytical-models/summary", "analytical-models/ml-direction-btc", "analytical-models/ml-direction-btc/versions",
		"analytical-models/ml-direction-btc/evaluations", "analytical-models/ml-direction-btc/mistakes", "analytical-models/ml-direction-btc/predictions",
		"ml-engine", "model-validation", "model-improvement", "portfolios", "central", "hypothesis-engine", "learning", "ops",
		"rehabilitation/summary", "rehabilitation/status", "rehabilitation/learning", "rehabilitation/incidents", "rehabilitation/performance",
		"rehabilitation/models", "rehabilitation/models/ml-direction-btc", "rehabilitation/candidates",
		"weighting/summary", "weighting/status", "weighting/current", "weighting/reliability", "weighting/correlations", "weighting/regimes", "weighting/comparisons",
		"weighting/learning", "weighting/incidents", "weighting/performance", "weighting/integration", "weighting/diagnostics", "weighting/netpaper", "weighting/integrations", "weighting/models", "weighting/policies", "weighting/history/BTC",
		"risk/summary", "risk/status", "risk/current", "risk/leverage", "risk/allocation", "risk/portfolios", "risk/drawdown", "risk/comparisons", "risk/learning", "risk/incidents", "risk/trades", "risk/integration",
		"execution/summary", "execution/status", "execution/opportunities", "execution/entries", "execution/exits", "execution/positions", "execution/simulations", "execution/policies",
		"execution/portfolios", "execution/comparisons", "execution/learning", "execution/incidents", "execution/trades", "execution/integration", "execution/risk-outcomes", "execution/trade/BTC-1700006400000"} {
		path := "/api/research/" + p
		if rec := get(r, path, ""); rec.Code != http.StatusUnauthorized {
			t.Fatalf("%s without token = %d", path, rec.Code)
		}
		if rec := get(r, path, "wrong"); rec.Code != http.StatusUnauthorized {
			t.Fatalf("%s with wrong token = %d", path, rec.Code)
		}
		rec := get(r, path, "s3cret")
		if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"disabled"`) {
			t.Fatalf("%s with token = %d %s", path, rec.Code, rec.Body.String())
		}
	}
}

func TestResearchEndpointsEndToEnd(t *testing.T) {
	dir := t.TempDir()
	now := time.Now().UTC().Format(time.RFC3339)
	write := func(name, body string) {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("status.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"active_model":"qwen3.5:4b","stage":"idle"}}`)
	write("hypotheses.json", `{"schema_version":1,"generated_at":"`+now+`","items":[{"id":"H-1","title":"t","status":"proposed"}]}`)
	svc := research.NewService(research.Config{Enabled: true, Dir: dir})
	r := researchTestRouter(t, &config.Config{}, svc)

	rec := get(r, "/api/research/status", "")
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"service":"online"`) || !strings.Contains(rec.Body.String(), `"real_execution_enabled":false`) {
		t.Fatalf("status = %d %s", rec.Code, rec.Body.String())
	}
	if rec.Header().Get("Cache-Control") != "no-store" {
		t.Fatal("research responses must not be cached")
	}
	rec = get(r, "/api/research/hypotheses?status=proposed&limit=10", "")
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"id":"H-1"`) {
		t.Fatalf("hypotheses = %d %s", rec.Code, rec.Body.String())
	}
	if rec = get(r, "/api/research/hypotheses?limit=9999", ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("bad limit = %d", rec.Code)
	}
	if rec = get(r, "/api/research/hypotheses?status=nope", ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("bad status = %d", rec.Code)
	}
	// Unpublished registries report unavailable (200), never an error page.
	rec = get(r, "/api/research/experiments", "")
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"state":"unavailable"`) {
		t.Fatalf("experiments = %d %s", rec.Code, rec.Body.String())
	}
	if rec = get(r, "/api/research/activity?before_seq=-3", ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("bad before_seq = %d", rec.Code)
	}
}
