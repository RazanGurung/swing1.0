package research

import (
	"net/url"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func rehabFixture(t *testing.T) (*Service, string) {
	t.Helper()
	dir := t.TempDir()
	reh := filepath.Join(dir, "rehabilitation")
	if err := os.MkdirAll(filepath.Join(reh, "models"), 0o755); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC().Format(time.RFC3339)
	w := func(name, body string) {
		if err := os.WriteFile(filepath.Join(reh, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	w("manifest.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"files":[]}}`)
	w("models.json", `{"schema_version":1,"generated_at":"`+now+`","items":[{"id":"ml-direction-btc:combined","asset":"BTC","classification":"UNDERPERFORMING"},{"id":"analytical-structure-eth","asset":"ETH","classification":"HEALTHY"}]}`)
	w("candidates.json", `{"schema_version":1,"generated_at":"`+now+`","items":[{"id":"R-1","parent":"ml-direction-btc:combined","verdict":"HISTORICAL_SCREEN_FAILED"}]}`)
	w("summary.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"models":2,"final":"x","sealed":true}}`)
	w("models/ml-direction-btc_combined.json", `{"schema_version":1,"generated_at":"`+now+`","data":{"id":"ml-direction-btc:combined"}}`)
	s := NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
	return s, reh
}

func TestRehabilitationListFiltersAndPages(t *testing.T) {
	s, _ := rehabFixture(t)
	out, err := s.RehabilitationList("models", url.Values{"asset": {"BTC"}})
	if err != nil || out.State != StateOK || out.Page.Total != 1 || out.Items[0]["id"] != "ml-direction-btc:combined" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	out, _ = s.RehabilitationList("models", url.Values{"limit": {"1"}})
	if out.Page.NextOffset == nil || len(out.Items) != 1 {
		t.Fatalf("paging broken: %+v", out.Page)
	}
	if _, err := s.RehabilitationList("models", url.Values{"limit": {"0"}}); err == nil {
		t.Fatal("limit 0 must be rejected")
	}
	if _, err := s.RehabilitationList("other", nil); err == nil {
		t.Fatal("unknown collection must be rejected")
	}
}

func TestRehabilitationModelDetailAllowlist(t *testing.T) {
	s, _ := rehabFixture(t)
	out, err := s.RehabilitationModel("ml-direction-btc:combined")
	if err != nil || out.State != StateOK || out.Data["id"] != "ml-direction-btc:combined" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	for _, bad := range []string{"../manifest", "..%2fmanifest", "a/b", "", "unknown-id"} {
		if _, err := s.RehabilitationModel(bad); err == nil {
			t.Fatalf("id %q must be refused", bad)
		}
	}
}

func TestRehabilitationUnpublishedAndSealed(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	out, _ := s.RehabilitationSection("summary")
	if out.State == StateOK || !out.Freshness.Stale || out.Message == "" {
		t.Fatalf("missing data must be explicit: %+v", out)
	}
	if lr, _ := s.RehabilitationList("models", nil); len(lr.Items) != 0 || lr.State == StateOK {
		t.Fatalf("missing list must be empty/unavailable: %+v", lr)
	}
	s2, _ := rehabFixture(t)
	sum, _ := s2.RehabilitationSection("summary")
	if _, present := sum.Data["final"]; present {
		t.Fatal("sealed field leaked")
	}
	if _, err := s2.RehabilitationSection("../x"); err == nil {
		t.Fatal("unknown section must be refused")
	}
}
