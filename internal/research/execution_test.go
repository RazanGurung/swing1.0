package research

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func executionFixture(t *testing.T, age time.Duration) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "execution-intelligence")
	for _, d := range []string{"integration", "trades"} {
		if err := os.MkdirAll(filepath.Join(w, d), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	at := time.Now().UTC().Add(-age).Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"files":[]}}`)
	put("summary.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"SHADOW_ONLY","sealed":true,"final":"x","conclusion":"INSUFFICIENT_EVIDENCE"}}`)
	put("integration/central-execution-shadow.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"production_activation":false}}`)
	put("trades/BTC-1700006400000.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"asset":"BTC","simulations":[]}}`)
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestExecutionSectionsAreAllowlistedAndSealedFieldsRedacted(t *testing.T) {
	s := executionFixture(t, time.Minute)
	out, err := s.ExecutionSection("summary")
	if err != nil || out.State != StateOK || out.Data["mode"] != "SHADOW_ONLY" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	if _, present := out.Data["final"]; present {
		t.Fatal("sealed field leaked")
	}
	for _, bad := range []string{"../manifest", "manifest", "", "secret", "integration/central-execution-shadow", "trades/BTC-1700006400000", "models"} {
		if _, err := s.ExecutionSection(bad); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
	in, err := s.ExecutionSection("integration")
	if err != nil || in.Data["production_activation"] != false {
		t.Fatalf("integration: %+v err=%v", in, err)
	}
}

func TestExecutionTradeKeyIsStrictlyValidated(t *testing.T) {
	s := executionFixture(t, time.Minute)
	if out, err := s.ExecutionTrade("BTC-1700006400000"); err != nil || out.State != StateOK || out.Data["asset"] != "BTC" {
		t.Fatalf("valid key: %+v err=%v", out, err)
	}
	for _, bad := range []string{"../secret", "BTC-1700006400000/../../secret", "BTC-1700006400000.json", "SOL-1700006400000", "BTC-", "btc-1700006400000", "BTC-17000064000000000000", "..%2Fsecret", "BTC-1700006400000\x00"} {
		if _, err := s.ExecutionTrade(bad); err == nil {
			t.Fatalf("key %q must be refused", bad)
		}
	}
	if out, err := s.ExecutionTrade("ETH-1700006400000"); err != nil || out.State == StateOK {
		t.Fatalf("unpublished replay must be unavailable, not zero: %+v err=%v", out, err)
	}
}

func TestExecutionStaleAndMissingAreVisible(t *testing.T) {
	stale := executionFixture(t, time.Hour)
	out, _ := stale.ExecutionSection("summary")
	if !out.Freshness.Stale {
		t.Fatal("an hour-old snapshot must be reported stale")
	}
	miss, _ := executionFixture(t, time.Minute).ExecutionSection("positions")
	if miss.State != StateUnavailable || miss.Message == "" || len(miss.Data) != 0 {
		t.Fatalf("missing document must be unavailable with a reason and no invented data: %+v", miss)
	}
}
