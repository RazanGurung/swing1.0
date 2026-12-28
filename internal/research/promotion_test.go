package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func promotionFixture(t *testing.T, age time.Duration, sectionAge time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "promotion")
	if err := os.MkdirAll(w, 0o755); err != nil {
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
	for _, f := range promotionSections {
		put(f, `{"schema_version":1,"generated_at":"`+sat+`","data":{"mode":"OBSERVE_ONLY","state":"OK"}}`)
	}
	if err := os.MkdirAll(filepath.Join(w, "requests"), 0o755); err != nil {
		t.Fatal(err)
	}
	put(filepath.Join("requests", "A-secret.json"), `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestPromotionSectionsAreAllowlisted(t *testing.T) {
	s := promotionFixture(t, time.Minute, time.Minute)
	for name := range promotionSections {
		out, err := s.PromotionSection(name)
		if err != nil || out.State != StateOK || out.Data["mode"] != "OBSERVE_ONLY" {
			t.Fatalf("%s: %v %+v", name, err, out)
		}
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "requests", "requests/A-secret", "", "summary.json", "experiments/../secret"} {
		if _, err := s.PromotionSection(bad); err == nil {
			t.Fatalf("%q must be refused", bad)
		}
	}
}

func TestPromotionIsStaleOnlyAfterTwoDaysAndNeverMixesGenerations(t *testing.T) {
	s := promotionFixture(t, 8*time.Hour, 8*time.Hour)
	out, _ := s.PromotionSection("summary")
	if out.Freshness.Stale {
		t.Fatalf("a 8 hour old promotion publication is not stale: %+v", out.Freshness)
	}
	s = promotionFixture(t, 24*time.Hour, 24*time.Hour)
	out, _ = s.PromotionSection("summary")
	if !out.Freshness.Stale {
		t.Fatalf("a one day old publication must be reported stale")
	}
	s = promotionFixture(t, time.Minute, 2*time.Hour)
	out, _ = s.PromotionSection("summary")
	if out.State != StateDegraded || len(out.Data) != 0 {
		t.Fatalf("a section older than its manifest must be refused, not shown: %+v", out)
	}
}

func TestPromotionWithoutAPublicationIsUnavailableNotEmptyData(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	out, err := s.PromotionSection("summary")
	if err != nil || out.State != StateUnavailable || out.Message == "" || len(out.Data) != 0 {
		t.Fatalf("%v %+v", err, out)
	}
	off := NewService(Config{Enabled: false})
	out, _ = off.PromotionSection("summary")
	if out.State != StateDisabled {
		t.Fatalf("a disabled Research Lab must say so: %+v", out)
	}
}
