package research

import (
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

func fusionFixture(t *testing.T, age time.Duration, withSections bool) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "fusion")
	for _, d := range []string{w, filepath.Join(w, "decisions"), filepath.Join(w, "trades")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	at := time.Now().UTC().Add(-age).Format(time.RFC3339)
	put := func(name, body string) {
		if err := os.WriteFile(filepath.Join(w, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("manifest.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"files":{}}}`)
	if withSections {
		put("status.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"AUTONOMOUS_PAPER_ONLY","production_activation":false}}`)
		var items []string
		for i := 0; i < 12; i++ {
			pf, asset := "fusion-primary", "BTC"
			if i%3 == 0 {
				pf = "fusion-frozen-baseline"
			}
			if i%2 == 1 {
				asset = "ETH"
			}
			items = append(items, `{"id":"D-`+pf+`-`+asset+`-`+strconv.Itoa(100+i)+`","portfolio":"`+pf+`","asset":"`+asset+`"}`)
		}
		put("decisions.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"items":[`+strings.Join(items, ",")+`]}}`)
		put("decisions/D-fusion-primary-BTC-100.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"id":"D-fusion-primary-BTC-100","stages":[]}}`)
		put("trades/P-fusion-primary-BTC-100.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"position_id":"P-fusion-primary-BTC-100"}}`)
	}
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestFusionSectionsAreAllowlisted(t *testing.T) {
	s := fusionFixture(t, time.Minute, true)
	out, err := s.FusionSection("status", nil)
	if err != nil || out.State != StateOK || out.Data["mode"] != "AUTONOMOUS_PAPER_ONLY" {
		t.Fatalf("unexpected: %+v err=%v", out, err)
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "decisions/x", ""} {
		if _, err := s.FusionSection(bad, nil); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
	for name, file := range fusionSections {
		if file == "manifest.json" {
			t.Fatalf("section %s must not serve the manifest", name)
		}
	}
}

func TestFusionKeysAreValidatedBeforeAnyPathIsBuilt(t *testing.T) {
	s := fusionFixture(t, time.Minute, true)
	if out, err := s.FusionDecision("D-fusion-primary-BTC-100"); err != nil || out.State != StateOK || out.Data["id"] != "D-fusion-primary-BTC-100" {
		t.Fatalf("valid decision key: %+v %v", out, err)
	}
	if out, err := s.FusionTrade("P-fusion-primary-BTC-100"); err != nil || out.State != StateOK {
		t.Fatalf("valid trade key: %+v %v", out, err)
	}
	for _, bad := range []string{"../manifest", "D-../x-BTC-1", "D-fusion-primary-BTC-1/../../secret", "D-FUSION-BTC-1", "D-fusion-SOL-1", "P-fusion-primary-BTC-100", "", "D-x-BTC-", "D-" + strings.Repeat("a", 80) + "-BTC-1"} {
		if _, err := s.FusionDecision(bad); err == nil {
			t.Fatalf("decision key %q must be refused", bad)
		}
	}
	for _, bad := range []string{"..\\x", "P-fusion-primary-BTC-100/x", "D-fusion-primary-BTC-100", "P-fusion-primary-DOGE-1"} {
		if _, err := s.FusionTrade(bad); err == nil {
			t.Fatalf("trade key %q must be refused", bad)
		}
	}
	// a well-formed key with no published file is unavailable, never an error page or invented data
	out, err := s.FusionDecision("D-fusion-primary-BTC-999")
	if err != nil || out.State != StateUnavailable || len(out.Data) != 0 || out.Message == "" {
		t.Fatalf("unpublished decision: %+v %v", out, err)
	}
}

func TestFusionListPagingAndFilters(t *testing.T) {
	s := fusionFixture(t, time.Minute, true)
	items := func(q string) ([]any, map[string]any) {
		v, _ := url.ParseQuery(q)
		out, err := s.FusionSection("decisions", v)
		if err != nil {
			t.Fatalf("%q: %v", q, err)
		}
		return out.Data["items"].([]any), out.Data["page"].(map[string]any)
	}
	all, page := items("")
	if len(all) != 12 || page["total"].(int) != 12 {
		t.Fatalf("default page: %d %v", len(all), page)
	}
	two, page := items("limit=5&offset=10")
	if len(two) != 2 || page["offset"].(int) != 10 {
		t.Fatalf("tail page: %d %v", len(two), page)
	}
	past, _ := items("offset=500")
	if len(past) != 0 {
		t.Fatal("an offset past the end must be empty")
	}
	btc, page := items("asset=BTC")
	if len(btc) != 6 || page["total"].(int) != 6 {
		t.Fatalf("asset filter: %d %v", len(btc), page)
	}
	fz, _ := items("portfolio=fusion-frozen-baseline")
	if len(fz) != 4 {
		t.Fatalf("portfolio filter: %d", len(fz))
	}
	for _, q := range []string{"limit=0", "limit=501", "limit=x", "offset=-1", "asset=SOL", "portfolio=../x", "portfolio=central"} {
		v, _ := url.ParseQuery(q)
		if _, err := s.FusionSection("decisions", v); err == nil {
			t.Fatalf("query %q must be refused", q)
		}
	}
	// non-list sections ignore paging parameters rather than rejecting them
	v, _ := url.ParseQuery("limit=99999")
	if _, err := s.FusionSection("status", v); err != nil {
		t.Fatalf("status must not validate list parameters: %v", err)
	}
}

func TestFusionStaleMissingAndMixedGenerationsAreVisible(t *testing.T) {
	stale, _ := fusionFixture(t, 2*time.Hour, true).FusionSection("status", nil)
	if !stale.Freshness.Stale {
		t.Fatal("a 2 hour old snapshot must be reported stale (limit 45m)")
	}
	fresh, _ := fusionFixture(t, 10*time.Minute, true).FusionSection("status", nil)
	if fresh.Freshness.Stale {
		t.Fatal("a 10 minute old publication is not stale")
	}
	miss, _ := fusionFixture(t, time.Minute, false).FusionSection("learning", nil)
	if miss.State != StateUnavailable || miss.Message == "" || len(miss.Data) != 0 {
		t.Fatalf("missing document must be unavailable with a reason and no invented data: %+v", miss)
	}
	s := fusionFixture(t, time.Minute, true)
	old := time.Now().UTC().Add(-time.Hour).Format(time.RFC3339)
	if err := os.WriteFile(filepath.Join(s.fusionDir(), "status.json"), []byte(`{"schema_version":1,"generated_at":"`+old+`","data":{"mode":"x"}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	prev := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = prev })
	got, _ := s.FusionSection("status", nil)
	if got.State != StateDegraded || len(got.Data) != 0 {
		t.Fatalf("mixed generation must be degraded with no data: %+v", got)
	}
}

func TestFusionCorrectionsSectionIsServedFromItsOwnSnapshot(t *testing.T) {
	s := fusionFixture(t, time.Minute, true)
	at := time.Now().UTC().Add(-time.Minute).Format(time.RFC3339)
	body := `{"schema_version":1,"generated_at":"` + at + `","data":{"proposals":[{"proposal_id":"C-0000000000000001","state":"REJECTED_WITH_REASON"}],"promotion_authorised":false}}`
	if err := os.WriteFile(filepath.Join(s.fusionDir(), "corrections.json"), []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	got, err := s.FusionSection("corrections", nil)
	if err != nil || got.State != StateOK || got.Data["promotion_authorised"] != false {
		t.Fatalf("corrections must be served read-only from corrections.json: %+v %v", got, err)
	}
	missing, _ := fusionFixture(t, time.Minute, true).FusionSection("corrections", nil)
	if missing.State != StateUnavailable || len(missing.Data) != 0 {
		t.Fatalf("a missing corrections document is unavailable, never invented: %+v", missing)
	}
}

// The Central Brain documents are optional publications of newer Fusion releases: served read-only when present, unavailable (never invented) when absent, and reported as optional by the compatibility check.
func TestFusionBrainSectionsAreServedWhenPublishedAndUnavailableOtherwise(t *testing.T) {
	files := map[string]string{"brain": "brain.json", "brain-specialists": "brain_specialists.json", "brain-investigations": "brain_investigations.json", "brain-reasoning": "brain_reasoning.json"}
	s := fusionFixture(t, time.Minute, true)
	at := time.Now().UTC().Add(-time.Minute).Format(time.RFC3339)
	for name, file := range files {
		if missing, err := s.FusionSection(name, nil); err != nil || missing.State != StateUnavailable || len(missing.Data) != 0 {
			t.Fatalf("%s absent must be unavailable with no data: %+v %v", name, missing, err)
		}
		body := `{"schema_version":1,"generated_at":"` + at + `","data":{"section":"` + name + `","influences_decision":false}}`
		if err := os.WriteFile(filepath.Join(s.fusionDir(), file), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		got, err := s.FusionSection(name, nil)
		if err != nil || got.State != StateOK || got.Data["section"] != name || got.Data["influences_decision"] != false {
			t.Fatalf("%s must be served read-only from %s: %+v %v", name, file, got, err)
		}
	}
	for name := range files {
		if !optionalSections["fusion"][name] {
			t.Fatalf("%s must be optional in the compatibility check so an un-upgraded Fusion is not reported incompatible", name)
		}
	}
}
