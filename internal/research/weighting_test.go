package research

import (
	"net/url"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func weightingFixture(t *testing.T) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "weighting")
	if err := os.MkdirAll(filepath.Join(w, "history"), 0o755); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC().Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"files":[]}}`)
	put("policies.json", `{"schema_version":1,"generated_at":"`+now+`","items":[{"id":"central_replica@1","role":"incumbent","kind":"central_replica"},{"id":"recency_h24@1","role":"challenger","kind":"recency","verdict":"SHADOW_TESTING"}]}`)
	put("summary.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"mode":"SHADOW_ONLY","final":"x","sealed":true}}`)
	for _, name := range []string{"diagnostics", "netpaper", "integrations"} {
		put(name+".json", `{"schema_version":1,"generated_at":"`+now+`","data":{"label":"`+name+`","statistically_confirmed":false}}`)
	}
	put("history/BTC.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"asset":"BTC","points":[]}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestWeightingSectionsAreAllowlisted(t *testing.T) {
	s := weightingFixture(t)
	out, err := s.WeightingSection("summary")
	if err != nil || out.State != StateOK || out.Data["mode"] != "SHADOW_ONLY" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	if _, present := out.Data["final"]; present {
		t.Fatal("sealed field leaked")
	}
	for _, bad := range []string{"../manifest", "manifest", "", "models/x", "policies"} {
		if _, err := s.WeightingSection(bad); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
}

func TestWeightingDiagnosticsNetPaperAndIntegrationsAreServedReadOnly(t *testing.T) {
	s := weightingFixture(t)
	for _, name := range []string{"diagnostics", "netpaper", "integrations"} {
		out, err := s.WeightingSection(name)
		if err != nil || out.State != StateOK || out.Data["label"] != name || out.Data["statistically_confirmed"] != false {
			t.Fatalf("%s: %+v err=%v", name, out, err)
		}
	}
}

func TestWeightingHistoryOnlyForKnownAssets(t *testing.T) {
	s := weightingFixture(t)
	if out, err := s.WeightingHistory("btc"); err != nil || out.State != StateOK {
		t.Fatalf("btc: %+v %v", out, err)
	}
	for _, bad := range []string{"../x", "SOL", "", "BTC/../ETH"} {
		if _, err := s.WeightingHistory(bad); err == nil {
			t.Fatalf("asset %q must be refused", bad)
		}
	}
}

func TestWeightingListFiltersAndPages(t *testing.T) {
	s := weightingFixture(t)
	out, err := s.WeightingList("policies", url.Values{"role": {"challenger"}})
	if err != nil || out.Page.Total != 1 || out.Items[0]["id"] != "recency_h24@1" {
		t.Fatalf("unexpected: %+v %v", out, err)
	}
	out, _ = s.WeightingList("policies", url.Values{"limit": {"1"}})
	if out.Page.NextOffset == nil || len(out.Items) != 1 {
		t.Fatalf("paging broken: %+v", out.Page)
	}
	if _, err := s.WeightingList("policies", url.Values{"limit": {"0"}}); err == nil {
		t.Fatal("limit 0 must be rejected")
	}
	if _, err := s.WeightingList("secrets", nil); err == nil {
		t.Fatal("unknown collection must be refused")
	}
}

func TestWeightingUnpublishedIsExplicit(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	out, _ := s.WeightingSection("current")
	if out.State == StateOK || !out.Freshness.Stale || out.Message == "" {
		t.Fatalf("missing data must be explicit: %+v", out)
	}
}
