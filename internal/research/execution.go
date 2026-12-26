package research

import (
	"encoding/json"
	"path/filepath"
	"regexp"
	"time"
)

// Entry & Exit Intelligence snapshots are published by the isolated execution engine under <parent of Dir>/execution-intelligence.
// This service only reads them: it never starts, triggers or alters the engine, and nothing it serves can reach Central Intelligence's
// paper trading, leverage, sizing, entries or exits. Every document is shadow research.

var executionSections = map[string]string{
	"status": "status.json", "summary": "summary.json", "opportunities": "opportunities.json", "entries": "entries.json", "exits": "exits.json",
	"positions": "positions.json", "simulations": "simulations.json", "policies": "policies.json", "portfolios": "portfolios.json",
	"comparisons": "comparisons.json", "learning": "learning.json", "incidents": "incidents.json", "trades": "trades/index.json",
	"integration": "integration/central-execution-shadow.json", "risk-outcomes": "integration/risk-outcomes.json",
}

// A trade key is "<ASSET>-<epoch ms>"; nothing else can name a file, so no path can be composed from a request.
var executionTradeKey = regexp.MustCompile(`^(BTC|ETH)-[0-9]{10,16}$`)

func (s *Service) executionDir() string {
	if s.cfg.ExecutionDir != "" {
		return s.cfg.ExecutionDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "execution-intelligence")
	}
	return ""
}

func (s *Service) executionFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.executionDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.ExecutionStaleAfter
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

func (s *Service) executionObject(file string) ObjectResponse {
	res := s.loadConsistent(s.executionDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.executionFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The entry and exit intelligence engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out
}

// ExecutionSection serves the single-document endpoints through a fixed allowlist of snapshot files.
func (s *Service) ExecutionSection(name string) (ObjectResponse, error) {
	file, ok := executionSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown execution section")
	}
	return s.executionObject(file), nil
}

// ExecutionTrade serves one published trade replay. The key is validated against a strict pattern before any file name is built.
func (s *Service) ExecutionTrade(key string) (ObjectResponse, error) {
	if !executionTradeKey.MatchString(key) {
		return ObjectResponse{}, badQuery("invalid trade key")
	}
	return s.executionObject("trades/" + key + ".json"), nil
}
