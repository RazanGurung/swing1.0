package research

import (
	"encoding/json"
	"path/filepath"
	"time"
)

// Market Regime Intelligence snapshots are published by the isolated regime engine under <parent of Dir>/regime. This service only reads them: it never starts,
// triggers or alters the engine, and nothing it serves can reach Central Intelligence's decisions, weights, leverage, sizing, entries or exits. Every document is
// shadow research. labels.json (the large machine contract read by the sibling engines) is deliberately not served to the browser.

var regimeSections = map[string]string{
	"summary": "summary.json", "current": "current.json", "timeline": "timeline.json", "transitions": "transitions.json", "forecasts": "forecasts.json",
	"taxonomy": "versions.json", "models": "model-context.json", "risk": "risk-context.json", "execution": "execution-context.json", "trades": "performance.json",
	"learning": "learning.json", "experiments": "experiments.json", "evaluation": "evaluation.json", "versions": "versions.json", "integrations": "integrations.json",
	"health": "health.json",
}

func (s *Service) regimeDir() string {
	if s.cfg.RegimeDir != "" {
		return s.cfg.RegimeDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "regime")
	}
	return ""
}

func (s *Service) regimeFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.regimeDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.RegimeStaleAfter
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

func (s *Service) regimeObject(file string) ObjectResponse {
	res := s.loadConsistent(s.regimeDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.regimeFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "Market Regime Intelligence has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out
}

// RegimeSection serves the single-document endpoints through a fixed allowlist of snapshot files.
func (s *Service) RegimeSection(name string) (ObjectResponse, error) {
	file, ok := regimeSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown regime section")
	}
	return s.regimeObject(file), nil
}
