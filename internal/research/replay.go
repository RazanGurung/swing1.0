package research

import (
	"encoding/json"
	"path/filepath"
)

// Historical Replay snapshots are published by the isolated replay engine under <parent of Dir>/replay. This service only reads them: it never starts, triggers or alters the
// engine, and nothing it serves can reach Central Intelligence, any live paper portfolio, any decision, or Track A. Every document is HISTORICAL RESEARCH ONLY.

var replaySections = map[string]string{
	"summary": "summary.json", "coverage": "coverage.json", "experiments": "experiments.json", "parity": "parity.json", "verification": "verification.json", "incidents": "incidents.json",
}

func (s *Service) replayDir() string {
	if s.cfg.ReplayDir != "" {
		return s.cfg.ReplayDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "replay")
	}
	return ""
}

func (s *Service) replayFreshness(fallback loadResult) Freshness {
	return s.publicationFreshness(s.replayDir(), fallback, s.cfg.ReplayStaleAfter)
}

// ReplaySection serves one document through a fixed allowlist of snapshot files. The document and the manifest must come from the same generation or nothing is shown.
func (s *Service) ReplaySection(name string) (ObjectResponse, error) {
	file, ok := replaySections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown replay section")
	}
	res := s.loadConsistent(s.replayDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.replayFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The historical replay engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out, nil
}
