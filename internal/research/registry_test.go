package research

import (
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func newRegistryService(t *testing.T) (*Service, string) {
	t.Helper()
	dir := t.TempDir()
	reg := filepath.Join(dir, "registry")
	if err := os.MkdirAll(filepath.Join(reg, "models"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(reg, "predictions"), 0o700); err != nil {
		t.Fatal(err)
	}
	s := NewService(Config{Enabled: true, Dir: filepath.Join(dir, "publish"), RegistryDir: reg, StaleAfter: 5 * time.Minute, RegistryStaleAfter: 20 * time.Minute})
	s.now = func() time.Time { return fixedNow }
	return s, reg
}

func modelRow(id, family, lifecycle string, extra map[string]any) map[string]any {
	m := map[string]any{"id": id, "name": "Model " + id, "family": family, "family_name": family, "lifecycle": lifecycle, "version": "1", "assets": []string{"BTC"},
		"timeframe": "4h", "horizon": "8h", "evaluation_types": []string{"walk_forward"}, "data_available": true, "versions_count": 1,
		"primary_metric": map[string]any{"name": "Brier", "value": 0.2, "delta": -0.01, "status": "better"}}
	for k, v := range extra {
		m[k] = v
	}
	return m
}

func seedRegistry(t *testing.T, reg string) {
	t.Helper()
	writeJSON(t, reg, "manifest.json", object(fixedNow.Add(-time.Minute), map[string]any{"exporter_version": "1"}))
	writeJSON(t, reg, "exporter_status.json", object(fixedNow, map[string]any{"state": "ok", "last_attempt_at": "2026-12-24T12:00:00Z", "last_success_at": "2026-12-24T12:00:00Z"}))
	writeJSON(t, reg, "models.json", collection(fixedNow,
		modelRow("ml-a", "machine_learning", "experimental", map[string]any{"assets": []string{"BTC"}, "trend": "improving", "primary_metric": map[string]any{"name": "Brier", "value": 0.24, "delta": -0.002, "status": "better"}}),
		modelRow("stat-b", "statistical", "rejected", map[string]any{"assets": []string{"BTC", "ETH"}, "evaluation_types": []string{"retrospective"}, "primary_metric": map[string]any{"name": "CRPS", "value": 81.0, "delta": 0.5, "status": "worse"}}),
		modelRow("frozen-c", "machine_learning", "awaiting_independent_validation", map[string]any{"validation_stage": "awaiting_first_issue", "primary_metric": map[string]any{"name": "Delta", "value": 0.123, "delta": -0.5, "interval95": []float64{-1, 0}, "status": "sealed"}}),
		modelRow("weird-d", "technical", "totally_new_state", map[string]any{"data_available": false}),
	))
	writeJSON(t, reg, "models/ml-a.json", object(fixedNow, map[string]any{
		"id": "ml-a", "versions": []any{map[string]any{"version": 1}, map[string]any{"version": 2}, map[string]any{"version": 3}},
		"evaluations": []any{map[string]any{"id": "e1", "kind": "training_run"}, map[string]any{"id": "e2", "kind": "walk_forward"}},
		"mistakes":    map[string]any{"state": "no_matured_predictions", "note": "none yet", "patterns": []any{map[string]any{"id": "p1", "kind": "candidate_failure_flag"}}, "corrections": []any{map[string]any{"id": "c1"}}}}))
	writeJSON(t, reg, "predictions/ml-a.json", collection(fixedNow,
		map[string]any{"id": "BTC:1", "asset": "BTC", "status": "matured", "error_type": "false_up", "call": "up"},
		map[string]any{"id": "BTC:2", "asset": "BTC", "status": "pending", "call": "down"}))
	writeJSON(t, reg, "models/frozen-c.json", object(fixedNow, map[string]any{"id": "frozen-c", "performance": map[string]any{"primary": map[string]any{"sealed": true, "value": 0.1, "delta": -0.3, "interval95": []float64{-1, 0}}},
		"evaluations": []any{map[string]any{"id": "x", "sealed": true, "final": map[string]any{"status": "passed"}, "brier": 0.2, "coverage": map[string]any{"matched_pairs": 3}}}}))
}

func TestRegistryDisabledAndUnavailable(t *testing.T) {
	d := NewService(Config{Enabled: false, Dir: t.TempDir()})
	if r, err := d.AnalyticalModels(url.Values{}); err != nil || r.State != StateDisabled || len(r.Items) != 0 {
		t.Fatalf("disabled list = %+v %v", r, err)
	}
	if o := d.MLEngine(); o.State != StateDisabled {
		t.Fatalf("disabled engine = %s", o.State)
	}
	s, _ := newRegistryService(t)
	if r, _ := s.AnalyticalModels(url.Values{}); r.State != StateUnavailable || r.Freshness.GeneratedAt != nil || !r.Freshness.Stale {
		t.Fatalf("unavailable list = %+v", r)
	}
	if o := s.ModelValidation(); o.State != StateUnavailable {
		t.Fatalf("validation = %s", o.State)
	}
	if _, err := s.AnalyticalModel("ml-a"); err != nil { // index missing: defers to unavailable envelope
		t.Fatalf("detail with no index should not 404: %v", err)
	}
}

func TestRegistryListFilterSortPage(t *testing.T) {
	s, reg := newRegistryService(t)
	seedRegistry(t, reg)
	all, err := s.AnalyticalModels(url.Values{})
	if err != nil || all.Page.Total != 4 || all.State != StateOK {
		t.Fatalf("all = %+v %v", all.Page, err)
	}
	if all.Exporter == nil || all.Exporter.State != "ok" {
		t.Fatalf("exporter status missing: %+v", all.Exporter)
	}
	byID := map[string]map[string]any{}
	for _, it := range all.Items {
		byID[it["id"].(string)] = it
	}
	if byID["weird-d"]["lifecycle"] != "unknown" || byID["weird-d"]["lifecycle_raw"] != "totally_new_state" {
		t.Fatalf("unknown lifecycle must not be trusted: %v", byID["weird-d"])
	}
	cases := map[string]int{"family=machine_learning": 2, "lifecycle=rejected": 1, "asset=ETH": 1, "evaluation_type=retrospective": 1, "trend=improving": 1,
		"validation_stage=awaiting_first_issue": 1, "data_available=false": 1, "q=model+stat": 1, "timeframe=4h": 4, "version=1": 4}
	for qs, want := range cases {
		v, _ := url.ParseQuery(qs)
		r, err := s.AnalyticalModels(v)
		if err != nil || r.Page.Total != want {
			t.Fatalf("%s: total=%d err=%v want %d", qs, r.Page.Total, err, want)
		}
	}
	v, _ := url.ParseQuery("sort=improvement&dir=desc")
	r, _ := s.AnalyticalModels(v)
	if r.Items[0]["id"] != "stat-b" {
		t.Fatalf("sort desc first = %v", r.Items[0]["id"])
	}
	v, _ = url.ParseQuery("limit=2&offset=2&sort=name")
	r, _ = s.AnalyticalModels(v)
	if len(r.Items) != 2 || r.Page.NextOffset != nil || r.Page.Total != 4 {
		t.Fatalf("page = %+v items=%d", r.Page, len(r.Items))
	}
	for _, bad := range []string{"limit=0", "limit=999", "lifecycle=bogus", "trend=sideways", "sort=password", "dir=up", "data_available=maybe", "offset=-1"} {
		v, _ := url.ParseQuery(bad)
		var bq *BadQueryError
		if _, err := s.AnalyticalModels(v); !errors.As(err, &bq) {
			t.Fatalf("%s should be rejected, got %v", bad, err)
		}
	}
}

func TestRegistryDetailSectionsAndIDValidation(t *testing.T) {
	s, reg := newRegistryService(t)
	seedRegistry(t, reg)
	d, err := s.AnalyticalModel("ml-a")
	if err != nil || d.Data["id"] != "ml-a" {
		t.Fatalf("detail = %v %v", d.Data["id"], err)
	}
	var nf *NotFoundError
	if _, err := s.AnalyticalModel("not-registered"); !errors.As(err, &nf) {
		t.Fatalf("unknown id must 404, got %v", err)
	}
	for _, id := range []string{"../manifest", "ML-A", "a/b", "..%2f", "", "a b", "x" + string(make([]byte, 70))} {
		var bq *BadQueryError
		if _, err := s.AnalyticalModel(id); !errors.As(err, &bq) {
			t.Fatalf("id %q must be rejected as invalid, got %v", id, err)
		}
	}
	vs, _ := s.ModelSection("ml-a", "versions", url.Values{"limit": {"2"}})
	if vs.Page.Total != 3 || len(vs.Items) != 2 || vs.Page.NextOffset == nil {
		t.Fatalf("versions = %+v", vs.Page)
	}
	ev, _ := s.ModelSection("ml-a", "evaluations", url.Values{"kind": {"training_run"}})
	if ev.Page.Total != 1 {
		t.Fatalf("eval kind filter = %d", ev.Page.Total)
	}
	mk, _ := s.ModelSection("ml-a", "mistakes", url.Values{})
	if mk.Page.Total != 2 {
		t.Fatalf("mistakes records = %d", mk.Page.Total)
	}
	if _, err := s.ModelSection("ml-a", "secrets", url.Values{}); err == nil {
		t.Fatal("unknown section must be rejected")
	}
	m, _ := s.ModelMistakes("ml-a")
	if m.Data["state"] != "no_matured_predictions" {
		t.Fatalf("mistakes object = %v", m.Data)
	}
	pr, _ := s.ModelPredictions("ml-a", url.Values{"status": {"matured"}})
	if pr.Page.Total != 1 || pr.Items[0]["error_type"] != "false_up" {
		t.Fatalf("predictions = %+v", pr.Page)
	}
	if _, err := s.ModelPredictions("ml-a", url.Values{"status": {"bogus"}}); err == nil {
		t.Fatal("bad status must be rejected")
	}
	if p, _ := s.ModelPredictions("stat-b", url.Values{}); p.State != StateUnavailable {
		t.Fatalf("model without predictions = %s", p.State)
	}
}

func TestSealedRecordsAreRedactedEvenIfPublished(t *testing.T) {
	s, reg := newRegistryService(t)
	seedRegistry(t, reg)
	writeJSON(t, reg, "validation.json", object(fixedNow, map[string]any{"sealed": true, "final": map[string]any{"status": "passed", "delta": -1.0},
		"coverage": map[string]any{"matched_pairs": 5}, "pipeline": map[string]any{"status": "waiting"}}))
	v := s.ModelValidation()
	if _, ok := v.Data["final"]; ok {
		t.Fatalf("sealed validation leaked final: %v", v.Data)
	}
	if v.Data["sealed"] != true || v.Data["coverage"].(map[string]any)["matched_pairs"] != 5.0 {
		t.Fatalf("coverage must survive: %v", v.Data)
	}
	// a document claiming to be unsealed but carrying no final report is still sealed
	writeJSON(t, reg, "validation.json", object(fixedNow, map[string]any{"sealed": false, "final": nil, "coverage": map[string]any{}}))
	if v := s.ModelValidation(); v.Data["sealed"] != true {
		t.Fatalf("missing final => sealed, got %v", v.Data["sealed"])
	}
	d, _ := s.AnalyticalModel("frozen-c")
	prim := d.Data["performance"].(map[string]any)["primary"].(map[string]any)
	if prim["value"] != nil || prim["delta"] != nil || prim["interval95"] != nil {
		t.Fatalf("sealed primary leaked: %v", prim)
	}
	ev := d.Data["evaluations"].([]any)[0].(map[string]any)
	if _, ok := ev["final"]; ok || ev["brier"] != nil {
		t.Fatalf("sealed evaluation leaked: %v", ev)
	}
	if ev["coverage"].(map[string]any)["matched_pairs"] != 3.0 {
		t.Fatal("coverage inside sealed evaluation must remain")
	}
	r, _ := s.AnalyticalModels(url.Values{"lifecycle": {"awaiting_independent_validation"}})
	pm := r.Items[0]["primary_metric"].(map[string]any)
	if pm["value"] != nil || pm["delta"] != nil || pm["interval95"] != nil {
		t.Fatalf("sealed row leaked: %v", pm)
	}
}

func TestRegistryResponsesDoNotMutateCachedSnapshots(t *testing.T) {
	s, reg := newRegistryService(t)
	seedRegistry(t, reg)
	a, _ := s.AnalyticalModel("frozen-c")
	delete(a.Data, "performance")
	b, _ := s.AnalyticalModel("frozen-c")
	if _, ok := b.Data["performance"]; !ok {
		t.Fatal("caller mutation leaked into the shared cache")
	}
}

func TestRegistryStalenessAndExporterFailureVisible(t *testing.T) {
	s, reg := newRegistryService(t)
	seedRegistry(t, reg)
	writeJSON(t, reg, "manifest.json", object(fixedNow.Add(-40*time.Minute), map[string]any{}))
	writeJSON(t, reg, "exporter_status.json", object(fixedNow, map[string]any{"state": "error", "error": "OperationalError: database is locked", "last_success_at": "2026-12-24T11:00:00Z"}))
	r, _ := s.AnalyticalModels(url.Values{})
	if !r.Freshness.Stale || r.State != StateOK || r.Page.Total != 4 {
		t.Fatalf("stale registry must still serve last good data: stale=%v state=%s", r.Freshness.Stale, r.State)
	}
	if r.Exporter == nil || r.Exporter.State != "error" || r.Exporter.Error == nil || r.Exporter.LastSuccessAt == nil {
		t.Fatalf("exporter failure not surfaced: %+v", r.Exporter)
	}
}

func TestRegistryMalformedFilesAreInvalid(t *testing.T) {
	s, reg := newRegistryService(t)
	writeRaw(t, reg, "models.json", `{"schema_version":1,"generated_at":"2026-12-24T11:59:00Z","items":"nope"}`)
	if r, _ := s.AnalyticalModels(url.Values{}); r.State != StateInvalid {
		t.Fatalf("state = %s", r.State)
	}
	writeRaw(t, reg, "summary.json", `{"schema_version":2,"generated_at":"2026-12-24T11:59:00Z","data":{}}`)
	if o := s.RegistrySummary(); o.State != StateInvalid {
		t.Fatalf("future schema must be invalid, got %s", o.State)
	}
}

func TestRegistryDefaultDirIsSiblingOfPublishDir(t *testing.T) {
	s := NewService(Config{Enabled: true, Dir: "/data/research/runtime/publish"})
	if filepath.ToSlash(s.cfg.RegistryDir) != "/data/research/runtime/registry" {
		t.Fatalf("default registry dir = %s", s.cfg.RegistryDir)
	}
}

func TestPaperSectionsAreAllowlistedProjections(t *testing.T) {
	s, dir := newTestService(t)
	writeJSON(t, dir, filePaper, object(fixedNow, map[string]any{
		"assumptions": map[string]any{
			"P&L in USD": map[string]any{"Central": map[string]any{"total": 0}}, "Central decisions": []any{map[string]any{"coin": "BTC"}},
			"Knowledge integration": map[string]any{"required_pairs": 24}, "secret_internal_path": "/home/rajan/central-lab/state/ledger.db",
		},
		"open_positions": []any{}, "hypothesis_progress": map[string]any{"tests": 6}, "ml_learning": map[string]any{"items": []any{}},
		"real_execution_enabled": true, "private": "x",
	}))
	for name, want := range map[string]string{"portfolios": "pnl", "central": "decisions", "hypothesis-engine": "progress", "learning": "ml"} {
		r, err := s.PaperSection(name)
		if err != nil || r.State != StateOK {
			t.Fatalf("%s: %v %s", name, err, r.State)
		}
		if _, ok := r.Data[want]; !ok {
			t.Fatalf("%s missing %q: %v", name, want, r.Data)
		}
		if r.Data["real_execution_enabled"] != false || r.Data["mode"] != "research_only" {
			t.Fatalf("%s must pin execution flags: %v", name, r.Data)
		}
		for _, leaked := range []string{"secret_internal_path", "private", "assumptions"} {
			if _, ok := r.Data[leaked]; ok {
				t.Fatalf("%s leaked %s", name, leaked)
			}
		}
	}
	// absent paths stay absent: unavailable is not zero
	if r, _ := s.PaperSection("portfolios"); r.Data["funding_total_usd"] != nil {
		t.Fatalf("absent data must not be defaulted: %v", r.Data["funding_total_usd"])
	}
	if _, err := s.PaperSection("secrets"); err == nil {
		t.Fatal("unknown section must be rejected")
	}
	if d := NewService(Config{}).Ops(); d.State != StateDisabled {
		t.Fatalf("ops disabled state = %s", d.State)
	}
}
