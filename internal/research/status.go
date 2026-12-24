package research

// Counts are derived from the published registries, never taken on trust from
// a separate counter. A nil value means "unavailable" and is deliberately
// distinct from a genuine zero.
type Counts struct {
	HypothesesRegistered *int `json:"hypotheses_registered"`
	HypothesesSupported  *int `json:"hypotheses_supported"`
	HypothesesRejected   *int `json:"hypotheses_rejected"`
	ExperimentsRunning   *int `json:"experiments_running"`
	ExperimentsPending   *int `json:"experiments_pending"`
	ExperimentsCompleted *int `json:"experiments_completed"`
	// ResearchFailures is the number of experiments whose status is failed.
	ResearchFailures *int `json:"research_failures"`
	// FindingsValidated counts findings with validation=validated that carry a
	// complete experiment/hypothesis trace (see normalizeFindings).
	FindingsValidated *int `json:"findings_validated"`
}

// ServiceState summarizes whether the Python research component is publishing.
type ServiceState string

const (
	ServiceOnline      ServiceState = "online"
	ServiceStale       ServiceState = "stale"
	ServiceUnavailable ServiceState = "unavailable"
	ServiceInvalid     ServiceState = "invalid"
	ServiceDisabled    ServiceState = "disabled"
)

// StatusResponse is the envelope for GET /api/research/status.
type StatusResponse struct {
	APIVersion int            `json:"api_version"`
	State      State          `json:"state"`
	Message    string         `json:"message,omitempty"`
	Freshness  Freshness      `json:"freshness"`
	Service    ServiceState   `json:"service"`
	Published  map[string]any `json:"published"`
	Counts     Counts         `json:"counts"`
	Latest     *Event         `json:"latest_activity"`
	Ollama     OllamaStatus   `json:"ollama"`
	// Execution is pinned by the server: the Research Lab can never place
	// orders.
	Execution map[string]any `json:"execution"`
}

// statusFields is the allowlist of status.json data keys passed to the client.
var statusFields = []string{
	"active_model", "stage", "stage_detail", "stage_started_at", "run_id",
	"last_data_collection_at", "last_inference_at", "queue", "research_version", "producer",
}

func countStatus(items []map[string]any, field string, values ...string) *int {
	n := 0
	for _, it := range items {
		v := str(it, field)
		for _, want := range values {
			if v == want {
				n++
				break
			}
		}
	}
	return &n
}

// Status builds the research overview.
func (s *Service) Status() StatusResponse {
	exec := map[string]any{"real_execution_enabled": false, "mode": "research_only"}
	if !s.Enabled() {
		d := s.disabledResult()
		return StatusResponse{
			APIVersion: APIVersion, State: StateDisabled, Message: d.message,
			Freshness: s.freshness(nil), Service: ServiceDisabled,
			Published: map[string]any{}, Ollama: OllamaStatus{LoadedModels: []OllamaModel{}}, Execution: exec,
		}
	}

	res := s.load(fileStatus, false, nil)
	out := StatusResponse{
		APIVersion: APIVersion, State: res.state, Message: res.message,
		Freshness: s.freshnessOf(res), Published: map[string]any{}, Execution: exec,
	}
	switch {
	case res.snap == nil && res.state == StateInvalid:
		out.Service = ServiceInvalid
	case res.snap == nil:
		out.Service = ServiceUnavailable
	case out.Freshness.Stale:
		out.Service = ServiceStale
	default:
		out.Service = ServiceOnline
	}
	if res.snap != nil {
		for _, k := range statusFields {
			if v, ok := res.snap.Data[k]; ok {
				out.Published[k] = v
			}
		}
	}

	if h := s.load(fileHypotheses, true, normalizeHypotheses); h.snap != nil {
		out.Counts.HypothesesRegistered = countStatus(h.snap.Items, "record_type", "hypothesis")
		out.Counts.HypothesesSupported = countStatus(h.snap.Items, "status", "supported")
		out.Counts.HypothesesRejected = countStatus(h.snap.Items, "status", "rejected")
	}
	if e := s.load(fileExperiment, true, normalizeExperiments); e.snap != nil {
		out.Counts.ExperimentsRunning = countStatus(e.snap.Items, "status", "running")
		out.Counts.ExperimentsPending = countStatus(e.snap.Items, "status", "pending")
		out.Counts.ExperimentsCompleted = countStatus(e.snap.Items, "status", "completed")
		out.Counts.ResearchFailures = countStatus(e.snap.Items, "status", "failed")
	}
	if f := s.load(fileFindings, true, normalizeFindings); f.snap != nil {
		out.Counts.FindingsValidated = countStatus(f.snap.Items, "validation", "validated")
	}
	out.Latest = s.latestEvent()
	out.Ollama = s.OllamaStatus()
	return out
}

// ResourcesResponse is the envelope for GET /api/research/resources.
type ResourcesResponse struct {
	APIVersion int            `json:"api_version"`
	State      State          `json:"state"`
	Message    string         `json:"message,omitempty"`
	Freshness  Freshness      `json:"freshness"`
	Backend    map[string]any `json:"backend"`
	Ollama     OllamaStatus   `json:"ollama"`
	Published  map[string]any `json:"published"`
}

// Resources reports host metrics published by the research component together
// with a live-probed Ollama state. Host metrics are not sampled by the Go
// server, which keeps this endpoint free of per-request system calls.
func (s *Service) Resources() ResourcesResponse {
	obj := s.objectView(fileResources, nil)
	out := ResourcesResponse{
		APIVersion: APIVersion, State: obj.State, Message: obj.Message, Freshness: obj.Freshness,
		Backend:   map[string]any{"status": "ok"},
		Published: obj.Data,
		Ollama:    OllamaStatus{LoadedModels: []OllamaModel{}},
	}
	if s.Enabled() {
		out.Ollama = s.OllamaStatus()
	}
	return out
}
