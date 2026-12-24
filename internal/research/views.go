package research

import (
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Status enumerations. Unknown published values are never trusted: they are
// reported as "unknown" with the original kept in status_raw.
var (
	HypothesisStatuses = []string{"proposed", "testing", "supported", "rejected", "inconclusive", "retired"}
	ExperimentStatuses = []string{"pending", "running", "completed", "failed", "inconclusive", "cancelled"}
	FindingValidations = []string{"validated", "inconclusive", "rejected", "unverified"}
	FindingKinds       = []string{
		"supported_finding", "rejected_finding", "contradictory_evidence", "limitation",
		"unresolved_question", "failed_method", "historical_conclusion", "recommendation",
	}
)

const (
	DefaultLimit = 50
	MaxLimit     = 200
	maxOffset    = 1_000_000
	maxQueryLen  = 200
)

// Page describes one bounded slice of a collection.
type Page struct {
	Limit      int  `json:"limit"`
	Offset     int  `json:"offset"`
	Total      int  `json:"total"`
	NextOffset *int `json:"next_offset"`
}

// ListResponse is the envelope for collection endpoints.
type ListResponse struct {
	APIVersion int              `json:"api_version"`
	State      State            `json:"state"`
	Message    string           `json:"message,omitempty"`
	Freshness  Freshness        `json:"freshness"`
	Items      []map[string]any `json:"items"`
	Page       Page             `json:"page"`
	Skipped    int              `json:"skipped_invalid"`
	Caveats    []string         `json:"caveats,omitempty"`
	Exporter   *ExporterStatus  `json:"exporter,omitempty"`
}

// ObjectResponse is the envelope for object endpoints.
type ObjectResponse struct {
	APIVersion int             `json:"api_version"`
	State      State           `json:"state"`
	Message    string          `json:"message,omitempty"`
	Freshness  Freshness       `json:"freshness"`
	Data       map[string]any  `json:"data"`
	Exporter   *ExporterStatus `json:"exporter,omitempty"`
}

// ListQuery is a validated collection query.
type ListQuery struct {
	Limit    int
	Offset   int
	Q        string
	Statuses map[string]bool
	Exact    map[string]string // item field -> required value
}

type collectionSpec struct {
	file         string
	statusField  string
	statusEnum   []string
	exactParams  map[string]string // query parameter -> item field
	searchFields []string
	norm         func(*snapshot)
	caveats      []string
}

// BadQueryError is returned for client mistakes; handlers map it to HTTP 400.
type BadQueryError struct{ Msg string }

func (e *BadQueryError) Error() string { return e.Msg }

func badQuery(msg string) error { return &BadQueryError{Msg: msg} }

// ParseListQuery validates pagination and filter parameters against a spec.
func parseListQuery(v url.Values, spec collectionSpec) (ListQuery, error) {
	q := ListQuery{Limit: DefaultLimit}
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
	if raw := v.Get("status"); raw != "" {
		if spec.statusField == "" {
			return q, badQuery("status filter is not supported here")
		}
		q.Statuses = map[string]bool{}
		for _, part := range strings.Split(raw, ",") {
			part = strings.TrimSpace(part)
			if !contains(spec.statusEnum, part) {
				return q, badQuery("unknown status " + strconv.Quote(truncate(part, 40)))
			}
			q.Statuses[part] = true
		}
	}
	for param, field := range spec.exactParams {
		if raw := strings.TrimSpace(v.Get(param)); raw != "" {
			if len(raw) > maxQueryLen {
				return q, badQuery(param + " is too long")
			}
			if q.Exact == nil {
				q.Exact = map[string]string{}
			}
			q.Exact[field] = raw
		}
	}
	return q, nil
}

func contains(list []string, s string) bool {
	for _, v := range list {
		if v == s {
			return true
		}
	}
	return false
}

func truncate(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n]
}

func str(m map[string]any, k string) string {
	v, _ := m[k].(string)
	return v
}

func num(m map[string]any, k string) (float64, bool) {
	v, ok := m[k].(float64)
	return v, ok
}

func nonEmptyList(m map[string]any, k string) bool {
	switch v := m[k].(type) {
	case []any:
		return len(v) > 0
	case string:
		return v != ""
	}
	return false
}

func addWarning(item map[string]any, msg string) {
	w, _ := item["integrity_warnings"].([]any)
	item["integrity_warnings"] = append(w, msg)
}

// normalizeEnum validates field against enum, preserving unknown raw values.
func normalizeEnum(item map[string]any, field string, enum []string) {
	raw := str(item, field)
	if contains(enum, raw) {
		return
	}
	item[field+"_raw"] = item[field]
	item[field] = "unknown"
	addWarning(item, "Unrecognized "+field+"; shown as unknown.")
}

func itemTime(item map[string]any, fields ...string) time.Time {
	for _, f := range fields {
		if t, err := time.Parse(time.RFC3339, str(item, f)); err == nil {
			return t
		}
	}
	return time.Time{}
}

func sortNewestFirst(items []map[string]any, fields ...string) {
	sort.SliceStable(items, func(i, j int) bool {
		return itemTime(items[i], fields...).After(itemTime(items[j], fields...))
	})
}

func normalizeHypotheses(s *snapshot) {
	for _, it := range s.Items {
		it["record_type"] = "hypothesis" // an explanation under test, never a validated finding
		normalizeEnum(it, "status", HypothesisStatuses)
		switch str(it, "status") {
		case "supported", "rejected":
			if !nonEmptyList(it, "experiment_ids") {
				addWarning(it, "Status "+str(it, "status")+" has no associated experiment; treat as unverified.")
			}
		}
	}
	sortNewestFirst(s.Items, "created_at")
}

func normalizeExperiments(s *snapshot) {
	for _, it := range s.Items {
		it["record_type"] = "experiment"
		normalizeEnum(it, "status", ExperimentStatuses)
	}
	sortNewestFirst(s.Items, "started_at", "created_at")
}

// normalizeFindings enforces that a finding is only "validated" when it is
// traceable to both an experiment and a hypothesis. Generated explanations
// therefore cannot become validated facts by assertion alone.
func normalizeFindings(s *snapshot) {
	for _, it := range s.Items {
		it["record_type"] = "finding"
		normalizeEnum(it, "kind", FindingKinds)
		normalizeEnum(it, "validation", FindingValidations)
		if str(it, "validation") == "validated" {
			if str(it, "experiment_id") == "" || str(it, "hypothesis_id") == "" {
				it["validation_raw"] = "validated"
				it["validation"] = "unverified"
				addWarning(it, "Claimed validated but lacks an experiment_id and hypothesis_id trace; downgraded to unverified.")
			}
		}
	}
	sortNewestFirst(s.Items, "created_at")
}

// normalizeModelEvals derives accuracy only among scored responses. Unscored
// responses are never counted as incorrect and technical errors are reported
// separately from reasoning failures.
func normalizeModelEvals(s *snapshot) {
	for _, it := range s.Items {
		it["record_type"] = "model_evaluation"
		total, okT := num(it, "total")
		passed, okP := num(it, "passed")
		failed, okF := num(it, "failed")
		errs, okE := num(it, "errors")
		unscored, okU := num(it, "unscored")
		it["scored"] = nil
		it["accuracy_scored"] = nil
		it["technical_error_rate"] = nil
		if !(okT && okP && okF && okE && okU) {
			addWarning(it, "Missing count fields; derived metrics unavailable.")
			continue
		}
		if total < 0 || passed < 0 || failed < 0 || errs < 0 || unscored < 0 || passed+failed+errs+unscored != total {
			addWarning(it, "Counts are inconsistent (passed+failed+errors+unscored must equal total); derived metrics withheld.")
			continue
		}
		scored := passed + failed
		it["scored"] = scored
		if scored > 0 {
			it["accuracy_scored"] = passed / scored
		}
		if total > 0 {
			it["technical_error_rate"] = errs / total
		}
	}
	sortNewestFirst(s.Items, "evaluated_at")
}

var specs = map[string]collectionSpec{
	"hypotheses": {
		file: fileHypotheses, statusField: "status", statusEnum: HypothesisStatuses,
		exactParams:  map[string]string{"model": "originating_model"},
		searchFields: []string{"id", "title", "claim"},
		norm:         normalizeHypotheses,
		caveats:      []string{"A hypothesis is a proposed explanation under test. It is not a validated finding."},
	},
	"experiments": {
		file: fileExperiment, statusField: "status", statusEnum: ExperimentStatuses,
		exactParams:  map[string]string{"hypothesis_id": "hypothesis_id"},
		searchFields: []string{"id", "title", "methodology"},
		norm:         normalizeExperiments,
	},
	"findings": {
		file: fileFindings, statusField: "validation", statusEnum: FindingValidations,
		exactParams:  map[string]string{"kind": "kind", "hypothesis_id": "hypothesis_id", "experiment_id": "experiment_id"},
		searchFields: []string{"id", "title", "summary"},
		norm:         normalizeFindings,
		caveats:      []string{"Findings marked validated must trace to an experiment and a hypothesis; untraceable claims are downgraded to unverified."},
	},
	"model_evaluations": {
		file:         fileModelEvals,
		exactParams:  map[string]string{"model": "model", "benchmark": "benchmark"},
		searchFields: []string{"id", "model", "benchmark"},
		norm:         normalizeModelEvals,
		caveats: []string{
			"Accuracy is computed among scored responses only; unscored responses are not counted as incorrect.",
			"Benchmarks use different datasets, so accuracy is not comparable across benchmarks and does not establish statistically valid improvement.",
			"Benchmark accuracy does not imply financial profitability.",
		},
	},
}

func matches(item map[string]any, q ListQuery, spec collectionSpec) bool {
	if len(q.Statuses) > 0 && !q.Statuses[str(item, spec.statusField)] {
		return false
	}
	for field, want := range q.Exact {
		if str(item, field) != want {
			return false
		}
	}
	if q.Q != "" {
		hit := false
		for _, f := range spec.searchFields {
			if strings.Contains(strings.ToLower(str(item, f)), q.Q) {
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

// List serves one collection ("hypotheses", "experiments", "findings",
// "model_evaluations"). The returned error is a *BadQueryError for client
// mistakes only; unavailable data is reported through State.
func (s *Service) List(name string, params url.Values) (ListResponse, error) {
	spec, ok := specs[name]
	if !ok {
		return ListResponse{}, badQuery("unknown collection")
	}
	q, err := parseListQuery(params, spec)
	if err != nil {
		return ListResponse{}, err
	}
	res := s.load(spec.file, true, spec.norm)
	out := ListResponse{
		APIVersion: APIVersion, State: res.state, Message: res.message,
		Freshness: s.freshnessOf(res), Items: []map[string]any{},
		Page:    Page{Limit: q.Limit, Offset: q.Offset},
		Caveats: spec.caveats,
	}
	if res.snap == nil {
		return out, nil
	}
	out.Skipped = res.snap.Skipped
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
		out.Message = "The research service has published this registry, and it contains no records."
	}
	return out, nil
}

// objectView serves a published object file with optional normalization of its
// data. Keys in forced always override published values (used to pin safety
// facts that the publisher must not be able to assert).
func (s *Service) objectView(file string, forced map[string]any) ObjectResponse {
	res := s.load(file, false, nil)
	out := ObjectResponse{
		APIVersion: APIVersion, State: res.state, Message: res.message,
		Freshness: s.freshnessOf(res), Data: map[string]any{},
	}
	if res.snap != nil {
		for k, v := range res.snap.Data {
			out.Data[k] = v
		}
	}
	for k, v := range forced {
		out.Data[k] = v
	}
	return out
}

// Performance returns published quantitative metrics. Nothing is computed or
// defaulted here: absent metrics stay absent.
func (s *Service) Performance() ObjectResponse { return s.objectView(filePerf, nil) }

// DataSources returns published data collector and exchange connectivity state.
func (s *Service) DataSources() ObjectResponse { return s.objectView(fileSources, nil) }

// PaperTrading returns published hypothetical-trading results. The execution
// facts are pinned by this server and cannot be overridden by published data.
func (s *Service) PaperTrading() ObjectResponse {
	return s.objectView(filePaper, map[string]any{
		"real_execution_enabled": false,
		"mode":                   "research_only",
	})
}
