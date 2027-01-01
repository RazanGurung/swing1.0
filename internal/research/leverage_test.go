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

const levKey = "O-0123456789abcdef01234567"

func leverageFixture(t *testing.T, age time.Duration, withSections bool) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "leverage-intelligence")
	for _, d := range []string{w, filepath.Join(w, "opportunities"), filepath.Join(w, "replay")} {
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
		for name := range leverageSections {
			f := leverageSections[name]
			if name == "opportunities" {
				continue
			}
			put(f, `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"ISOLATED_RESEARCH_ONLY","production_activation":false,"max_leverage":20}}`)
		}
		var items []string
		for i := 0; i < 12; i++ {
			asset, prov := "BTC", "PROSPECTIVE_SHADOW"
			if i%2 == 1 {
				asset = "ETH"
			}
			if i%3 == 0 {
				prov = "HISTORICAL_RECONSTRUCTION"
			}
			items = append(items, `{"id":"O-`+strings.Repeat("a", 22)+strconv.Itoa(10+i)+`","asset":"`+asset+`","provenance":"`+prov+`"}`)
		}
		put("opportunities.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"items":[`+strings.Join(items, ",")+`]}}`)
		put("opportunities/"+levKey+".json", `{"schema_version":1,"generated_at":"`+at+`","data":{"opportunity":{"id":"`+levKey+`"},"scenarios":[]}}`)
		put("replay/"+levKey+".json", `{"schema_version":1,"generated_at":"`+at+`","data":{"asset":"BTC","marks":[]}}`)
	}
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestLeverageSectionsAreAllowlisted(t *testing.T) {
	s := leverageFixture(t, time.Minute, true)
	out, err := s.LeverageSection("summary", nil)
	if err != nil || out.State != StateOK || out.Data["mode"] != "ISOLATED_RESEARCH_ONLY" {
		t.Fatalf("summary: %v %+v", err, out)
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "summary.json", "SUMMARY", "", "opportunities/x"} {
		if _, err := s.LeverageSection(bad, nil); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
	for name := range leverageSections {
		if r, err := s.LeverageSection(name, nil); err != nil || r.State != StateOK {
			t.Fatalf("%s: %v %v", name, err, r.State)
		}
	}
	if len(leverageSections) != 22 {
		t.Fatalf("22 section routes expected, got %d", len(leverageSections))
	}
}

func TestLeverageKeysAreValidatedBeforeAnyPathIsBuilt(t *testing.T) {
	s := leverageFixture(t, time.Minute, true)
	if out, err := s.LeverageOpportunity(levKey); err != nil || out.State != StateOK {
		t.Fatalf("valid opportunity: %v %+v", err, out)
	}
	if out, err := s.LeverageReplay(levKey); err != nil || out.State != StateOK {
		t.Fatalf("valid replay: %v %+v", err, out)
	}
	for _, bad := range []string{"../manifest", "O-../x", levKey + "/../../secret", "O-0123456789ABCDEF01234567", "O-0123", "", "D-0123456789abcdef01234567", levKey + "0", "O-" + strings.Repeat("a", 80)} {
		if _, err := s.LeverageOpportunity(bad); err == nil {
			t.Fatalf("opportunity key %q must be refused", bad)
		}
		if _, err := s.LeverageReplay(bad); err == nil {
			t.Fatalf("replay key %q must be refused", bad)
		}
	}
	out, err := s.LeverageOpportunity("O-ffffffffffffffffffffffff")
	if err != nil || out.State == StateOK || len(out.Data) != 0 {
		t.Fatalf("an unknown opportunity must be unavailable with no invented data: %v %+v", err, out)
	}
}

func TestLeverageListPagingAndFilters(t *testing.T) {
	s := leverageFixture(t, time.Minute, true)
	items := func(q string) ([]any, map[string]any) {
		v, _ := url.ParseQuery(q)
		out, err := s.LeverageSection("opportunities", v)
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
	if past, _ := items("offset=500"); len(past) != 0 {
		t.Fatal("an offset past the end must be empty")
	}
	if btc, _ := items("asset=BTC"); len(btc) != 6 {
		t.Fatalf("asset filter: %d", len(btc))
	}
	if pr, _ := items("provenance=PROSPECTIVE_SHADOW"); len(pr) != 8 {
		t.Fatalf("provenance filter: %d", len(pr))
	}
	for _, q := range []string{"limit=0", "limit=301", "limit=x", "offset=-1", "asset=SOL", "provenance=LIVE"} {
		v, _ := url.ParseQuery(q)
		if _, err := s.LeverageSection("opportunities", v); err == nil {
			t.Fatalf("query %q must be refused", q)
		}
	}
	v, _ := url.ParseQuery("limit=99999")
	if _, err := s.LeverageSection("summary", v); err != nil {
		t.Fatalf("summary must not validate list parameters: %v", err)
	}
}

func TestLeverageStaleMissingAndMixedGenerationsAreVisible(t *testing.T) {
	stale, _ := leverageFixture(t, 3*time.Hour, true).LeverageSection("summary", nil)
	if !stale.Freshness.Stale {
		t.Fatal("a 3 hour old snapshot must be reported stale (limit 90m)")
	}
	fresh, _ := leverageFixture(t, 10*time.Minute, true).LeverageSection("summary", nil)
	if fresh.Freshness.Stale {
		t.Fatal("a 10 minute old publication is not stale")
	}
	miss, _ := leverageFixture(t, time.Minute, false).LeverageSection("learning", nil)
	if miss.State != StateUnavailable || miss.Message == "" || len(miss.Data) != 0 {
		t.Fatalf("missing document must be unavailable with a reason and no invented data: %+v", miss)
	}
	s := leverageFixture(t, time.Minute, true)
	old := time.Now().UTC().Add(-time.Hour).Format(time.RFC3339)
	if err := os.WriteFile(filepath.Join(s.leverageDir(), "summary.json"), []byte(`{"schema_version":1,"generated_at":"`+old+`","data":{"mode":"x"}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	prev := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = prev })
	got, _ := s.LeverageSection("summary", nil)
	if got.State != StateDegraded || len(got.Data) != 0 {
		t.Fatalf("mixed generation must be degraded with no data: %+v", got)
	}
}

func TestLeverageDirDefaultsBesideTheResearchDirectory(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join("/x", "research", "runtime", "publish")})
	if got := filepath.ToSlash(s.leverageDir()); got != "/x/research/runtime/leverage-intelligence" {
		t.Fatalf("default dir: %s", got)
	}
	if NewService(Config{}).leverageDir() != "" {
		t.Fatal("an unconfigured service has no leverage dir")
	}
}
