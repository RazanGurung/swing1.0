package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func replayFixture(t *testing.T, age time.Duration, sectionAge time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "replay")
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
	for _, f := range replaySections {
		put(f, `{"schema_version":1,"generated_at":"`+sat+`","data":{"mode":"HISTORICAL_RESEARCH_ONLY","state":"OK"}}`)
	}
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestReplaySectionsAreAllowlisted(t *testing.T) {
	s := replayFixture(t, time.Minute, time.Minute)
	for name := range replaySections {
		out, err := s.ReplaySection(name)
		if err != nil || out.State != StateOK || out.Data["mode"] != "HISTORICAL_RESEARCH_ONLY" {
			t.Fatalf("%s: %v %+v", name, err, out)
		}
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "", "summary.json", "experiments/../secret"} {
		if _, err := s.ReplaySection(bad); err == nil {
			t.Fatalf("%q must be refused", bad)
		}
	}
}

func TestReplayIsStaleOnlyAfterTwoDaysAndNeverMixesGenerations(t *testing.T) {
	s := replayFixture(t, 30*time.Hour, 30*time.Hour)
	out, _ := s.ReplaySection("summary")
	if out.Freshness.Stale {
		t.Fatalf("a 30 hour old replay publication is not stale: %+v", out.Freshness)
	}
	s = replayFixture(t, 3*24*time.Hour, 3*24*time.Hour)
	out, _ = s.ReplaySection("summary")
	if !out.Freshness.Stale {
		t.Fatalf("a three day old publication must be reported stale")
	}
	s = replayFixture(t, time.Minute, 2*time.Hour)
	out, _ = s.ReplaySection("summary")
	if out.State != StateDegraded || len(out.Data) != 0 {
		t.Fatalf("a section older than its manifest must be refused, not shown: %+v", out)
	}
}

func TestReplayWithoutAPublicationIsUnavailableNotEmptyData(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join(t.TempDir(), "publish")})
	out, err := s.ReplaySection("summary")
	if err != nil || out.State != StateUnavailable || out.Message == "" || len(out.Data) != 0 {
		t.Fatalf("%v %+v", err, out)
	}
	off := NewService(Config{Enabled: false})
	out, _ = off.ReplaySection("summary")
	if out.State != StateDisabled {
		t.Fatalf("a disabled Research Lab must say so: %+v", out)
	}
}
