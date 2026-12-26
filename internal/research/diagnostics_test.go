package research

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDiagnoseReportsMissingAndPresentDirectoriesWithoutFailing(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "weighting"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "weighting", "manifest.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	s := NewService(Config{Enabled: true, Dir: filepath.Join(root, "publish")})
	by := map[string]DirDiagnostic{}
	for _, d := range s.Diagnose() {
		by[d.Name] = d
	}
	if !by["weighting"].HasManifest || by["weighting"].Problem != "" {
		t.Fatalf("weighting should be healthy: %+v", by["weighting"])
	}
	if by["risk-intelligence"].Exists || by["risk-intelligence"].Problem == "" {
		t.Fatalf("a missing optional directory must be reported, not fatal: %+v", by["risk-intelligence"])
	}
	if by["risk-intelligence"].EnvVariable != "PEZ_RESEARCH_RISK_DIR" {
		t.Fatalf("diagnostic must name the variable that fixes it: %+v", by["risk-intelligence"])
	}
}

func TestDiagnoseIsEmptyWhenDisabled(t *testing.T) {
	if got := NewService(Config{}).Diagnose(); got != nil {
		t.Fatalf("disabled service must report nothing: %v", got)
	}
}
