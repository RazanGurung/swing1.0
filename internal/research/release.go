package research

import (
	"encoding/json"
	"path/filepath"
)

// The installed-release receipt is written by the deployment tooling (deploy/deployment_state.py) under <parent of Dir>/release when a release is activated. This service only reads it:
// it never compares the installation with GitHub, never needs a GitHub credential and never writes. A missing receipt is state unavailable, never a guessed release.

var releaseSections = map[string]string{
	"installed": "installed-release.json",
}

func (s *Service) releaseDir() string {
	if s.cfg.ReleaseDir != "" {
		return s.cfg.ReleaseDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "release")
	}
	return ""
}

func (s *Service) releaseFreshness(fallback loadResult) Freshness {
	return s.publicationFreshness(s.releaseDir(), fallback, s.cfg.ReleaseStaleAfter)
}

// ReleaseSection serves one document through a fixed allowlist of receipt files. The document and the manifest must come from the same generation or nothing is shown.
func (s *Service) ReleaseSection(name string) (ObjectResponse, error) {
	file, ok := releaseSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown release section")
	}
	res := s.loadConsistent(s.releaseDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.releaseFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "No installed-release receipt has been written yet (the deployment tooling writes it on activation)."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out, nil
}
