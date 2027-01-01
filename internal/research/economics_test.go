package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func economicsFixture(t *testing.T, age time.Duration, sectionAge time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "economics")
	if err := os.MkdirAll(filepath.Join(w, "research-inbox"), 0o755); err != nil {
		t.Fatal(err)
	}
	at := time.Now().UTC().Add(-age).Format(time.RFC3339)
	sat := time.Now().UTC().Add(-sectionAge).Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"files":{}}}`)
	for _, f := range economicsSections {
		put(f, `{"schema_version":1,"generated_at":"`+sat+`","data":{"mode":"OBSERVE_ONLY"}}`)
	}
	put(filepath.Join("research-inbox", "C-secret.json"), `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestEconomicsSectionsAreAllowlisted(t *testing.T) {
	s := economicsFixture(t, time.Minute, time.Minute)
	for name := range economicsSections {
		out, err := s.EconomicsSection(name)
		if err != nil || out.State != StateOK || out.Data["mode"] != "OBSERVE_ONLY" {
			t.Fatalf("%s: %v %+v", name, err, out)
		}
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "research-inbox", "research-inbox/C-secret", "", "summary.json", "expected_value"} {
		if _, err := s.EconomicsSection(bad); err == nil {
			t.Fatalf("%q must be refused", bad)
		}
	}
}

func TestEconomicsNeverMixesGenerationsAndReportsStaleness(t *testing.T) {
	s := economicsFixture(t, 24*time.Hour, 24*time.Hour)
	if out, _ := s.EconomicsSection("summary"); !out.Freshness.Stale {
		t.Fatalf("a day old publication must be stale")
	}
	s = economicsFixture(t, time.Minute, 2*time.Hour)
	if out, _ := s.EconomicsSection("summary"); out.State != StateDegraded || len(out.Data) != 0 {
		t.Fatalf("a section older than its manifest must be refused: %+v", out)
	}
}

func TestEconomicsWithoutAPublicationIsUnavailableNotEmptyData(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	out, err := s.EconomicsSection("summary")
	if err != nil || out.State != StateUnavailable || out.Message == "" || len(out.Data) != 0 {
		t.Fatalf("%v %+v", err, out)
	}
	if out, _ := NewService(Config{Enabled: false}).EconomicsSection("summary"); out.State != StateDisabled {
		t.Fatalf("disabled must say so: %+v", out)
	}
}
