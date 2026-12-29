package research

import (
	"encoding/json"
	"path/filepath"
)

// Historical-campaign snapshots are published by a read-only exporter under <parent of Dir>/campaign. This service only reads them: it never starts, pauses or alters the campaign, never opens its database or batch files, Nothing it serves can reach Central Intelligence, any live paper portfolio, any decision, or
// Track A. There is deliberately no endpoint that edits a policy, changes a mode or overrides the engine.

var campaignSections = map[string]string{
	"summary":  "summary.json",
	"batches":  "batches.json",
	"accuracy": "accuracy.json",
	"holdout":  "holdout.json",
}

func (s *Service) campaignDir() string {
	if s.cfg.CampaignDir != "" {
		return s.cfg.CampaignDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "campaign")
	}
	return ""
}

func (s *Service) campaignFreshness(fallback loadResult) Freshness {
	return s.publicationFreshness(s.campaignDir(), fallback, s.cfg.CampaignStaleAfter)
}

// CampaignSection serves one document through a fixed allowlist of snapshot files. The document and the manifest must come from the same generation or nothing is shown.
func (s *Service) CampaignSection(name string) (ObjectResponse, error) {
	file, ok := campaignSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown campaign section")
	}
	res := s.loadConsistent(s.campaignDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.campaignFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The historical campaign exporter has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out, nil
}
