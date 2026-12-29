package research

import (
	"encoding/json"
	"path/filepath"
	"time"
)

// Trade Economics snapshots are published by the isolated economics engine under <parent of Dir>/economics. This service only reads them: it never starts, triggers, activates or promotes
// anything, and the research-inbox sub-directory the engine writes proposals into is never opened. Nothing it serves can reach Central Intelligence, any live paper portfolio, any decision, or
// Track A. There is deliberately no endpoint that edits a policy, changes a mode or overrides the engine.

var economicsSections = map[string]string{
	"summary":        "summary.json",
	"health":         "health.json",
	"decisions":      "decisions.json",
	"expected-value": "expected_value.json",
	"calibration":    "calibration.json",
	"abstentions":    "abstentions.json",
	"mistakes":       "mistakes.json",
	"costs":          "costs.json",
	"comparisons":    "comparisons.json",
	"actions":        "actions.json",
	"challengers":    "challengers.json",
	"integration":    "integration.json",
	"provenance":     "provenance.json",
}

func (s *Service) economicsDir() string {
	if s.cfg.EconomicsDir != "" {
		return s.cfg.EconomicsDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "economics")
	}
	return ""
}

func (s *Service) economicsFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.economicsDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.EconomicsStaleAfter
	if t == nil {
		return Freshness{StaleAfterSeconds: int(stale / time.Second), Stale: true}
	}
	g := t.GeneratedAt
	age := s.now().Sub(g).Seconds()
	if age < 0 {
		age = 0
	}
	return Freshness{GeneratedAt: &g, AgeSeconds: &age, Stale: time.Duration(age*float64(time.Second)) > stale, StaleAfterSeconds: int(stale / time.Second)}
}

// EconomicsSection serves one document through a fixed allowlist of snapshot files. The document and the manifest must come from the same generation or nothing is shown.
func (s *Service) EconomicsSection(name string) (ObjectResponse, error) {
	file, ok := economicsSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown economics section")
	}
	res := s.loadConsistent(s.economicsDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.economicsFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The economics engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out, nil
}
