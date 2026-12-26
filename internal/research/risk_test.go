package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func riskFixture(t *testing.T, age time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "risk-intelligence")
	if err := os.MkdirAll(filepath.Join(w, "integration"), 0o755); err != nil {
		t.Fatal(err)
	}
	at := time.Now().UTC().Add(-age).Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"files":[]}}`)
	put("summary.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"SHADOW_ONLY","sealed":true,"final":"x","counts":{"opportunities":2}}}`)
	put("current-risk.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"decisions":[{"asset":"BTC","leverage":0}]}}`)
	put("integration/central-risk-shadow.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"SHADOW_ONLY","production_activation":false}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestRiskSectionsAreAllowlisted(t *testing.T) {
	s := riskFixture(t, time.Minute)
	out, err := s.RiskSection("summary")
	if err != nil || out.State != StateOK || out.Data["mode"] != "SHADOW_ONLY" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	if _, present := out.Data["final"]; present {
		t.Fatal("sealed field leaked")
	}
	for _, bad := range []string{"../manifest", "manifest", "", "integration/central-risk-shadow", "models", "current-risk"} {
		if _, err := s.RiskSection(bad); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
}

func TestRiskCurrentAndIntegrationMapToTheirFiles(t *testing.T) {
	s := riskFixture(t, time.Minute)
	cur, err := s.RiskSection("current")
	if err != nil || cur.State != StateOK || cur.Data["decisions"] == nil {
		t.Fatalf("current: %+v err=%v", cur, err)
	}
	in, err := s.RiskSection("integration")
	if err != nil || in.Data["production_activation"] != false {
		t.Fatalf("integration: %+v err=%v", in, err)
	}
}

func TestRiskMissingDocumentIsUnavailableNotZero(t *testing.T) {
	s := riskFixture(t, time.Minute)
	out, err := s.RiskSection("leverage")
	if err != nil {
		t.Fatal(err)
	}
	if out.State != StateUnavailable || len(out.Data) != 0 {
		t.Fatalf("a missing document must be unavailable and empty, got %+v", out)
	}
}

func TestRiskStaleSnapshotIsFlagged(t *testing.T) {
	s := riskFixture(t, 3*time.Hour)
	out, err := s.RiskSection("summary")
	if err != nil || !out.Freshness.Stale {
		t.Fatalf("an old snapshot must be flagged stale: %+v err=%v", out.Freshness, err)
	}
	fresh, _ := riskFixture(t, time.Minute).RiskSection("summary")
	if fresh.Freshness.Stale {
		t.Fatal("a fresh snapshot must not be stale")
	}
}

func TestRiskDisabledServiceServesNothing(t *testing.T) {
	out, err := NewService(Config{}).RiskSection("summary")
	if err != nil || out.State != StateDisabled {
		t.Fatalf("disabled service: %+v err=%v", out, err)
	}
}
