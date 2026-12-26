package research

import (
	"encoding/json"
	"path/filepath"
	"time"
)

// Risk, Leverage and Capital Allocation Intelligence (ARLCA) snapshots are published by the isolated risk engine under
// <parent of Dir>/risk-intelligence. This service only reads them: it never starts, triggers or alters the engine, and nothing
// it serves can reach Central Intelligence's paper trading, leverage or sizing. Every document is shadow research.

var riskSections = map[string]string{
	"status": "status.json", "summary": "summary.json", "current": "current-risk.json", "leverage": "leverage.json",
	"allocation": "allocation.json", "portfolios": "portfolios.json", "drawdown": "drawdown.json", "comparisons": "comparisons.json",
	"learning": "learning.json", "incidents": "incidents.json", "trades": "trades.json", "integration": "integration/central-risk-shadow.json",
}

func (s *Service) riskDir() string {
	if s.cfg.RiskDir != "" {
		return s.cfg.RiskDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "risk-intelligence")
	}
	return ""
}

func (s *Service) riskFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.riskDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.RiskStaleAfter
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

func (s *Service) riskObject(file string) ObjectResponse {
	res := s.loadConsistent(s.riskDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.riskFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The risk and capital allocation engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out
}

// RiskSection serves the single-document endpoints through a fixed allowlist of snapshot files.
func (s *Service) RiskSection(name string) (ObjectResponse, error) {
	file, ok := riskSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown risk section")
	}
	return s.riskObject(file), nil
}
