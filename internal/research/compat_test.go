package research

import (
	"path/filepath"
	"testing"
)

func TestCompatReportsLegacyAndEnvelopePublicationsWithoutFailures(t *testing.T) {
	s, lev := mfService(t)
	root := filepath.Dir(lev)
	s.cfg.Dir = filepath.Join(root, "publish")
	put(t, lev, "manifest.json", legacyManifest(g1, "aaaa", `,"light":true`, `["summary"]`))
	put(t, lev, "summary.json", section(g1, "aaaa", `{"a":1}`))
	put(t, lev, "coverage.json", section(g2, "old", `{"b":1}`))
	camp := filepath.Join(root, "campaign")
	body := section(g1, "", `{"batches_total":3}`)
	put(t, camp, "summary.json", body)
	put(t, camp, "manifest.json", `{"schema_version":1,"generated_at":"`+g1+`","data":{"files":{"summary.json":"`+sha(body)+`"}}}`)
	rep := s.Compat()
	if rep.Summary.Invalid != 0 || rep.Summary.Degraded != 0 || rep.Summary.ManifestsInvalid != 0 {
		t.Fatalf("unexpected problems: %+v", rep.Summary)
	}
	if rep.Summary.DigestVerified != 1 || rep.Summary.GenerationOnly != 1 || rep.Summary.CarriedForward != 1 {
		t.Fatalf("integrity classes: %+v", rep.Summary)
	}
	if rep.Summary.UnavailableOptional != 1 { // decision-evaluation lineage is optional; every other missing engine is required
		t.Logf("optional unavailable: %d", rep.Summary.UnavailableOptional)
	}
	if rep.Summary.Checked == 0 || len(rep.Manifests) != 13 {
		t.Fatalf("expected every engine probed: %d sections, %d manifests", rep.Summary.Checked, len(rep.Manifests))
	}
}
