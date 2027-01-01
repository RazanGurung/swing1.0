package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"

	"hyperliquid-go/internal/config"
	"hyperliquid-go/internal/research"
)

// RouteInventoryEntry is one row of the machine-readable research route inventory shipped with a release.
type RouteInventoryEntry struct {
	Route          string `json:"route"`
	Method         string `json:"method"`
	Feature        string `json:"feature"`
	Auth           string `json:"authentication"`
	Authorization  string `json:"authorization_policy"`
	SourceSnapshot string `json:"source_snapshot"`
	SchemaVersion  int    `json:"schema_version"`
	ExpectedSchema string `json:"expected_schema"`
	Availability   string `json:"availability_behaviour"`
	Failure        string `json:"failure_behaviour"`
}

func featureOf(path string) string {
	p := strings.TrimPrefix(path, "/api/research/")
	switch {
	case strings.HasPrefix(p, "rehabilitation/"):
		return "rehabilitation"
	case strings.HasPrefix(p, "weighting/"):
		return "weighting"
	case strings.HasPrefix(p, "risk/"):
		return "risk"
	case strings.HasPrefix(p, "execution/"):
		return "execution"
	case strings.HasPrefix(p, "regime/"):
		return "regime"
	case strings.HasPrefix(p, "fusion/"):
		return "fusion"
	case strings.HasPrefix(p, "leverage/"):
		return "leverage"
	case strings.HasPrefix(p, "decision-evaluation/"):
		return "decision-evaluation"
	case strings.HasPrefix(p, "replay/"):
		return "replay"
	case strings.HasPrefix(p, "promotion/"):
		return "promotion"
	case strings.HasPrefix(p, "economics/"):
		return "economics"
	case strings.HasPrefix(p, "campaign/"):
		return "campaign"
	case strings.HasPrefix(p, "release/"):
		return "release"
	case strings.HasPrefix(p, "analytical-models"):
		return "analytical-registry"
	}
	return "research-lab"
}

func buildInventory(t *testing.T) []RouteInventoryEntry {
	t.Helper()
	r := researchTestRouter(t, &config.Config{APIToken: "x"}, nil)
	var out []RouteInventoryEntry
	for _, info := range r.Routes() {
		if !strings.HasPrefix(info.Path, "/api/research/") {
			continue
		}
		f := featureOf(info.Path)
		e := RouteInventoryEntry{
			Route: info.Path, Method: info.Method, Feature: f, Auth: "bearer API token (RequireAPIToken) when PEZ_API_TOKEN is configured", Authorization: "read-only research policy",
			SchemaVersion:  research.SchemaVersion,
			ExpectedSchema: "snapshot envelope {schema_version<=1, generated_at (RFC 3339 UTC), data}; manifest in either envelope or legacy shape",
			Availability:   "HTTP 200 with state ok | unavailable | invalid | degraded | disabled; stale data carries freshness.stale; never a fabricated value",
			Failure:        "a missing publication is state unavailable; a malformed manifest, unsupported schema or digest mismatch is invalid; a section from another generation than its manifest is degraded; no data is returned in those states",
		}
		if f == "rehabilitation" || f == "weighting" || f == "risk" || f == "execution" || f == "regime" || f == "fusion" || f == "leverage" || f == "decision-evaluation" || f == "replay" || f == "promotion" || f == "economics" || f == "campaign" || f == "release" {
			section := strings.TrimPrefix(info.Path, "/api/research/"+f+"/")
			section = strings.Replace(section, ":asset", "<ASSET>", 1)
			if src := research.SnapshotSource(f, strings.Replace(section, "<ASSET>", "BTC", 1)); src != "" {
				e.SourceSnapshot = research.ReportingDirName[f] + "/" + strings.Replace(src, "BTC", "<ASSET>", 1)
			} else {
				e.SourceSnapshot = research.ReportingDirName[f] + "/(per-item file selected by a validated identifier)"
			}
		}
		out = append(out, e)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Route+out[i].Method < out[j].Route+out[j].Method })
	return out
}

// The committed inventory must equal what the router actually registers. Regenerate with UPDATE_ROUTE_INVENTORY=1 go test ./cmd/server -run RouteInventory.
func TestRouteInventoryMatchesTheRouter(t *testing.T) {
	inv := buildInventory(t)
	seen := map[string]bool{}
	for _, e := range inv {
		k := e.Method + " " + e.Route
		if seen[k] {
			t.Fatalf("duplicate route %s", k)
		}
		seen[k] = true
		if e.Method != "GET" {
			t.Fatalf("research route %s must be GET-only", k)
		}
		if e.Feature != "research-lab" && e.Feature != "analytical-registry" && e.SourceSnapshot == "" {
			t.Fatalf("route %s has no source snapshot", k)
		}
	}
	counts := map[string]int{}
	for _, e := range inv {
		counts[e.Feature]++
	}
	// Every route under an engine's own prefix must be filed under that engine, never under the generic group because an older generator did not know it.
	for _, e := range inv {
		seg := strings.SplitN(strings.TrimPrefix(e.Route, "/api/research/"), "/", 2)[0]
		for feat, dir := range research.ReportingDirName {
			if (seg == feat || seg == dir) && e.Feature != feat && e.Feature != "research-lab" {
				t.Fatalf("route %s is filed under %q, expected %q", e.Route, e.Feature, feat)
			}
			if (seg == feat) && e.Feature == "research-lab" {
				t.Fatalf("route %s belongs to %q but is filed under the generic research-lab group", e.Route, feat)
			}
		}
	}
	doc := map[string]any{"release": "jev-central-brain-v3", "total_research_routes": len(inv), "counts": counts, "routes": inv}
	b, _ := json.MarshalIndent(doc, "", "  ")
	b = append(b, '\n')
	path := filepath.Join("..", "..", "deploy", "releases", "route-inventory-v3.json")
	if os.Getenv("UPDATE_ROUTE_INVENTORY") == "1" {
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, b, 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	have, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("route inventory missing; run with UPDATE_ROUTE_INVENTORY=1: %v", err)
	}
	if strings.ReplaceAll(string(have), "\r\n", "\n") != string(b) {
		t.Fatalf("deploy/releases/route-inventory-v3.json is out of date; regenerate with UPDATE_ROUTE_INVENTORY=1")
	}
}

// Every research route must also be in the token policy and refuse writes.
func TestEveryResearchRouteIsProtectedAndReadOnly(t *testing.T) {
	inv := buildInventory(t)
	r := researchTestRouter(t, &config.Config{APIToken: "s3cret"}, nil)
	for _, e := range inv {
		path := strings.NewReplacer(":id", "x", ":key", "x", ":asset", "BTC").Replace(e.Route)
		if rec := get(r, path, ""); rec.Code != 401 && rec.Code != 403 {
			t.Fatalf("GET %s without a token = %d, want 401/403", path, rec.Code)
		}
	}
}

// The released V2 inventory is a frozen record. The current router may add routes but must never remove or re-method one of them.
func TestRouteInventoryKeepsEveryV2Route(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "deploy", "releases", "route-inventory-v2.json"))
	if err != nil {
		t.Fatalf("v2 inventory: %v", err)
	}
	var v2 struct {
		Routes []RouteInventoryEntry `json:"routes"`
	}
	if err := json.Unmarshal(raw, &v2); err != nil {
		t.Fatal(err)
	}
	have := map[string]bool{}
	for _, e := range buildInventory(t) {
		have[e.Method+" "+e.Route] = true
	}
	for _, e := range v2.Routes {
		if !have[e.Method+" "+e.Route] {
			t.Fatalf("route %s %s was released in V2 and is no longer registered", e.Method, e.Route)
		}
	}
}
