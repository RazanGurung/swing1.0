package research

import (
	"encoding/json"
	"path/filepath"
	"time"
)

// Promotion-controller snapshots are published by the isolated controller under <parent of Dir>/promotion. This service only reads them: it never starts, triggers, authorises, promotes or
// rolls back anything, and the request files the controller writes for Fusion live in a sub-directory this service never opens. Nothing it serves can reach Central Intelligence, any live paper
// portfolio, any decision, or Track A. There is deliberately no endpoint that edits a policy or overrides the controller.

var promotionSections = map[string]string{
	"summary":     "summary.json",
	"health":      "health.json",
	"knowledge":   "knowledge.json",
	"candidates":  "candidates.json",
	"evidence":    "evidence.json",
	"champions":   "champions.json",
	"rollbacks":   "rollbacks.json",
	"lineage":     "lineage.json",
	"improvement": "improvement.json",
	"audit":       "audit.json",
}

func (s *Service) promotionDir() string {
	if s.cfg.PromotionDir != "" {
		return s.cfg.PromotionDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "promotion")
	}
	return ""
}

func (s *Service) promotionFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.promotionDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.PromotionStaleAfter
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

// PromotionSection serves one document through a fixed allowlist of snapshot files. The document and the manifest must come from the same generation or nothing is shown.
func (s *Service) PromotionSection(name string) (ObjectResponse, error) {
	file, ok := promotionSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown promotion section")
	}
	res := s.loadConsistent(s.promotionDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.promotionFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The promotion controller has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out, nil
}
