package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func campaignFixture(t *testing.T, age, sectionAge time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "campaign")
	if err := os.MkdirAll(filepath.Join(w, "batches"), 0o755); err != nil {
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
	for _, f := range campaignSections {
		put(f, `{"schema_version":1,"generated_at":"`+sat+`","data":{"batches_total":10}}`)
	}
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	put(filepath.Join("batches", "b1.json"), `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestCampaignSectionsAreAllowlisted(t *testing.T) {
	s := campaignFixture(t, time.Minute, time.Minute)
	for name := range campaignSections {
		if out, err := s.CampaignSection(name); err != nil || out.State != StateOK {
			t.Fatalf("%s: %v %+v", name, err, out)
		}
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "batches/b1", "", "summary.json"} {
		if _, err := s.CampaignSection(bad); err == nil {
			t.Fatalf("%q must be refused", bad)
		}
	}
}

func TestCampaignNeverMixesGenerationsAndIsUnavailableWhenAbsent(t *testing.T) {
	s := campaignFixture(t, time.Minute, 2*time.Hour)
	if out, _ := s.CampaignSection("summary"); out.State != StateDegraded || len(out.Data) != 0 {
		t.Fatalf("a section older than its manifest must be refused: %+v", out)
	}
	s = NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	if out, err := s.CampaignSection("summary"); err != nil || out.State != StateUnavailable || len(out.Data) != 0 {
		t.Fatalf("%v %+v", err, out)
	}
}
