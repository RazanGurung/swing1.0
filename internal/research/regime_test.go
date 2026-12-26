package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func regimeFixture(t *testing.T, age time.Duration, withSections bool) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "regime")
	if err := os.MkdirAll(w, 0o755); err != nil {
		t.Fatal(err)
	}
	at := time.Now().UTC().Add(-age).Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"files":{}}}`)
	if withSections {
		put("summary.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"SHADOW_ONLY","conclusion":{"status":"INSUFFICIENT_EVIDENCE"}}}`)
		put("current.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"assets":{}}}`)
	}
	put("labels.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"assets":{}}}`)
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestRegimeSectionsAreAllowlisted(t *testing.T) {
	s := regimeFixture(t, time.Minute, true)
	out, err := s.RegimeSection("summary")
	if err != nil || out.State != StateOK || out.Data["mode"] != "SHADOW_ONLY" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	for _, bad := range []string{"labels", "secret", "../secret", "manifest", ""} {
		if _, err := s.RegimeSection(bad); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
}

func TestRegimeLabelsContractIsNotServedToTheBrowser(t *testing.T) {
	for name, file := range regimeSections {
		if file == "labels.json" || file == "manifest.json" {
			t.Fatalf("section %s must not serve %s", name, file)
		}
	}
}

func TestRegimeStaleMissingAndMixedGenerationsAreVisible(t *testing.T) {
	stale, _ := regimeFixture(t, 6*time.Hour, true).RegimeSection("summary")
	if !stale.Freshness.Stale {
		t.Fatal("a 6 hour old snapshot must be reported stale (limit 5h30m)")
	}
	fresh, _ := regimeFixture(t, 3*time.Hour, true).RegimeSection("summary")
	if fresh.Freshness.Stale {
		t.Fatal("labels change once per 4h candle: a 3 hour old publication is not stale")
	}
	miss, _ := regimeFixture(t, time.Minute, false).RegimeSection("timeline")
	if miss.State != StateUnavailable || miss.Message == "" || len(miss.Data) != 0 {
		t.Fatalf("missing document must be unavailable with a reason and no invented data: %+v", miss)
	}
	// a section from a different publication than the manifest is degraded, never mixed into the page
	s := regimeFixture(t, time.Minute, true)
	old := time.Now().UTC().Add(-time.Hour).Format(time.RFC3339)
	if err := os.WriteFile(filepath.Join(s.regimeDir(), "current.json"), []byte(`{"schema_version":1,"generated_at":"`+old+`","data":{"assets":{}}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	prevDelay := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = prevDelay })
	got, _ := s.RegimeSection("current")
	if got.State != StateDegraded || len(got.Data) != 0 {
		t.Fatalf("mixed generation must be degraded with no data: %+v", got)
	}
}
