package research

import (
	"encoding/json"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Analytical model registry views. The registry is produced by an isolated, read-only exporter
// (research/registry/export_registry.py) and published as atomic JSON snapshots. This file only reads
// them: it never computes model results and never touches the research databases.

var modelIDPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,63}$`)

// LifecycleStatuses is the closed set of model lifecycle values. Unknown published values are shown as "unknown".
var LifecycleStatuses = []string{
	"planned", "awaiting_data", "under_development", "training", "evaluating", "experimental", "inconclusive", "rejected",
	"awaiting_independent_validation", "under_independent_validation", "independently_validated", "degraded", "suspended", "retired",
}

// ErrNotFound is returned (wrapped in NotFoundError) for unknown model IDs.
type NotFoundError struct{ Msg string }

func (e *NotFoundError) Error() string { return e.Msg }

// ExporterStatus mirrors exporter_status.json so clients can see failed exports.
type ExporterStatus struct {
	State         string  `json:"state"`
	LastAttemptAt *string `json:"last_attempt_at"`
	LastSuccessAt *string `json:"last_success_at"`
	Error         *string `json:"error"`
}

// forbiddenWhenSealed are result keys that must never survive inside a sealed record.
var forbiddenWhenSealed = map[string]bool{
	"value": true, "delta": true, "relative": true, "interval95": true, "final": true, "accuracy": true, "brier": true,
	"ece": true, "bias": true, "offsets": true, "negative_blocks": true, "assets_results": true,
}

// redactSealed removes result fields from any object marked sealed (defense in depth: the exporter already
// withholds them). Descends through arrays and objects.
func redactSealed(v any) {
	switch t := v.(type) {
	case map[string]any:
		sealed := false
		if b, ok := t["sealed"].(bool); ok && b {
			sealed = true
		}
		if st, ok := t["status"].(string); ok && st == "sealed" {
			sealed = true
		}
		if sealed {
			for k := range forbiddenWhenSealed {
				if _, ok := t[k]; ok {
					if k == "final" || k == "value" || k == "delta" || k == "relative" || k == "interval95" {
						if k == "final" {
							delete(t, k)
						} else {
							t[k] = nil
						}
					} else {
						delete(t, k)
					}
				}
			}
		}
		for _, c := range t {
			redactSealed(c)
		}
	case []any:
		for _, c := range t {
			redactSealed(c)
		}
	}
}

func (s *Service) exporterStatus() *ExporterStatus {
	r := s.loadIn(s.cfg.RegistryDir, "exporter_status.json", false, nil)
	if r.snap == nil {
		return nil
	}
	out := &ExporterStatus{}
	d := r.snap.Data
	out.State, _ = d["state"].(string)
	if v, ok := d["last_attempt_at"].(string); ok {
		out.LastAttemptAt = &v
	}
	if v, ok := d["last_success_at"].(string); ok {
		out.LastSuccessAt = &v
	}
	if v, ok := d["error"].(string); ok {
		out.Error = &v
	}
	return out
}

// registryFreshness uses the manifest time: it is written last, after every file of a generation.
func (s *Service) registryFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.cfg.RegistryDir, "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	if t == nil {
		return Freshness{StaleAfterSeconds: int(s.cfg.RegistryStaleAfter / time.Second), Stale: true}
	}
	g := t.GeneratedAt
	age := s.now().Sub(g).Seconds()
	if age < 0 {
		age = 0
	}
	return Freshness{GeneratedAt: &g, AgeSeconds: &age, Stale: time.Duration(age*float64(time.Second)) > s.cfg.RegistryStaleAfter,
		StaleAfterSeconds: int(s.cfg.RegistryStaleAfter / time.Second)}
}

func (s *Service) registryObject(file string, mutate func(map[string]any)) ObjectResponse {
	res := s.loadIn(s.cfg.RegistryDir, file, false, nil)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.registryFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The analytical model registry has not been published yet."
	}
	if res.snap != nil {
		// Copy: cached snapshots are shared and must never be mutated.
		b, _ := json.Marshal(res.snap.Data)
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
		if mutate != nil {
			mutate(out.Data)
		}
	}
	if s.Enabled() {
		out.Exporter = s.exporterStatus()
	}
	return out
}

// RegistrySummary serves GET /api/research/analytical-models/summary.
func (s *Service) RegistrySummary() ObjectResponse { return s.registryObject("summary.json", nil) }

// MLEngine serves GET /api/research/ml-engine.
func (s *Service) MLEngine() ObjectResponse { return s.registryObject("ml_engine.json", nil) }

// ModelValidation serves GET /api/research/model-validation (sealed fields never pass through).
func (s *Service) ModelValidation() ObjectResponse {
	return s.registryObject("validation.json", func(d map[string]any) {
		if sealed, _ := d["sealed"].(bool); sealed || d["final"] == nil {
			delete(d, "final")
			d["sealed"] = true
		}
	})
}

// ModelImprovement serves GET /api/research/model-improvement.
func (s *Service) ModelImprovement() ObjectResponse { return s.registryObject("improvement.json", nil) }

func normalizeModelRows(snap *snapshot) {
	for _, it := range snap.Items {
		it["record_type"] = "analytical_model"
		raw, _ := it["lifecycle"].(string)
		if !contains(LifecycleStatuses, raw) {
			it["lifecycle_raw"] = it["lifecycle"]
			it["lifecycle"] = "unknown"
		}
		if pm, ok := it["primary_metric"].(map[string]any); ok {
			if st, _ := pm["status"].(string); st == "sealed" {
				pm["value"], pm["delta"], pm["relative"], pm["interval95"] = nil, nil, nil, nil
			}
		}
	}
	sort.SliceStable(snap.Items, func(i, j int) bool {
		a, _ := snap.Items[i]["family"].(string)
		b, _ := snap.Items[j]["family"].(string)
		if a != b {
			return a < b
		}
		ai, _ := snap.Items[i]["id"].(string)
		bi, _ := snap.Items[j]["id"].(string)
		return ai < bi
	})
}

var modelSortKeys = map[string]func(map[string]any) any{
	"id": func(m map[string]any) any { return m["id"] }, "name": func(m map[string]any) any { return m["name"] },
	"family": func(m map[string]any) any { return m["family"] }, "lifecycle": func(m map[string]any) any { return m["lifecycle"] },
	"version": func(m map[string]any) any { return m["version"] }, "last_training_at": func(m map[string]any) any { return m["last_training_at"] },
	"last_evaluation_at": func(m map[string]any) any { return m["last_evaluation_at"] },
	"training_n":         func(m map[string]any) any { return m["training_n"] }, "evaluation_n": func(m map[string]any) any { return m["evaluation_n"] },
	"improvement":    func(m map[string]any) any { pm, _ := m["primary_metric"].(map[string]any); return pm["delta"] },
	"primary_metric": func(m map[string]any) any { pm, _ := m["primary_metric"].(map[string]any); return pm["value"] },
	"versions":       func(m map[string]any) any { return m["versions_count"] },
}

// less orders two JSON scalars; nil sorts last regardless of direction (handled by the caller).
func lessAny(a, b any) bool {
	switch x := a.(type) {
	case float64:
		y, _ := b.(float64)
		return x < y
	case string:
		y, _ := b.(string)
		return x < y
	case bool:
		y, _ := b.(bool)
		return !x && y
	}
	return false
}

func listContains(v any, want string) bool {
	arr, _ := v.([]any)
	for _, x := range arr {
		if s, ok := x.(string); ok && s == want {
			return true
		}
	}
	return false
}

// ModelListQuery is the validated query for the model list.
type ModelListQuery struct {
	Limit, Offset int
	Q             string
	Exact         map[string]string
	Contains      map[string]string
	DataAvailable *bool
	Sort          string
	Desc          bool
}

func parseModelQuery(v url.Values) (ModelListQuery, error) {
	q := ModelListQuery{Limit: DefaultLimit, Exact: map[string]string{}, Contains: map[string]string{}}
	if raw := v.Get("limit"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 1 || n > MaxLimit {
			return q, badQuery("limit must be an integer between 1 and " + strconv.Itoa(MaxLimit))
		}
		q.Limit = n
	}
	if raw := v.Get("offset"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 0 || n > maxOffset {
			return q, badQuery("offset must be a non-negative integer")
		}
		q.Offset = n
	}
	if raw := strings.TrimSpace(v.Get("q")); raw != "" {
		if len(raw) > maxQueryLen {
			return q, badQuery("q is too long")
		}
		q.Q = strings.ToLower(raw)
	}
	for _, p := range []struct{ param, field string }{{"family", "family"}, {"lifecycle", "lifecycle"}, {"timeframe", "timeframe"}, {"horizon", "horizon"},
		{"version", "version"}, {"validation_stage", "validation_stage"}, {"trend", "trend"}, {"subfamily", "subfamily"}} {
		if raw := strings.TrimSpace(v.Get(p.param)); raw != "" {
			if len(raw) > 80 {
				return q, badQuery(p.param + " is too long")
			}
			if p.param == "lifecycle" && !contains(LifecycleStatuses, raw) {
				return q, badQuery("unknown lifecycle " + strconv.Quote(truncate(raw, 40)))
			}
			if p.param == "trend" && raw != "improving" && raw != "deteriorating" && raw != "unchanged" {
				return q, badQuery("trend must be improving, deteriorating or unchanged")
			}
			q.Exact[p.field] = raw
		}
	}
	for _, p := range []struct{ param, field string }{{"asset", "assets"}, {"evaluation_type", "evaluation_types"}} {
		if raw := strings.TrimSpace(v.Get(p.param)); raw != "" {
			if len(raw) > 40 {
				return q, badQuery(p.param + " is too long")
			}
			q.Contains[p.field] = raw
		}
	}
	if raw := v.Get("data_available"); raw != "" {
		b, err := strconv.ParseBool(raw)
		if err != nil {
			return q, badQuery("data_available must be true or false")
		}
		q.DataAvailable = &b
	}
	if raw := v.Get("sort"); raw != "" {
		if _, ok := modelSortKeys[raw]; !ok {
			return q, badQuery("unknown sort key")
		}
		q.Sort = raw
	}
	switch v.Get("dir") {
	case "", "asc":
	case "desc":
		q.Desc = true
	default:
		return q, badQuery("dir must be asc or desc")
	}
	return q, nil
}

func modelMatches(m map[string]any, q ModelListQuery) bool {
	for f, want := range q.Exact {
		got, _ := m[f].(string)
		if f == "version" {
			got = anyString(m[f])
		}
		if got != want {
			return false
		}
	}
	for f, want := range q.Contains {
		if !listContains(m[f], want) {
			return false
		}
	}
	if q.DataAvailable != nil {
		if b, _ := m["data_available"].(bool); b != *q.DataAvailable {
			return false
		}
	}
	if q.Q != "" {
		hit := false
		for _, f := range []string{"id", "name", "family_name", "subfamily_name", "target"} {
			if strings.Contains(strings.ToLower(str(m, f)), q.Q) {
				hit = true
				break
			}
		}
		if !hit {
			return false
		}
	}
	return true
}

func anyString(v any) string {
	switch t := v.(type) {
	case string:
		return t
	case float64:
		return strconv.FormatFloat(t, 'f', -1, 64)
	}
	return ""
}

// AnalyticalModels serves GET /api/research/analytical-models.
func (s *Service) AnalyticalModels(params url.Values) (ListResponse, error) {
	q, err := parseModelQuery(params)
	if err != nil {
		return ListResponse{}, err
	}
	res := s.loadIn(s.cfg.RegistryDir, "models.json", true, normalizeModelRows)
	out := ListResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.registryFreshness(res), Items: []map[string]any{},
		Page: Page{Limit: q.Limit, Offset: q.Offset}, Caveats: []string{
			"Metrics differ by model and are never combined into one score.",
			"Probability scores measure forecast quality, not trading profitability.",
			"Retrospective results are not future predictive performance."}}
	if s.Enabled() {
		out.Exporter = s.exporterStatus()
	}
	if res.snap == nil {
		return out, nil
	}
	out.Skipped = res.snap.Skipped
	filtered := make([]map[string]any, 0, len(res.snap.Items))
	for _, it := range res.snap.Items {
		if modelMatches(it, q) {
			filtered = append(filtered, it)
		}
	}
	if q.Sort != "" {
		key := modelSortKeys[q.Sort]
		sorted := append([]map[string]any(nil), filtered...)
		sort.SliceStable(sorted, func(i, j int) bool {
			a, b := key(sorted[i]), key(sorted[j])
			if a == nil || b == nil {
				return a != nil && b == nil // nulls last in both directions
			}
			if q.Desc {
				return lessAny(b, a)
			}
			return lessAny(a, b)
		})
		filtered = sorted
	}
	out.Page.Total = len(filtered)
	if q.Offset < len(filtered) {
		end := q.Offset + q.Limit
		if end >= len(filtered) {
			end = len(filtered)
		} else {
			next := end
			out.Page.NextOffset = &next
		}
		out.Items = filtered[q.Offset:end]
	}
	if len(res.snap.Items) == 0 {
		out.State = StateEmpty
		out.Message = "No analytical models are registered."
	}
	return out, nil
}

// knownModel verifies the ID syntactically and against the published index, so only registered models can
// ever cause a file to be opened.
func (s *Service) knownModel(id string) error {
	if !modelIDPattern.MatchString(id) {
		return badQuery("invalid model id")
	}
	idx := s.loadIn(s.cfg.RegistryDir, "models.json", true, normalizeModelRows)
	if idx.snap == nil {
		return nil // the caller reports unavailable/disabled through the normal envelope
	}
	for _, it := range idx.snap.Items {
		if it["id"] == id {
			return nil
		}
	}
	return &NotFoundError{Msg: "model not found"}
}

func (s *Service) modelDetail(id string) (ObjectResponse, error) {
	if err := s.knownModel(id); err != nil {
		return ObjectResponse{}, err
	}
	return s.registryObject("models/"+id+".json", nil), nil
}

// AnalyticalModel serves GET /api/research/analytical-models/:id.
func (s *Service) AnalyticalModel(id string) (ObjectResponse, error) {
	return s.modelDetail(id)
}

// ModelSection pages one array section (versions, evaluations, patterns...) of a model's detail record.
func (s *Service) ModelSection(id, section string, params url.Values) (ListResponse, error) {
	if err := s.knownModel(id); err != nil {
		return ListResponse{}, err
	}
	limit, offset := DefaultLimit, 0
	if raw := params.Get("limit"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 1 || n > MaxLimit {
			return ListResponse{}, badQuery("limit must be an integer between 1 and " + strconv.Itoa(MaxLimit))
		}
		limit = n
	}
	if raw := params.Get("offset"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 0 || n > maxOffset {
			return ListResponse{}, badQuery("offset must be a non-negative integer")
		}
		offset = n
	}
	kind := strings.TrimSpace(params.Get("kind"))
	detail := s.loadIn(s.cfg.RegistryDir, "models/"+id+".json", false, nil)
	out := ListResponse{APIVersion: APIVersion, State: detail.state, Message: detail.message, Freshness: s.registryFreshness(detail), Items: []map[string]any{}, Page: Page{Limit: limit, Offset: offset}}
	if s.Enabled() {
		out.Exporter = s.exporterStatus()
	}
	if detail.snap == nil {
		return out, nil
	}
	var arr []any
	switch section {
	case "versions", "evaluations":
		arr, _ = detail.snap.Data[section].([]any)
	case "mistakes":
		m, _ := detail.snap.Data["mistakes"].(map[string]any)
		out.Caveats = []string{str(m, "note")}
		patterns, _ := m["patterns"].([]any)
		corrections, _ := m["corrections"].([]any)
		for _, p := range patterns {
			if pm, ok := p.(map[string]any); ok {
				c := cloneMap(pm)
				c["record"] = "pattern"
				arr = append(arr, c)
			}
		}
		for _, p := range corrections {
			if pm, ok := p.(map[string]any); ok {
				c := cloneMap(pm)
				c["record"] = "correction"
				arr = append(arr, c)
			}
		}
	default:
		return ListResponse{}, badQuery("unknown section")
	}
	items := make([]map[string]any, 0, len(arr))
	for _, a := range arr {
		m, ok := a.(map[string]any)
		if !ok {
			continue
		}
		if kind != "" && str(m, "kind") != kind && str(m, "record") != kind {
			continue
		}
		c := cloneMap(m)
		redactSealed(c)
		items = append(items, c)
	}
	out.Page.Total = len(items)
	if offset < len(items) {
		end := offset + limit
		if end >= len(items) {
			end = len(items)
		} else {
			next := end
			out.Page.NextOffset = &next
		}
		out.Items = items[offset:end]
	}
	if len(items) == 0 && out.State == StateOK {
		out.State = StateEmpty
	}
	return out, nil
}

// ModelMistakesSummary returns the mistakes object (state, observed, ladder) alongside the paged records.
func (s *Service) ModelMistakes(id string) (ObjectResponse, error) {
	if err := s.knownModel(id); err != nil {
		return ObjectResponse{}, err
	}
	res := s.registryObject("models/"+id+".json", nil)
	m, _ := res.Data["mistakes"].(map[string]any)
	if m == nil {
		m = map[string]any{}
	}
	res.Data = m
	return res, nil
}

// ModelPredictions serves GET /api/research/analytical-models/:id/predictions (paged, newest first).
func (s *Service) ModelPredictions(id string, params url.Values) (ListResponse, error) {
	if err := s.knownModel(id); err != nil {
		return ListResponse{}, err
	}
	q, err := parseListQuery(params, collectionSpec{statusField: "status", statusEnum: []string{"matured", "pending"},
		exactParams: map[string]string{"asset": "asset", "error_type": "error_type", "call": "call"}})
	if err != nil {
		return ListResponse{}, err
	}
	res := s.loadIn(s.cfg.RegistryDir, "predictions/"+id+".json", true, nil)
	out := ListResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.registryFreshness(res), Items: []map[string]any{}, Page: Page{Limit: q.Limit, Offset: q.Offset},
		Caveats: []string{"Probabilities measure forecast quality, not trading profit. Pending forecasts have no outcome yet."}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "This model has no stored predictions."
	}
	if s.Enabled() {
		out.Exporter = s.exporterStatus()
	}
	if res.snap == nil {
		return out, nil
	}
	spec := collectionSpec{statusField: "status", searchFields: nil}
	filtered := make([]map[string]any, 0, len(res.snap.Items))
	for _, it := range res.snap.Items {
		if matches(it, q, spec) {
			filtered = append(filtered, it)
		}
	}
	out.Page.Total = len(filtered)
	if q.Offset < len(filtered) {
		end := q.Offset + q.Limit
		if end >= len(filtered) {
			end = len(filtered)
		} else {
			next := end
			out.Page.NextOffset = &next
		}
		out.Items = filtered[q.Offset:end]
	}
	if len(res.snap.Items) == 0 {
		out.State = StateEmpty
	}
	return out, nil
}

func cloneMap(m map[string]any) map[string]any {
	b, _ := json.Marshal(m)
	var out map[string]any
	_ = json.Unmarshal(b, &out)
	return out
}
