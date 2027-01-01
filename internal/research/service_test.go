package research

import (
	"encoding/json"
	"errors"
	"fmt"
	"go/parser"
	"go/token"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var fixedNow = time.Date(2026, 12, 24, 12, 0, 0, 0, time.UTC)

func newTestService(t *testing.T) (*Service, string) {
	t.Helper()
	dir := t.TempDir()
	s := NewService(Config{Enabled: true, Dir: dir, StaleAfter: 5 * time.Minute})
	s.now = func() time.Time { return fixedNow }
	return s, dir
}

func writeJSON(t *testing.T, dir, name string, v any) {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	writeRaw(t, dir, name, string(b))
}

func writeRaw(t *testing.T, dir, name, content string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

func collection(generated time.Time, items ...map[string]any) map[string]any {
	if items == nil {
		items = []map[string]any{}
	}
	return map[string]any{
		"schema_version": 1,
		"generated_at":   generated.Format(time.RFC3339),
		"items":          items,
	}
}

func object(generated time.Time, data map[string]any) map[string]any {
	return map[string]any{
		"schema_version": 1,
		"generated_at":   generated.Format(time.RFC3339),
		"data":           data,
	}
}

func TestDisabledServiceReportsDisabledEverywhere(t *testing.T) {
	s := NewService(Config{Enabled: false, Dir: t.TempDir()})
	if got := s.Status(); got.State != StateDisabled || got.Service != ServiceDisabled {
		t.Fatalf("status = %s/%s, want disabled", got.State, got.Service)
	}
	for name := range specs {
		resp, err := s.List(name, url.Values{})
		if err != nil || resp.State != StateDisabled || len(resp.Items) != 0 {
			t.Fatalf("%s: state=%s err=%v items=%d", name, resp.State, err, len(resp.Items))
		}
	}
	if a, _ := s.Activity(url.Values{}); a.State != StateDisabled {
		t.Fatalf("activity state = %s", a.State)
	}
	if p := s.PaperTrading(); p.State != StateDisabled || p.Data["real_execution_enabled"] != false {
		t.Fatalf("paper trading = %+v", p)
	}
	var nilSvc *Service
	if nilSvc.Enabled() {
		t.Fatal("nil service must not be enabled")
	}
}

func TestUnavailableWhenNothingPublished(t *testing.T) {
	s, _ := newTestService(t)
	st := s.Status()
	if st.State != StateUnavailable || st.Service != ServiceUnavailable {
		t.Fatalf("status = %s/%s", st.State, st.Service)
	}
	// Unavailable must never be reported as zero.
	if st.Counts.HypothesesRegistered != nil || st.Counts.ExperimentsRunning != nil || st.Counts.FindingsValidated != nil {
		t.Fatalf("counts must be nil when unavailable: %+v", st.Counts)
	}
	if st.Latest != nil {
		t.Fatal("no latest activity expected")
	}
	if strings.Contains(st.Message, s.cfg.Dir) {
		t.Fatal("message leaks filesystem path")
	}
	a, _ := s.Activity(url.Values{})
	if a.State != StateUnavailable || len(a.Items) != 0 {
		t.Fatalf("activity = %+v", a)
	}
}

func TestEmptyRegistryIsDistinctFromUnavailable(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileHypotheses, collection(fixedNow))
	resp, err := s.List("hypotheses", url.Values{})
	if err != nil || resp.State != StateEmpty || resp.Page.Total != 0 || resp.Items == nil {
		t.Fatalf("resp = %+v err=%v", resp, err)
	}
	st := s.Status()
	if st.Counts.HypothesesRegistered == nil || *st.Counts.HypothesesRegistered != 0 {
		t.Fatalf("genuine zero must be 0, got %v", st.Counts.HypothesesRegistered)
	}
	if st.Counts.ExperimentsRunning != nil {
		t.Fatal("unpublished experiments must stay nil")
	}
}

func TestMalformedAndUnsupportedSnapshots(t *testing.T) {
	cases := map[string]string{
		"not json":       `{"schema_version":1,`,
		"future schema":  `{"schema_version":99,"generated_at":"2026-12-24T11:59:00Z","items":[]}`,
		"no schema":      `{"generated_at":"2026-12-24T11:59:00Z","items":[]}`,
		"bad timestamp":  `{"schema_version":1,"generated_at":"yesterday","items":[]}`,
		"missing items":  `{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z"}`,
		"items not list": `{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z","items":{"a":1}}`,
	}
	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			s, dir := newTestService(t)
			writeRaw(t, dir, fileHypotheses, body)
			resp, err := s.List("hypotheses", url.Values{})
			if err != nil || resp.State != StateInvalid || len(resp.Items) != 0 || resp.Message == "" {
				t.Fatalf("resp = %+v err=%v", resp, err)
			}
		})
	}
	t.Run("oversized", func(t *testing.T) {
		s, dir := newTestService(t)
		f, _ := os.Create(filepath.Join(dir, fileHypotheses))
		_ = f.Truncate(maxSnapshotBytes + 1)
		f.Close()
		resp, _ := s.List("hypotheses", url.Values{})
		if resp.State != StateInvalid {
			t.Fatalf("state = %s", resp.State)
		}
	})
	t.Run("invalid items are skipped and counted", func(t *testing.T) {
		s, dir := newTestService(t)
		writeRaw(t, dir, fileHypotheses, `{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z","items":[{"id":"h1","status":"proposed"},{"title":"no id"},7,null]}`)
		resp, _ := s.List("hypotheses", url.Values{})
		if resp.State != StateOK || len(resp.Items) != 1 || resp.Skipped != 3 {
			t.Fatalf("resp = %+v", resp)
		}
	})
	t.Run("status object malformed", func(t *testing.T) {
		s, dir := newTestService(t)
		writeRaw(t, dir, fileStatus, `{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z","data":[1,2]}`)
		if st := s.Status(); st.Service != ServiceInvalid {
			t.Fatalf("service = %s", st.Service)
		}
	})
}

func TestStalenessAndFreshness(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileStatus, object(fixedNow.Add(-30*time.Second), map[string]any{"active_model": "qwen3.5:4b", "stage": "idle", "secret": "x"}))
	st := s.Status()
	if st.Service != ServiceOnline || st.Freshness.Stale {
		t.Fatalf("fresh status = %s stale=%v", st.Service, st.Freshness.Stale)
	}
	if st.Published["active_model"] != "qwen3.5:4b" {
		t.Fatalf("published = %v", st.Published)
	}
	if _, leaked := st.Published["secret"]; leaked {
		t.Fatal("non-allowlisted status field leaked")
	}
	if st.Freshness.AgeSeconds == nil || *st.Freshness.AgeSeconds != 30 {
		t.Fatalf("age = %v", st.Freshness.AgeSeconds)
	}

	writeJSON(t, dir, fileStatus, object(fixedNow.Add(-10*time.Minute), map[string]any{"stage": "idle"}))
	st = s.Status()
	if st.Service != ServiceStale || !st.Freshness.Stale || st.State != StateOK {
		t.Fatalf("stale status = %s stale=%v state=%s", st.Service, st.Freshness.Stale, st.State)
	}

	// A timestamp in the future (clock skew) must not produce negative age.
	writeJSON(t, dir, fileStatus, object(fixedNow.Add(time.Hour), map[string]any{"stage": "idle"}))
	st = s.Status()
	if st.Freshness.AgeSeconds == nil || *st.Freshness.AgeSeconds != 0 {
		t.Fatalf("future age = %v", st.Freshness.AgeSeconds)
	}
}

func TestListFilteringSearchAndPagination(t *testing.T) {
	s, dir := newTestService(t)
	var items []map[string]any
	for i := 0; i < 7; i++ {
		status := "proposed"
		if i%2 == 0 {
			status = "testing"
		}
		items = append(items, map[string]any{
			"id": fmt.Sprintf("H-%d", i), "title": fmt.Sprintf("Funding skew %d", i), "claim": "claim",
			"status": status, "originating_model": "qwen3.5:4b",
			"created_at": fixedNow.Add(time.Duration(i) * time.Hour).Format(time.RFC3339),
		})
	}
	writeJSON(t, dir, fileHypotheses, collection(fixedNow, items...))

	page1, err := s.List("hypotheses", url.Values{"limit": {"3"}})
	if err != nil || len(page1.Items) != 3 || page1.Page.Total != 7 || page1.Page.NextOffset == nil || *page1.Page.NextOffset != 3 {
		t.Fatalf("page1 = %+v err=%v", page1.Page, err)
	}
	if page1.Items[0]["id"] != "H-6" {
		t.Fatalf("expected newest first, got %v", page1.Items[0]["id"])
	}
	last, _ := s.List("hypotheses", url.Values{"limit": {"3"}, "offset": {"6"}})
	if len(last.Items) != 1 || last.Page.NextOffset != nil {
		t.Fatalf("last page = %+v", last.Page)
	}
	beyond, _ := s.List("hypotheses", url.Values{"offset": {"500"}})
	if len(beyond.Items) != 0 || beyond.Page.Total != 7 {
		t.Fatalf("beyond = %+v", beyond.Page)
	}
	testing4, _ := s.List("hypotheses", url.Values{"status": {"testing"}})
	if testing4.Page.Total != 4 {
		t.Fatalf("testing total = %d", testing4.Page.Total)
	}
	q, _ := s.List("hypotheses", url.Values{"q": {"SKEW 3"}})
	if q.Page.Total != 1 || q.Items[0]["id"] != "H-3" {
		t.Fatalf("search = %+v", q.Page)
	}
	m, _ := s.List("hypotheses", url.Values{"model": {"other"}})
	if m.Page.Total != 0 {
		t.Fatalf("model filter total = %d", m.Page.Total)
	}
	if testing4.Items[0]["record_type"] != "hypothesis" {
		t.Fatal("hypotheses must be labelled as hypotheses, not findings")
	}
}

func TestInvalidQueryParametersAreRejected(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileHypotheses, collection(fixedNow))
	bad := []url.Values{
		{"limit": {"0"}}, {"limit": {"201"}}, {"limit": {"x"}}, {"offset": {"-1"}}, {"offset": {"x"}},
		{"status": {"bogus"}}, {"status": {"proposed,bogus"}}, {"q": {strings.Repeat("a", 201)}},
	}
	for _, v := range bad {
		_, err := s.List("hypotheses", v)
		var bq *BadQueryError
		if !errors.As(err, &bq) {
			t.Fatalf("%v: err = %v, want BadQueryError", v, err)
		}
	}
	if _, err := s.List("model_evaluations", url.Values{"status": {"passed"}}); err == nil {
		t.Fatal("status filter must be rejected on collections without a status field")
	}
	if _, err := s.List("nope", url.Values{}); err == nil {
		t.Fatal("unknown collection must error")
	}
	for _, v := range []url.Values{{"limit": {"0"}}, {"before_seq": {"-1"}}, {"after_seq": {"x"}}} {
		if _, err := s.Activity(v); err == nil {
			t.Fatalf("activity %v should be rejected", v)
		}
	}
}

func TestUnknownStatusIsNotTrusted(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileHypotheses, collection(fixedNow,
		map[string]any{"id": "H-1", "status": "definitely-true"},
		map[string]any{"id": "H-2", "status": "supported"},
	))
	resp, _ := s.List("hypotheses", url.Values{})
	byID := map[string]map[string]any{}
	for _, it := range resp.Items {
		byID[it["id"].(string)] = it
	}
	if byID["H-1"]["status"] != "unknown" || byID["H-1"]["status_raw"] != "definitely-true" {
		t.Fatalf("H-1 = %v", byID["H-1"])
	}
	// "supported" with no experiment must carry an integrity warning.
	if w, _ := byID["H-2"]["integrity_warnings"].([]any); len(w) == 0 {
		t.Fatalf("H-2 should warn about missing experiment: %v", byID["H-2"])
	}
}

func TestFindingsCannotBecomeValidatedWithoutTrace(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileFindings, collection(fixedNow,
		map[string]any{"id": "F-1", "kind": "supported_finding", "validation": "validated", "experiment_id": "E-1", "hypothesis_id": "H-1"},
		map[string]any{"id": "F-2", "kind": "supported_finding", "validation": "validated", "hypothesis_id": "H-1"},
		map[string]any{"id": "F-3", "kind": "supported_finding", "validation": "validated"},
		map[string]any{"id": "F-4", "kind": "limitation", "validation": "unverified"},
	))
	resp, _ := s.List("findings", url.Values{})
	got := map[string]any{}
	for _, it := range resp.Items {
		got[it["id"].(string)] = it["validation"]
	}
	if got["F-1"] != "validated" || got["F-2"] != "unverified" || got["F-3"] != "unverified" || got["F-4"] != "unverified" {
		t.Fatalf("validation = %v", got)
	}
	st := s.Status()
	if st.Counts.FindingsValidated == nil || *st.Counts.FindingsValidated != 1 {
		t.Fatalf("validated count = %v", st.Counts.FindingsValidated)
	}
	validated, _ := s.List("findings", url.Values{"status": {"validated"}})
	if validated.Page.Total != 1 {
		t.Fatalf("validated filter total = %d", validated.Page.Total)
	}
}

func TestModelEvaluationDerivedMetrics(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileModelEvals, collection(fixedNow,
		map[string]any{"id": "a", "model": "m1", "benchmark": "baseline_v1", "total": 48, "passed": 20, "failed": 28, "errors": 0, "unscored": 0},
		map[string]any{"id": "b", "model": "m1", "benchmark": "reasoning_v1", "total": 18, "passed": 0, "failed": 0, "errors": 0, "unscored": 18},
		map[string]any{"id": "c", "model": "m1", "benchmark": "evidence_v1", "total": 16, "passed": 12, "failed": 0, "errors": 4, "unscored": 0},
		map[string]any{"id": "d", "model": "m1", "benchmark": "bad", "total": 10, "passed": 9, "failed": 9, "errors": 0, "unscored": 0},
		map[string]any{"id": "e", "model": "m1", "benchmark": "partial", "total": 10},
	))
	resp, _ := s.List("model_evaluations", url.Values{})
	by := map[string]map[string]any{}
	for _, it := range resp.Items {
		by[it["id"].(string)] = it
	}
	if by["a"]["accuracy_scored"] != 20.0/48.0 {
		t.Fatalf("a accuracy = %v", by["a"]["accuracy_scored"])
	}
	// Entirely unscored: accuracy must be unavailable, never 0%.
	if by["b"]["accuracy_scored"] != nil || by["b"]["scored"] != 0.0 {
		t.Fatalf("b = %v", by["b"])
	}
	// Technical errors are reported separately and excluded from scored accuracy.
	if by["c"]["accuracy_scored"] != 1.0 || by["c"]["technical_error_rate"] != 0.25 {
		t.Fatalf("c = %v", by["c"])
	}
	if by["d"]["accuracy_scored"] != nil || by["d"]["integrity_warnings"] == nil {
		t.Fatalf("inconsistent counts must withhold metrics: %v", by["d"])
	}
	if by["e"]["accuracy_scored"] != nil || by["e"]["integrity_warnings"] == nil {
		t.Fatalf("partial counts must withhold metrics: %v", by["e"])
	}
	if len(resp.Caveats) < 3 {
		t.Fatalf("caveats = %v", resp.Caveats)
	}
}

func TestStatusCountsComeFromRegistries(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileHypotheses, collection(fixedNow,
		map[string]any{"id": "H-1", "status": "rejected", "experiment_ids": []string{"E-1"}},
		map[string]any{"id": "H-2", "status": "proposed"},
	))
	writeJSON(t, dir, fileExperiment, collection(fixedNow,
		map[string]any{"id": "E-1", "status": "failed"},
		map[string]any{"id": "E-2", "status": "running"},
		map[string]any{"id": "E-3", "status": "pending"},
		map[string]any{"id": "E-4", "status": "completed"},
	))
	st := s.Status()
	c := st.Counts
	check := func(name string, p *int, want int) {
		t.Helper()
		if p == nil || *p != want {
			t.Fatalf("%s = %v, want %d", name, p, want)
		}
	}
	check("registered", c.HypothesesRegistered, 2)
	check("rejected", c.HypothesesRejected, 1)
	check("supported", c.HypothesesSupported, 0)
	check("running", c.ExperimentsRunning, 1)
	check("pending", c.ExperimentsPending, 1)
	check("completed", c.ExperimentsCompleted, 1)
	check("failures", c.ResearchFailures, 1)
	if c.FindingsValidated != nil {
		t.Fatal("findings not published => nil")
	}
}

func TestCacheReloadsWhenFileChanges(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, fileHypotheses, collection(fixedNow, map[string]any{"id": "H-1", "status": "proposed"}))
	if r, _ := s.List("hypotheses", url.Values{}); r.Page.Total != 1 {
		t.Fatalf("total = %d", r.Page.Total)
	}
	writeJSON(t, dir, fileHypotheses, collection(fixedNow, map[string]any{"id": "H-1", "status": "proposed"}, map[string]any{"id": "H-2", "status": "proposed"}))
	future := time.Now().Add(2 * time.Second)
	_ = os.Chtimes(filepath.Join(dir, fileHypotheses), future, future)
	if r, _ := s.List("hypotheses", url.Values{}); r.Page.Total != 2 {
		t.Fatalf("total after rewrite = %d", r.Page.Total)
	}
}

func TestSymlinkedSnapshotIsRefused(t *testing.T) {
	s, dir := newTestService(t)
	target := filepath.Join(t.TempDir(), "elsewhere.json")
	_ = os.WriteFile(target, []byte(`{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z","items":[]}`), 0o600)
	if err := os.Symlink(target, filepath.Join(dir, fileHypotheses)); err != nil {
		t.Skipf("symlinks unavailable: %v", err)
	}
	if r, _ := s.List("hypotheses", url.Values{}); r.State == StateOK || r.State == StateEmpty {
		t.Fatalf("symlink must not be followed, state = %s", r.State)
	}
}

func TestPaperTradingExecutionFlagCannotBeOverridden(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, filePaper, object(fixedNow, map[string]any{"real_execution_enabled": true, "mode": "live", "equity": 1000.0}))
	p := s.PaperTrading()
	if p.Data["real_execution_enabled"] != false || p.Data["mode"] != "research_only" {
		t.Fatalf("data = %v", p.Data)
	}
	if p.Data["equity"] != 1000.0 {
		t.Fatal("published paper data should still pass through")
	}
	if st := s.Status(); st.Execution["real_execution_enabled"] != false {
		t.Fatalf("status execution = %v", st.Execution)
	}
}

// ---- activity ----

func eventLine(seq int, typ, component, run string) string {
	return fmt.Sprintf(`{"seq":%d,"ts":"%s","type":"%s","component":"%s","run_id":"%s","status":"succeeded","message":"m%d"}`+"\n",
		seq, fixedNow.Add(-time.Duration(100-seq)*time.Second).Format(time.RFC3339), typ, component, run, seq)
}

func TestActivityOrderingPaginationAndFilters(t *testing.T) {
	s, dir := newTestService(t)
	var b strings.Builder
	for i := 1; i <= 10; i++ {
		typ, run := "inference.started", "run-a"
		if i%2 == 0 {
			typ, run = "hypothesis.generated", "run-b"
		}
		b.WriteString(eventLine(i, typ, "agent", run))
	}
	b.WriteString("this is not json\n")
	b.WriteString(`{"seq":0,"ts":"2026-01-01T00:00:00Z","type":"x","component":"y"}` + "\n")
	writeRaw(t, dir, fileEvents, b.String())

	a, err := s.Activity(url.Values{"limit": {"4"}})
	if err != nil || len(a.Items) != 4 || a.Items[0].Seq != 10 || a.LatestSeq != 10 || a.Skipped != 2 {
		t.Fatalf("a = %+v err=%v", a, err)
	}
	if a.NextBeforeSeq == nil || *a.NextBeforeSeq != 7 {
		t.Fatalf("next_before_seq = %v", a.NextBeforeSeq)
	}
	older, _ := s.Activity(url.Values{"limit": {"4"}, "before_seq": {"7"}})
	if older.Items[0].Seq != 6 || older.Items[3].Seq != 3 {
		t.Fatalf("older = %+v", older.Items)
	}
	end, _ := s.Activity(url.Values{"limit": {"50"}, "before_seq": {"3"}})
	if len(end.Items) != 2 || end.NextBeforeSeq != nil {
		t.Fatalf("end = %+v", end)
	}
	fresh, _ := s.Activity(url.Values{"after_seq": {"8"}})
	if len(fresh.Items) != 2 || fresh.Items[0].Seq != 10 {
		t.Fatalf("after_seq = %+v", fresh.Items)
	}
	none, _ := s.Activity(url.Values{"after_seq": {"10"}})
	if len(none.Items) != 0 || none.State != StateOK {
		t.Fatalf("no new events = %+v", none)
	}
	typ, _ := s.Activity(url.Values{"type": {"hypothesis.generated"}})
	if len(typ.Items) != 5 {
		t.Fatalf("type filter = %d", len(typ.Items))
	}
	run, _ := s.Activity(url.Values{"run_id": {"run-a"}, "limit": {"2"}})
	if len(run.Items) != 2 || run.NextBeforeSeq == nil {
		t.Fatalf("run filter = %+v", run)
	}
	if st := s.Status(); st.Latest == nil || st.Latest.Seq != 10 {
		t.Fatalf("status latest = %+v", st.Latest)
	}
}

func TestActivityIgnoresTornFinalLineAndHandlesEmptyLog(t *testing.T) {
	s, dir := newTestService(t)
	writeRaw(t, dir, fileEvents, "")
	if a, _ := s.Activity(url.Values{}); a.State != StateEmpty || len(a.Items) != 0 {
		t.Fatalf("empty log = %+v", a)
	}
	// Final line is half-written (no trailing newline): must be ignored, not counted malformed.
	writeRaw(t, dir, fileEvents, eventLine(1, "a", "c", "r")+`{"seq":2,"ts":"2026-12-24T11`)
	future := time.Now().Add(3 * time.Second)
	_ = os.Chtimes(filepath.Join(dir, fileEvents), future, future)
	a, _ := s.Activity(url.Values{})
	if len(a.Items) != 1 || a.Skipped != 0 {
		t.Fatalf("torn line: %+v", a)
	}
}

func TestActivityReadsOnlyBoundedTail(t *testing.T) {
	s, dir := newTestService(t)
	var b strings.Builder
	n := 0
	for b.Len() < maxEventWindow+200_000 {
		n++
		b.WriteString(eventLine(n, "tick", "collector", "r"))
	}
	writeRaw(t, dir, fileEvents, b.String())
	a, err := s.Activity(url.Values{"limit": {"200"}})
	if err != nil || !a.WindowTruncated || a.LatestSeq != int64(n) || len(a.Items) != 200 || a.Skipped != 0 {
		t.Fatalf("truncated = %v latest=%d n=%d items=%d skipped=%d err=%v", a.WindowTruncated, a.LatestSeq, n, len(a.Items), a.Skipped, err)
	}
}

// ---- ollama ----

func TestOllamaProbe(t *testing.T) {
	var hits int
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		if r.URL.Path != "/api/ps" {
			http.NotFound(w, r)
			return
		}
		_, _ = w.Write([]byte(`{"models":[{"name":"qwen3.5:4b","size":3000,"size_vram":2000,"expires_at":"2026-12-24T12:05:00Z"}]}`))
	}))
	defer ts.Close()
	s := NewService(Config{Enabled: true, Dir: t.TempDir(), OllamaURL: ts.URL})
	st := s.OllamaStatus()
	if !st.Configured || st.Reachable == nil || !*st.Reachable || len(st.LoadedModels) != 1 || st.LoadedModels[0].SizeVRAMBytes != 2000 {
		t.Fatalf("status = %+v", st)
	}
	s.OllamaStatus()
	s.OllamaStatus()
	if hits != 1 {
		t.Fatalf("probe not cached: %d requests", hits)
	}
	ts.Close()
	s2 := NewService(Config{Enabled: true, Dir: t.TempDir(), OllamaURL: ts.URL})
	if st := s2.OllamaStatus(); st.Reachable == nil || *st.Reachable || st.Error != "unreachable" {
		t.Fatalf("unreachable = %+v", st)
	}
}

func TestOllamaProbeRefusesNonLoopback(t *testing.T) {
	for _, u := range []string{"http://example.com:11434", "http://192.168.1.50:11434", "ftp://127.0.0.1", "http://user:pw@127.0.0.1:11434", "://bad"} {
		st := NewService(Config{Enabled: true, OllamaURL: u}).OllamaStatus()
		if !st.Configured || st.Error != "misconfigured" || st.Reachable != nil {
			t.Fatalf("%s: %+v", u, st)
		}
	}
	if st := NewService(Config{Enabled: true}).OllamaStatus(); st.Configured {
		t.Fatalf("unconfigured probe: %+v", st)
	}
}

// ---- safety ----

// The research package must stay unable to reach trading, account, signing or
// exchange code: a dashboard bug must never be able to place an order.
func TestPackageHasNoTradingImports(t *testing.T) {
	forbidden := []string{"/services", "/infrastructure/exchange", "/infrastructure/signing", "/signingsession",
		"/keycache", "/handlers", "/domain/models", "/infrastructure/typesafe"}
	files, _ := filepath.Glob("*.go")
	fset := token.NewFileSet()
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		parsed, err := parser.ParseFile(fset, f, nil, parser.ImportsOnly)
		if err != nil {
			t.Fatal(err)
		}
		for _, imp := range parsed.Imports {
			path := strings.Trim(imp.Path.Value, `"`)
			if !strings.HasPrefix(path, "hyperliquid-go/") {
				continue
			}
			for _, bad := range forbidden {
				if strings.Contains(path, bad) {
					t.Fatalf("%s imports %s", f, path)
				}
			}
		}
	}
}

func TestPaginationExactBoundaryHasNoNextPage(t *testing.T) {
	s, dir := newTestService(t)
	var items []map[string]any
	for i := 0; i < 4; i++ {
		items = append(items, map[string]any{"id": fmt.Sprintf("H-%d", i), "status": "proposed"})
	}
	writeJSON(t, dir, fileHypotheses, collection(fixedNow, items...))
	r, _ := s.List("hypotheses", url.Values{"limit": {"2"}, "offset": {"2"}})
	if len(r.Items) != 2 || r.Page.NextOffset != nil {
		t.Fatalf("a page ending exactly at the last record has no next page: %+v", r.Page)
	}
	r, _ = s.List("hypotheses", url.Values{"limit": {"4"}})
	if r.Page.NextOffset != nil {
		t.Fatalf("full single page must not advertise a next page: %+v", r.Page)
	}
}
