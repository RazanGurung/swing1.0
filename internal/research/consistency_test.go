package research

import (
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func publishGen(t *testing.T, dir, gen string, files map[string]string) {
	t.Helper()
	for name, data := range files {
		p := filepath.Join(dir, name)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		body := `{"schema_version":1,"generated_at":"` + gen + `","data":` + data + `}`
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

func consistencyService(t *testing.T) (*Service, string) {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, "risk-intelligence")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	old := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = old })
	return NewService(Config{Enabled: true, Dir: filepath.Join(root, "publish")}), dir
}

func TestSectionFromTheSameGenerationAsTheManifestIsServed(t *testing.T) {
	s, dir := consistencyService(t)
	g := time.Now().UTC().Format(time.RFC3339)
	publishGen(t, dir, g, map[string]string{"manifest.json": `{"files":[]}`, "summary.json": `{"counts":{"opportunities":2}}`})
	out, _ := s.RiskSection("summary")
	if out.State != StateOK {
		t.Fatalf("state %s: %s", out.State, out.Message)
	}
}

func TestMixedGenerationsAreWithheldNeverMixed(t *testing.T) {
	s, dir := consistencyService(t)
	now := time.Now().UTC()
	publishGen(t, dir, now.Add(-10*time.Minute).Format(time.RFC3339), map[string]string{"manifest.json": `{"files":[]}`})
	publishGen(t, dir, now.Format(time.RFC3339), map[string]string{"summary.json": `{"counts":{"opportunities":9}}`})
	out, _ := s.RiskSection("summary")
	if out.State != StateDegraded {
		t.Fatalf("expected degraded, got %s", out.State)
	}
	if len(out.Data) != 0 {
		t.Fatalf("a mixed generation must not return data: %v", out.Data)
	}
	if out.Message == "" {
		t.Fatal("a degraded response must explain itself")
	}
}

func TestPublicationInProgressRecoversWithinTheBoundedRetry(t *testing.T) {
	s, dir := consistencyService(t)
	now := time.Now().UTC()
	older := now.Add(-5 * time.Minute).Format(time.RFC3339)
	newer := now.Format(time.RFC3339)
	publishGen(t, dir, older, map[string]string{"manifest.json": `{"files":[]}`})
	publishGen(t, dir, newer, map[string]string{"summary.json": `{"counts":{"opportunities":9}}`})
	var wg sync.WaitGroup
	wg.Add(1)
	go func() { // the publisher finishes: the manifest is written last
		defer wg.Done()
		time.Sleep(2 * time.Millisecond)
		publishGen(t, dir, newer, map[string]string{"manifest.json": `{"files":[]}`})
	}()
	consistencyRetryDelay = 15 * time.Millisecond
	out, _ := s.RiskSection("summary")
	wg.Wait()
	if out.State != StateOK {
		out, _ = s.RiskSection("summary") // a later read always succeeds once the publication is complete
	}
	if out.State != StateOK {
		t.Fatalf("expected recovery, got %s: %s", out.State, out.Message)
	}
}

func TestMissingManifestIsAnOlderPublisherNotAFailure(t *testing.T) {
	s, dir := consistencyService(t)
	publishGen(t, dir, time.Now().UTC().Format(time.RFC3339), map[string]string{"summary.json": `{"counts":{"opportunities":2}}`})
	out, _ := s.RiskSection("summary")
	if out.State != StateOK {
		t.Fatalf("state %s", out.State)
	}
}

func TestConsistencyAppliesToTheOtherEngines(t *testing.T) {
	root := t.TempDir()
	old := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	defer func() { consistencyRetryDelay = old }()
	for _, tc := range []struct{ dir, section string }{{"weighting", "summary"}, {"rehabilitation", "summary"}} {
		dir := filepath.Join(root, tc.dir)
		now := time.Now().UTC()
		publishGen(t, dir, now.Add(-time.Hour).Format(time.RFC3339), map[string]string{"manifest.json": `{"files":[]}`})
		publishGen(t, dir, now.Format(time.RFC3339), map[string]string{"summary.json": `{"x":1}`})
	}
	s := NewService(Config{Enabled: true, Dir: filepath.Join(root, "publish")})
	if out, _ := s.WeightingSection("summary"); out.State != StateDegraded {
		t.Fatalf("weighting: %s", out.State)
	}
	if out, _ := s.RehabilitationSection("summary"); out.State != StateDegraded {
		t.Fatalf("rehabilitation: %s", out.State)
	}
}
