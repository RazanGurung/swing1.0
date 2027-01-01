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

const deKey = "R-0123456789abcdef01234567"

func decisionEvaluationFixture(t *testing.T, age time.Duration, withSections bool) *Service {
	t.Helper()
	dir := t.TempDir()
	w := filepath.Join(dir, "decision-evaluation")
	for _, d := range []string{w, filepath.Join(w, "detail")} {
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
		for name, f := range decisionEvaluationSections {
			if name == "decisions" {
				continue
			}
			put(f, `{"schema_version":1,"generated_at":"`+at+`","data":{"mode":"READ_ONLY_EVALUATION","production_activation":false,"max_leverage":20}}`)
		}
		var items []string
		for i := 0; i < 12; i++ {
			asset, prov, action, out := "BTC", "PROSPECTIVE_SHADOW", "NO_TRADE", "MISSED_PROFIT"
			if i%2 == 1 {
				asset = "ETH"
			}
			if i%3 == 0 {
				prov = "HISTORICAL_RECONSTRUCTION"
			}
			if i%4 == 0 {
				action, out = "TRADE", "PROFIT"
			}
			items = append(items, `{"review_id":"R-`+strings.Repeat("a", 22)+strconv.Itoa(10+i)+`","source_engine":"FUSION","asset":"`+asset+`","provenance":"`+prov+`","action":"`+action+`","status":"EVALUATED","financial_outcome":"`+out+`"}`)
		}
		put("decisions.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"items":[`+strings.Join(items, ",")+`]}}`)
		put("detail/"+deKey+".json", `{"schema_version":1,"generated_at":"`+at+`","data":{"review":{"id":"`+deKey+`"},"conditions":[]}}`)
	}
	put("secret.json", `{"schema_version":1,"generated_at":"`+at+`","data":{"leak":true}}`)
	return NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish")})
}

func TestDecisionEvaluationSectionsAreAllowlisted(t *testing.T) {
	s := decisionEvaluationFixture(t, time.Minute, true)
	out, err := s.DecisionEvaluationSection("summary", nil)
	if err != nil || out.State != StateOK || out.Data["mode"] != "READ_ONLY_EVALUATION" {
		t.Fatalf("summary: %v %+v", err, out)
	}
	for _, bad := range []string{"secret", "../secret", "manifest", "summary.json", "SUMMARY", "", "detail/x"} {
		if _, err := s.DecisionEvaluationSection(bad, nil); err == nil {
			t.Fatalf("section %q must be refused", bad)
		}
	}
	for name := range decisionEvaluationSections {
		if r, err := s.DecisionEvaluationSection(name, nil); err != nil || r.State != StateOK {
			t.Fatalf("%s: %v %v", name, err, r.State)
		}
	}
	if len(decisionEvaluationSections) != 10 {
		t.Fatalf("10 section routes expected, got %d", len(decisionEvaluationSections))
	}
}

func TestDecisionEvaluationKeysAreValidatedBeforeAnyPathIsBuilt(t *testing.T) {
	s := decisionEvaluationFixture(t, time.Minute, true)
	if out, err := s.DecisionEvaluationDetail(deKey); err != nil || out.State != StateOK {
		t.Fatalf("valid detail: %v %+v", err, out)
	}
	for _, bad := range []string{"../manifest", "R-../x", deKey + "/../../secret", "R-0123456789ABCDEF01234567", "R-0123", "", "O-0123456789abcdef01234567", deKey + "0", "R-" + strings.Repeat("a", 80)} {
		if _, err := s.DecisionEvaluationDetail(bad); err == nil {
			t.Fatalf("detail key %q must be refused", bad)
		}
	}
	out, err := s.DecisionEvaluationDetail("R-ffffffffffffffffffffffff")
	if err != nil || out.State == StateOK || len(out.Data) != 0 {
		t.Fatalf("an unknown review must be unavailable with no invented data: %v %+v", err, out)
	}
}

func TestDecisionEvaluationListPagingAndFilters(t *testing.T) {
	s := decisionEvaluationFixture(t, time.Minute, true)
	items := func(q string) ([]any, map[string]any) {
		v, _ := url.ParseQuery(q)
		out, err := s.DecisionEvaluationSection("decisions", v)
		if err != nil {
			t.Fatalf("%q: %v", q, err)
		}
		return out.Data["items"].([]any), out.Data["page"].(map[string]any)
	}
	all, page := items("")
	if len(all) != 12 || page["total"].(int) != 12 {
		t.Fatalf("default page: %d %v", len(all), page)
	}
	if two, page := items("limit=5&offset=10"); len(two) != 2 || page["offset"].(int) != 10 {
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
	if tr, _ := items("action=TRADE"); len(tr) != 3 {
		t.Fatalf("action filter: %d", len(tr))
	}
	if mp, _ := items("outcome=MISSED_PROFIT"); len(mp) != 9 {
		t.Fatalf("outcome filter: %d", len(mp))
	}
	for _, q := range []string{"limit=0", "limit=301", "limit=x", "offset=-1", "asset=SOL", "engine=OTHER", "action=BUY", "status=a%2Fb", "outcome=../x", "provenance=lower"} {
		v, _ := url.ParseQuery(q)
		if _, err := s.DecisionEvaluationSection("decisions", v); err == nil {
			t.Fatalf("query %q must be refused", q)
		}
	}
	v, _ := url.ParseQuery("limit=99999")
	if _, err := s.DecisionEvaluationSection("summary", v); err != nil {
		t.Fatalf("summary must not validate list parameters: %v", err)
	}
}

func TestDecisionEvaluationStaleMissingAndMixedGenerationsAreVisible(t *testing.T) {
	stale, _ := decisionEvaluationFixture(t, 5*time.Hour, true).DecisionEvaluationSection("summary", nil)
	if !stale.Freshness.Stale {
		t.Fatal("a 5 hour old snapshot must be reported stale (limit 3h)")
	}
	fresh, _ := decisionEvaluationFixture(t, 10*time.Minute, true).DecisionEvaluationSection("summary", nil)
	if fresh.Freshness.Stale {
		t.Fatal("a 10 minute old publication is not stale")
	}
	miss, _ := decisionEvaluationFixture(t, time.Minute, false).DecisionEvaluationSection("patterns", nil)
	if miss.State != StateUnavailable || miss.Message == "" || len(miss.Data) != 0 {
		t.Fatalf("missing document must be unavailable with a reason and no invented data: %+v", miss)
	}
	s := decisionEvaluationFixture(t, time.Minute, true)
	old := time.Now().UTC().Add(-time.Hour).Format(time.RFC3339)
	if err := os.WriteFile(filepath.Join(s.decisionEvaluationDir(), "summary.json"), []byte(`{"schema_version":1,"generated_at":"`+old+`","data":{"mode":"x"}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	prev := consistencyRetryDelay
	consistencyRetryDelay = time.Millisecond
	t.Cleanup(func() { consistencyRetryDelay = prev })
	got, _ := s.DecisionEvaluationSection("summary", nil)
	if got.State != StateDegraded || len(got.Data) != 0 {
		t.Fatalf("mixed generation must be degraded with no data: %+v", got)
	}
}

func TestDecisionEvaluationDirDefaultsBesideTheResearchDirectory(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: filepath.Join("/x", "research", "runtime", "publish")})
	if got := filepath.ToSlash(s.decisionEvaluationDir()); got != "/x/research/runtime/decision-evaluation" {
		t.Fatalf("default dir: %s", got)
	}
	if NewService(Config{}).decisionEvaluationDir() != "" {
		t.Fatal("an unconfigured service has no decision evaluation dir")
	}
}

// The documents the real engine publishes (generated from synthetic data) must pass the same consistency checks the service applies in production.
func TestDecisionEvaluationServesTheRealEnginePublication(t *testing.T) {
	dir := filepath.Join("..", "..", "web", "src", "research-lab", "__tests__", "fixtures", "decision-evaluation")
	s := NewService(Config{Enabled: true, Dir: t.TempDir(), DecisionEvaluationDir: dir})
	for name := range decisionEvaluationSections {
		out, err := s.DecisionEvaluationSection(name, nil)
		if err != nil || out.State != StateOK || len(out.Data) == 0 {
			t.Fatalf("%s: err=%v state=%v message=%q", name, err, out.State, out.Message)
		}
	}
	entries, err := os.ReadDir(filepath.Join(dir, "detail"))
	if err != nil || len(entries) == 0 {
		t.Fatalf("no detail fixtures: %v", err)
	}
	key := strings.TrimSuffix(entries[0].Name(), ".json")
	if out, err := s.DecisionEvaluationDetail(key); err != nil || out.State != StateOK || out.Data["decision"] == nil {
		t.Fatalf("detail %s: %v %+v", key, err, out)
	}
}

func TestMissingLineageFromAnOlderPublisherSaysSoAndDoesNotAffectOtherSections(t *testing.T) {
	s, dir := mfService(t)
	s.cfg.Dir = filepath.Join(filepath.Dir(dir), "publish")
	dd := filepath.Join(filepath.Dir(dir), "decision-evaluation")
	put(t, dd, "manifest.json", `{"schema_version":1,"snapshot_id":"aaaa","generated_at":"`+g1+`","files":["summary"]}`)
	put(t, dd, "summary.json", section(g1, "aaaa", `{"n":1}`))
	lin, err := s.DecisionEvaluationSection("lineage", url.Values{})
	if err != nil || lin.State != StateUnavailable || !strings.Contains(lin.Message, "publisher upgrade pending") {
		t.Fatalf("lineage: %v %s %q", err, lin.State, lin.Message)
	}
	sum, _ := s.DecisionEvaluationSection("summary", url.Values{})
	if sum.State != StateOK {
		t.Fatalf("summary must stay available: %s %s", sum.State, sum.Message)
	}
}
