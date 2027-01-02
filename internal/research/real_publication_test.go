package research

import (
	"os"
	"path/filepath"
	"testing"
)

// Read-only compatibility check against a REAL publication tree (for example one produced by an isolated run of the new engines on a database copy). It is skipped unless
// JEV_REAL_PUBLICATION_ROOT points at a directory that contains fusion/ and promotion/ publication folders. It never writes, and no evidence is committed with this test.
func TestRealPublicationsAreServedByTheExistingReaders(t *testing.T) {
	root := os.Getenv("JEV_REAL_PUBLICATION_ROOT")
	if root == "" {
		t.Skip("JEV_REAL_PUBLICATION_ROOT is not set")
	}
	s := NewService(Config{Enabled: true, Dir: filepath.Join(root, "research")})
	for _, name := range []string{"brain", "brain-specialists", "brain-investigations", "brain-reasoning"} {
		got, err := s.FusionSection(name, nil)
		if err != nil || got.State == StateUnavailable || got.State == StateInvalid || len(got.Data) == 0 {
			t.Errorf("fusion %s: not served (%v, state %s, %d keys): %s", name, err, got.State, len(got.Data), got.Message)
		}
	}
	got, err := s.PromotionSection("integrity")
	if err != nil || got.State == StateUnavailable || got.State == StateInvalid || len(got.Data) == 0 {
		t.Errorf("promotion integrity: not served (%v, state %s, %d keys): %s", err, got.State, len(got.Data), got.Message)
	}
}
