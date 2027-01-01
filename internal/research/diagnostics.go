package research

import (
	"os"
	"path/filepath"
)

// DirDiagnostic describes one configured reporting directory without reading any report. It never fails startup: a missing optional directory
// only means that engine's pages will say "not published".
type DirDiagnostic struct {
	Name        string `json:"name"`
	Path        string `json:"path"`
	EnvVariable string `json:"env_variable"`
	Exists      bool   `json:"exists"`
	IsDirectory bool   `json:"is_directory"`
	HasManifest bool   `json:"has_manifest"`
	Problem     string `json:"problem,omitempty"`
}

// Diagnose reports the effective reporting directories so a wrong path is visible in the log at startup instead of surfacing later as empty pages.
func (s *Service) Diagnose() []DirDiagnostic {
	if s == nil || !s.cfg.Enabled {
		return nil
	}
	list := []struct{ name, env, dir string }{
		{"research", "PEZ_RESEARCH_DIR", s.cfg.Dir},
		{"registry", "PEZ_RESEARCH_REGISTRY_DIR", s.cfg.RegistryDir},
		{"rehabilitation", "PEZ_RESEARCH_REHABILITATION_DIR", s.rehabDir()},
		{"weighting", "PEZ_RESEARCH_WEIGHTING_DIR", s.weightingDir()},
		{"risk-intelligence", "PEZ_RESEARCH_RISK_DIR", s.riskDir()},
		{"execution-intelligence", "PEZ_RESEARCH_EXECUTION_DIR", s.executionDir()},
		{"regime", "PEZ_RESEARCH_REGIME_DIR", s.regimeDir()},
		{"fusion", "PEZ_RESEARCH_FUSION_DIR", s.fusionDir()},
		{"leverage-intelligence", "PEZ_RESEARCH_LEVERAGE_DIR", s.leverageDir()},
		{"decision-evaluation", "PEZ_RESEARCH_DECISION_EVALUATION_DIR", s.decisionEvaluationDir()},
		{"replay", "PEZ_RESEARCH_REPLAY_DIR", s.replayDir()},
		{"promotion", "PEZ_RESEARCH_PROMOTION_DIR", s.promotionDir()},
		{"economics", "PEZ_RESEARCH_ECONOMICS_DIR", s.economicsDir()},
		{"campaign", "PEZ_RESEARCH_CAMPAIGN_DIR", s.campaignDir()},
		{"release", "PEZ_RESEARCH_RELEASE_DIR", s.releaseDir()},
	}
	out := make([]DirDiagnostic, 0, len(list))
	for _, x := range list {
		d := DirDiagnostic{Name: x.name, Path: x.dir, EnvVariable: x.env}
		if x.dir == "" {
			d.Problem = "not configured"
			out = append(out, d)
			continue
		}
		fi, err := os.Lstat(x.dir)
		switch {
		case err != nil:
			d.Problem = "directory does not exist yet (the engine has not published, or the path is wrong)"
		case fi.Mode()&os.ModeSymlink != 0:
			d.Exists = true
			d.Problem = "path is a symbolic link; reports inside it are still read as regular files only"
		case !fi.IsDir():
			d.Exists = true
			d.Problem = "path is not a directory"
		default:
			d.Exists, d.IsDirectory = true, true
			if _, merr := os.Lstat(filepath.Join(x.dir, manifestFile)); merr == nil {
				d.HasManifest = true
			} else if x.name != "research" {
				d.Problem = "no manifest.json yet (the engine has not completed its first publication)"
			}
		}
		out = append(out, d)
	}
	return out
}
