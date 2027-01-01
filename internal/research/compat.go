package research

import (
	"net/url"
	"os"
	"path/filepath"
	"sort"
)

// Release compatibility check. It drives the same readers the HTTP handlers use against a real publication directory and reports, per section and per
// manifest, what a dashboard would see. It is read-only: it opens no database, starts no exchange connection and writes nothing.

// CompatSection is the outcome of reading one section.
type CompatSection struct {
	Feature     string `json:"feature"`
	Section     string `json:"section"`
	Optional    bool   `json:"optional"`
	State       string `json:"state"`
	Integrity   string `json:"integrity,omitempty"`
	Stale       bool   `json:"stale"`
	Expired     bool   `json:"expired,omitempty"`
	GeneratedAt string `json:"generated_at,omitempty"`
	Message     string `json:"message,omitempty"`
}

// CompatManifest describes one directory's manifest as the shared reader understood it.
type CompatManifest struct {
	Feature     string `json:"feature"`
	Directory   string `json:"directory"`
	State       string `json:"state"`
	Format      string `json:"format,omitempty"`
	GeneratedAt string `json:"generated_at,omitempty"`
	SnapshotID  string `json:"snapshot_id,omitempty"`
	Light       bool   `json:"light,omitempty"`
	Files       int    `json:"inventory_files"`
	Digests     int    `json:"inventory_digests"`
	Message     string `json:"message,omitempty"`
}

// CompatReport is the machine-readable result.
type CompatReport struct {
	Directories []DirDiagnostic  `json:"directories"`
	Manifests   []CompatManifest `json:"manifests"`
	Sections    []CompatSection  `json:"sections"`
	Summary     CompatSummary    `json:"summary"`
}

type CompatSummary struct {
	Checked             int `json:"sections_checked"`
	Available           int `json:"available"`
	UnavailableOptional int `json:"unavailable_optional"`
	UnavailableRequired int `json:"unavailable_required"`
	Invalid             int `json:"invalid"`
	Degraded            int `json:"degraded_mixed_generation"`
	Stale               int `json:"stale"`
	CarriedForward      int `json:"carried_forward"`
	DigestVerified      int `json:"digest_verified"`
	GenerationOnly      int `json:"generation_only"`
	NoManifest          int `json:"no_manifest"`
	ManifestsInvalid    int `json:"manifests_invalid"`
	ManifestsAbsent     int `json:"manifests_absent"`
	ManifestsUnreadable int `json:"manifests_unreadable_as_envelope"`
}

// optionalSections are produced only by newer publisher releases; their absence is reported but is not a compatibility failure.
var optionalSections = map[string]map[string]bool{"decision-evaluation": {"lineage": true},
	"fusion": {"brain": true, "brain-specialists": true, "brain-investigations": true, "brain-reasoning": true}}

func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// Compat reads every allowlisted section of every engine.
func (s *Service) Compat() CompatReport {
	rep := CompatReport{Directories: s.Diagnose()}
	type eng struct {
		feature string
		dir     string
		names   []string
		read    func(string) (ObjectResponse, error)
	}
	q := url.Values{}
	engines := []eng{
		{"rehabilitation", s.rehabDir(), []string{"incidents", "learning", "performance", "status", "summary"}, s.RehabilitationSection},
		{"weighting", s.weightingDir(), sortedKeys(weightingSections), s.WeightingSection},
		{"risk", s.riskDir(), sortedKeys(riskSections), s.RiskSection},
		{"execution", s.executionDir(), sortedKeys(executionSections), s.ExecutionSection},
		{"regime", s.regimeDir(), sortedKeys(regimeSections), s.RegimeSection},
		{"fusion", s.fusionDir(), sortedKeys(fusionSections), func(n string) (ObjectResponse, error) { return s.FusionSection(n, q) }},
		{"leverage", s.leverageDir(), sortedKeys(leverageSections), func(n string) (ObjectResponse, error) { return s.LeverageSection(n, q) }},
		{"decision-evaluation", s.decisionEvaluationDir(), sortedKeys(decisionEvaluationSections), func(n string) (ObjectResponse, error) { return s.DecisionEvaluationSection(n, q) }},
		{"replay", s.replayDir(), sortedKeys(replaySections), s.ReplaySection},
		{"promotion", s.promotionDir(), sortedKeys(promotionSections), s.PromotionSection},
		{"economics", s.economicsDir(), sortedKeys(economicsSections), s.EconomicsSection},
		{"campaign", s.campaignDir(), sortedKeys(campaignSections), s.CampaignSection},
		{"release", s.releaseDir(), sortedKeys(releaseSections), s.ReleaseSection},
	}
	for _, e := range engines {
		m := CompatManifest{Feature: e.feature, Directory: e.dir}
		r := s.loadIn(e.dir, manifestFile, false, nil)
		m.State = string(r.state)
		m.Message = r.message
		if r.snap != nil && r.snap.Manifest != nil {
			mi := r.snap.Manifest
			m.Format, m.SnapshotID, m.Light = mi.Format, mi.SnapshotID, mi.Light
			m.GeneratedAt = mi.GeneratedAt.UTC().Format("2006-01-02T15:04:05Z")
			m.Files = len(mi.Files)
			for _, d := range mi.Files {
				if d != "" {
					m.Digests++
				}
			}
		}
		switch r.state {
		case StateInvalid:
			rep.Summary.ManifestsInvalid++
		case StateUnavailable:
			rep.Summary.ManifestsAbsent++
		}
		rep.Manifests = append(rep.Manifests, m)
		for _, name := range e.names {
			out, err := e.read(name)
			cs := CompatSection{Feature: e.feature, Section: name, Optional: optionalSections[e.feature][name], State: string(out.State), Message: out.Message, Integrity: out.Freshness.Integrity, Stale: out.Freshness.Stale, Expired: out.Freshness.Expired}
			if err != nil {
				cs.State, cs.Message = string(StateInvalid), err.Error()
			}
			if out.Freshness.GeneratedAt != nil {
				cs.GeneratedAt = out.Freshness.GeneratedAt.UTC().Format("2006-01-02T15:04:05Z")
			}
			rep.Sections = append(rep.Sections, cs)
			sm := &rep.Summary
			sm.Checked++
			switch State(cs.State) {
			case StateOK:
				sm.Available++
				if cs.Stale {
					sm.Stale++
				}
				switch cs.Integrity {
				case IntegrityDigest:
					sm.DigestVerified++
				case IntegrityGeneration:
					sm.GenerationOnly++
				case IntegrityNoManifest:
					sm.NoManifest++
				case integrityCarried:
					sm.CarriedForward++
				}
			case StateUnavailable:
				if cs.Optional {
					sm.UnavailableOptional++
				} else {
					sm.UnavailableRequired++
				}
			case StateDegraded:
				sm.Degraded++
			default:
				sm.Invalid++
			}
		}
	}
	return rep
}

// DirsExist is a convenience for tools: the publication root must be a directory.
func DirsExist(dir string) bool {
	fi, err := os.Stat(filepath.Clean(dir))
	return err == nil && fi.IsDir()
}
