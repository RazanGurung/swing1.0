package research

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// Fixtures below mirror the manifests the Ubuntu engines publish (inspected read-only on 2026-12-29).

var mtick int64

// put writes a file and gives it a fresh modification time, so the read cache can never serve a stale copy of a same-size rewrite.
func put(t *testing.T, dir, name, body string) {
	t.Helper()
	p := filepath.Join(dir, name)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	at := time.Now().Add(time.Duration(atomic.AddInt64(&mtick, 1)) * time.Second)
	if err := os.Chtimes(p, at, at); err != nil {
		t.Fatal(err)
	}
}

func sha(b string) string { h := sha256.Sum256([]byte(b)); return hex.EncodeToString(h[:]) }

func section(gen, snap, data string) string {
	s := ""
	if snap != "" {
		s = `"snapshot_id":"` + snap + `",`
	}
	return `{"schema_version":1,` + s + `"generated_at":"` + gen + `","data":` + data + `}`
}

func legacyManifest(gen, snap, extra, files string) string {
	return `{"schema_version":1,"snapshot_id":"` + snap + `","generated_at":"` + gen + `","expires_at":"2099-01-01T00:00:00Z","mode":"ISOLATED_RESEARCH_ONLY","production_activation":false,"software":"leverage-engine-0.1.0","protocol":"leverage-protocol-v1","files":` + files + extra + `}`
}

func mfService(t *testing.T) (*Service, string) {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, "leverage-intelligence")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	old := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = old })
	return NewService(Config{Enabled: true, Dir: filepath.Join(root, "publish")}), dir
}

const g1, g2 = "2026-12-29T03:49:53Z", "2026-12-29T03:44:23Z"

func read(s *Service, dir, name string) loadResult { return s.loadConsistent(dir, name, false) }

func TestLegacyLeverageManifestIsParsedWithoutWarnings(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g1, "c29190", `,"light":true`, `["equity","health","summary"]`))
	put(t, dir, "summary.json", section(g1, "c29190", `{"a":1}`))
	m := s.loadIn(dir, "manifest.json", false, nil)
	if m.state != StateOK || m.snap == nil || m.snap.Manifest == nil {
		t.Fatalf("legacy manifest must parse: %s %s", m.state, m.message)
	}
	mi := m.snap.Manifest
	if mi.Format != manifestFormatLegacy || mi.SnapshotID != "c29190" || mi.Protocol != "leverage-protocol-v1" || mi.Software != "leverage-engine-0.1.0" || mi.Mode != "ISOLATED_RESEARCH_ONLY" || !mi.Light || mi.ExpiresAt == nil || mi.ProductionActivation == nil || *mi.ProductionActivation {
		t.Fatalf("metadata not retained: %+v", mi)
	}
	for _, f := range []string{"equity.json", "health.json", "summary.json"} {
		if _, ok := mi.Files[f]; !ok {
			t.Fatalf("stem %s not normalized to %s.json: %v", f, f, mi.Files)
		}
	}
	r := read(s, dir, "summary.json")
	if r.state != StateOK || r.integrity != IntegrityGeneration {
		t.Fatalf("got %s %q (%s)", r.state, r.integrity, r.message)
	}
}

func TestLightManifestLeavesOtherFilesCarriedForwardWithTheirOwnGeneration(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g1, "c29190", `,"light":true`, `["summary"]`))
	put(t, dir, "summary.json", section(g1, "c29190", `{"a":1}`))
	put(t, dir, "coverage.json", section(g2, "991b55", `{"b":2}`)) // older full publication
	r := read(s, dir, "coverage.json")
	if r.state != StateOK || r.integrity != integrityCarried {
		t.Fatalf("carried-forward file should be served: %s %q %s", r.state, r.integrity, r.message)
	}
	f := s.publicationFreshness(dir, r, time.Hour)
	if f.GeneratedAt == nil || !f.GeneratedAt.Equal(time.Date(2026, 12, 29, 3, 44, 23, 0, time.UTC)) {
		t.Fatalf("a carried-forward file must report its own generation, got %v", f.GeneratedAt)
	}
}

func TestLegacyDecisionEvaluationManifestAndDetailFiles(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", `{"schema_version":1,"snapshot_id":"23d30a","generated_at":"`+g1+`","expires_at":"2099-01-01T00:00:00Z","mode":"READ_ONLY_EVALUATION","production_activation":false,"software":"decision-evaluation-0.1.0","protocol":"decision-evaluation-protocol-v1","files":["decisions","summary"],"inbox_proposals":12}`)
	put(t, dir, "summary.json", section(g1, "23d30a", `{"n":1}`))
	put(t, dir, "detail/R-1.json", section("2026-12-28T20:13:43Z", "3518ee", `{"d":1}`)) // written once, older generation
	if r := read(s, dir, "summary.json"); r.state != StateOK {
		t.Fatalf("%s %s", r.state, r.message)
	}
	if r := read(s, dir, "detail/R-1.json"); r.state != StateOK || r.integrity != integrityCarried {
		t.Fatalf("detail file: %s %q %s", r.state, r.integrity, r.message)
	}
}

func TestModernEnvelopeManifestListAndDigestForms(t *testing.T) {
	s, dir := mfService(t)
	body := section(g1, "", `{"a":1}`)
	put(t, dir, "summary.json", body)
	for name, files := range map[string]string{
		"list":      `["summary.json"]`,
		"digest":    `{"summary.json":"` + sha(body) + `"}`,
		"prefixed":  `{"summary.json":"sha256:` + strings.ToUpper(sha(body)) + `"}`,
		"withbytes": fmt.Sprintf(`{"summary.json":{"sha256":"%s","bytes":%d}}`, sha(body), len(body)),
	} {
		put(t, dir, "manifest.json", `{"schema_version":1,"generated_at":"`+g1+`","data":{"files":`+files+`}}`)
		r := read(s, dir, "summary.json")
		want := IntegrityDigest
		if name == "list" {
			want = IntegrityGeneration
		}
		if r.state != StateOK || r.integrity != want {
			t.Fatalf("%s: %s %q (%s)", name, r.state, r.integrity, r.message)
		}
	}
}

func TestMissingManifestIsAnOlderPublisher(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "summary.json", section(g1, "", `{"a":1}`))
	r := read(s, dir, "summary.json")
	if r.state != StateOK || r.integrity != IntegrityNoManifest {
		t.Fatalf("%s %q", r.state, r.integrity)
	}
}

func TestUnreadableManifestIsNeverTreatedAsAbsent(t *testing.T) {
	cases := map[string]string{
		"empty":            ``,
		"invalid json":     `{"schema_version":1,`,
		"schema zero":      `{"schema_version":0,"generated_at":"` + g1 + `"}`,
		"schema too new":   `{"schema_version":99,"generated_at":"` + g1 + `"}`,
		"missing time":     `{"schema_version":1,"files":["summary"]}`,
		"invalid time":     `{"schema_version":1,"generated_at":"yesterday","files":["summary"]}`,
		"invalid expiry":   `{"schema_version":1,"generated_at":"` + g1 + `","expires_at":"soon"}`,
		"data not object":  `{"schema_version":1,"generated_at":"` + g1 + `","data":[1]}`,
		"traversal":        `{"schema_version":1,"generated_at":"` + g1 + `","files":["../../etc/passwd"]}`,
		"absolute":         `{"schema_version":1,"generated_at":"` + g1 + `","files":["/etc/passwd"]}`,
		"backslash":        `{"schema_version":1,"generated_at":"` + g1 + `","files":["a\\b"]}`,
		"traversal in env": `{"schema_version":1,"generated_at":"` + g1 + `","data":{"files":{"a/../../b.json":"` + strings.Repeat("a", 64) + `"}}}`,
		"bad digest":       `{"schema_version":1,"generated_at":"` + g1 + `","data":{"files":{"summary.json":"xyz"}}}`,
		"inventory scalar": `{"schema_version":1,"generated_at":"` + g1 + `","files":5}`,
	}
	for name, mf := range cases {
		t.Run(name, func(t *testing.T) {
			s, dir := mfService(t)
			put(t, dir, "summary.json", section(g1, "", `{"a":1}`))
			put(t, dir, "manifest.json", mf)
			r := read(s, dir, "summary.json")
			if r.state != StateInvalid || r.snap != nil {
				t.Fatalf("expected invalid with no data, got %s (%s)", r.state, r.message)
			}
			if r.integrity == IntegrityNoManifest {
				t.Fatal("an invalid manifest must not be equivalent to an absent one")
			}
		})
	}
}

func TestOversizedManifestIsRejected(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "summary.json", section(g1, "", `{"a":1}`))
	put(t, dir, "manifest.json", `{"schema_version":1,"generated_at":"`+g1+`","pad":"`+strings.Repeat("x", maxSnapshotBytes+10)+`"}`)
	if r := read(s, dir, "summary.json"); r.state != StateInvalid {
		t.Fatalf("got %s", r.state)
	}
}

func TestSymlinkedManifestOrSectionIsRefused(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "real.json", section(g1, "", `{"a":1}`))
	if err := os.Symlink(filepath.Join(dir, "real.json"), filepath.Join(dir, "summary.json")); err != nil {
		t.Skip("symlinks unavailable: ", err)
	}
	if r := read(s, dir, "summary.json"); r.state == StateOK {
		t.Fatal("a symlinked section must not be served")
	}
	put(t, dir, "plain.json", section(g1, "", `{"a":1}`))
	put(t, dir, "m.json", `{"schema_version":1,"generated_at":"`+g1+`"}`)
	if err := os.Symlink(filepath.Join(dir, "m.json"), filepath.Join(dir, "manifest.json")); err != nil {
		t.Skip(err)
	}
	if r := read(s, dir, "plain.json"); r.state != StateInvalid {
		t.Fatalf("a symlinked manifest must be invalid, got %s", r.state)
	}
}

func TestGenerationAndSnapshotIDMismatchesAreWithheld(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g1, "aaaa", ``, `["summary"]`))
	put(t, dir, "summary.json", section(g2, "aaaa", `{"a":1}`))
	if r := read(s, dir, "summary.json"); r.state != StateDegraded || r.snap != nil {
		t.Fatalf("generation mismatch: %s", r.state)
	}
	put(t, dir, "summary.json", section(g1, "bbbb", `{"a":1}`))
	r := read(s, dir, "summary.json")
	if r.state != StateDegraded || r.snap != nil || !strings.Contains(r.message, "snapshot ids") {
		t.Fatalf("snapshot id mismatch: %s %s", r.state, r.message)
	}
}

func TestDigestMismatchIsRejectedAndMatchIsVerified(t *testing.T) {
	s, dir := mfService(t)
	body := section(g1, "", `{"a":1}`)
	put(t, dir, "summary.json", body)
	put(t, dir, "manifest.json", `{"schema_version":1,"generated_at":"`+g1+`","data":{"files":{"summary.json":"`+sha("something else")+`"}}}`)
	if r := read(s, dir, "summary.json"); r.state != StateInvalid || r.snap != nil {
		t.Fatalf("digest mismatch: %s", r.state)
	}
	put(t, dir, "manifest.json", `{"schema_version":1,"generated_at":"`+g1+`","data":{"files":{"summary.json":"`+sha(body)+`"}}}`)
	if r := read(s, dir, "summary.json"); r.state != StateOK || r.integrity != IntegrityDigest {
		t.Fatalf("matching digest: %s %q", r.state, r.integrity)
	}
}

func TestUnlistedTopLevelFileInAFullPublicationIsRefused(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g1, "aaaa", ``, `["summary"]`))
	put(t, dir, "other.json", section(g1, "aaaa", `{"a":1}`))
	if r := read(s, dir, "other.json"); r.state != StateInvalid || r.snap != nil {
		t.Fatalf("got %s", r.state)
	}
}

func TestExpiredManifestIsServedButMarkedStale(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", `{"schema_version":1,"snapshot_id":"aaaa","generated_at":"`+g1+`","expires_at":"`+g1+`","files":["summary"]}`)
	put(t, dir, "summary.json", section(g1, "aaaa", `{"a":1}`))
	s.now = func() time.Time { return time.Date(2026, 12, 29, 3, 50, 0, 0, time.UTC) }
	r := read(s, dir, "summary.json")
	if r.state != StateOK || !r.expired {
		t.Fatalf("expired publication should be served and flagged: %s expired=%v", r.state, r.expired)
	}
	if f := s.publicationFreshness(dir, r, 12*time.Hour); !f.Stale || !f.Expired {
		t.Fatalf("freshness must show expiry: %+v", f)
	}
}

func TestReplacementDuringReadRetriesThenRecovers(t *testing.T) {
	s, dir := mfService(t)
	consistencyRetryDelay = 30 * time.Millisecond
	put(t, dir, "manifest.json", legacyManifest(g2, "old", ``, `["summary"]`))
	put(t, dir, "summary.json", section(g1, "new", `{"a":1}`)) // section already replaced, manifest not yet
	go func() {
		time.Sleep(10 * time.Millisecond)
		put(t, dir, "manifest.json", legacyManifest(g1, "new", ``, `["summary"]`))
	}()
	if r := read(s, dir, "summary.json"); r.state != StateOK {
		t.Fatalf("bounded retry should have caught the completed replacement: %s %s", r.state, r.message)
	}
}

func TestRecoveryAfterAWithheldPublication(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g2, "old", ``, `["summary"]`))
	put(t, dir, "summary.json", section(g1, "new", `{"a":1}`))
	if r := read(s, dir, "summary.json"); r.state != StateDegraded {
		t.Fatalf("got %s", r.state)
	}
	put(t, dir, "manifest.json", legacyManifest(g1, "new", ``, `["summary"]`))
	if r := read(s, dir, "summary.json"); r.state != StateOK {
		t.Fatalf("must recover by itself once the manifest catches up: %s", r.state)
	}
}

func TestSectionEndpointsReportIntegrityAndNeverEnvelopeWarnings(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", legacyManifest(g1, "aaaa", `,"light":true`, `["summary"]`))
	put(t, dir, "summary.json", section(g1, "aaaa", `{"a":1}`))
	out, err := s.LeverageSection("summary", url.Values{})
	if err != nil || out.State != StateOK {
		t.Fatalf("%v %s %s", err, out.State, out.Message)
	}
	if out.Freshness.Integrity != IntegrityGeneration || out.Freshness.GeneratedAt == nil {
		t.Fatalf("freshness: %+v", out.Freshness)
	}
}

func TestEnvelopeEnginesWithPerFileSnapshotIDsAreNotRejectedForDifferingIDs(t *testing.T) {
	s, dir := mfService(t)
	put(t, dir, "manifest.json", `{"schema_version":1,"snapshot_id":"manifest-level","generated_at":"`+g1+`","data":{"files":["summary.json"]}}`)
	put(t, dir, "summary.json", section(g1, "this-file-only", `{"a":1}`))
	if r := read(s, dir, "summary.json"); r.state != StateOK {
		t.Fatalf("per-file snapshot ids are normal for envelope manifests: %s %s", r.state, r.message)
	}
}
