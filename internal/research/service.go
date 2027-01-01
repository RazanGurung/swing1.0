// Package research is the read-only bridge between the JEV web application and
// the independently managed Python research workspace.
//
// The Python side publishes versioned JSON snapshots and an append-only JSONL
// event log into a directory (see docs/RESEARCH_LAB.md). This package reads
// those files with strict size bounds and serves normalized views. It never
// writes, never executes anything it reads, never touches the SQLite research
// database, and deliberately imports nothing from the trading, exchange or
// signing packages (enforced by TestPackageHasNoTradingImports).
package research

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// APIVersion is the version of the HTTP response contract.
const APIVersion = 1

// SchemaVersion is the highest published file schema this build understands.
const SchemaVersion = 1

// File names are fixed; request parameters never influence which file is read.
const (
	fileStatus     = "status.json"
	fileHypotheses = "hypotheses.json"
	fileExperiment = "experiments.json"
	fileFindings   = "findings.json"
	fileModelEvals = "model_evaluations.json"
	filePerf       = "performance.json"
	filePaper      = "paper_trading.json"
	fileSources    = "data_sources.json"
	fileResources  = "resources.json"
	fileEvents     = "events.jsonl"
)

const (
	maxSnapshotBytes = 8 << 20 // hard cap for any snapshot file
	maxEventWindow   = 2 << 20 // bytes read from the tail of events.jsonl
	defaultStaleSecs = 300

	maxCachedSnapshots = 96
)

// State describes whether a view could be produced from published data.
type State string

const (
	StateOK          State = "ok"
	StateEmpty       State = "empty"       // valid data, zero records
	StateDisabled    State = "disabled"    // feature not enabled
	StateUnavailable State = "unavailable" // nothing published (yet)
	StateInvalid     State = "invalid"     // malformed, oversized or unsupported schema
)

// Config configures a Service.
type Config struct {
	Enabled    bool
	Dir        string
	StaleAfter time.Duration
	OllamaURL  string
	// RegistryDir holds the analytical model registry snapshots (see docs/ANALYTICAL_MODELS.md).
	// Empty means "<parent of Dir>/registry".
	RegistryDir string
	// RegistryStaleAfter is how old the registry manifest may be before it is reported stale.
	RegistryStaleAfter time.Duration
	// RehabilitationDir holds the model rehabilitation engine snapshots. Empty means "<parent of Dir>/rehabilitation".
	RehabilitationDir        string
	RehabilitationStaleAfter time.Duration
	// WeightingDir holds the dynamic model weighting engine snapshots. Empty means "<parent of Dir>/weighting".
	WeightingDir        string
	WeightingStaleAfter time.Duration
	// RiskDir holds the risk, leverage and capital allocation engine snapshots. Empty means "<parent of Dir>/risk-intelligence".
	RiskDir        string
	RiskStaleAfter time.Duration
	// ExecutionDir holds the entry and exit intelligence engine snapshots. Empty means "<parent of Dir>/execution-intelligence".
	ExecutionDir        string
	ExecutionStaleAfter time.Duration
	// RegimeDir holds the Market Regime Intelligence snapshots. Empty means "<parent of Dir>/regime". Labels change once per 4h candle, so the default staleness limit is 5h30m.
	RegimeDir        string
	RegimeStaleAfter time.Duration
	// FusionDir holds the Central Decision Fusion snapshots. Empty means "<parent of Dir>/fusion". Positions are refreshed every ten minutes.
	FusionDir        string
	FusionStaleAfter time.Duration
	// LeverageDir holds the Autonomous Leverage Exploration snapshots. Empty means "<parent of Dir>/leverage-intelligence". The settlement task refreshes them every ten minutes.
	LeverageDir        string
	LeverageStaleAfter time.Duration
	// DecisionEvaluationDir holds the Decision Evaluation snapshots. Empty means "<parent of Dir>/decision-evaluation". The evaluate task refreshes them every thirty minutes.
	DecisionEvaluationDir        string
	DecisionEvaluationStaleAfter time.Duration
	// ReplayDir holds the Historical Replay snapshots. Empty means "<parent of Dir>/replay". The replay engine publishes after each bounded run, so staleness is measured in days, not minutes.
	ReplayDir        string
	ReplayStaleAfter time.Duration
	// PromotionDir holds the promotion-controller snapshots. Empty means "<parent of Dir>/promotion". The controller ticks hourly, so it is stale after 12 hours.
	PromotionDir        string
	PromotionStaleAfter time.Duration
	// EconomicsDir holds the Trade Economics snapshots. Empty means "<parent of Dir>/economics". Stale after 12 hours.
	EconomicsDir        string
	EconomicsStaleAfter time.Duration
	// CampaignDir holds the historical-campaign snapshots written by a read-only exporter. Empty means "<parent of Dir>/campaign". Stale after 12 hours.
	CampaignDir        string
	CampaignStaleAfter time.Duration
	// ReleaseDir holds the installed-release receipt written by the deployment tooling. Empty means "<parent of Dir>/release". Stale after 30 days (a receipt changes only at a deployment).
	ReleaseDir        string
	ReleaseStaleAfter time.Duration
}

// Freshness tells the client how old published data is.
type Freshness struct {
	GeneratedAt       *time.Time `json:"generated_at"`
	AgeSeconds        *float64   `json:"age_seconds"`
	Stale             bool       `json:"stale"`
	StaleAfterSeconds int        `json:"stale_after_seconds"`
	// Optional publication metadata. Absent when the engine publishes no manifest.
	Expired   bool   `json:"expired,omitempty"`
	Integrity string `json:"integrity,omitempty"`
}

// Service reads published research data. It is safe for concurrent use.
type Service struct {
	cfg Config
	now func() time.Time

	mu     sync.Mutex
	cache  map[string]*cachedSnapshot
	events *cachedEvents
	ollama *ollamaProbe
}

// NewService returns a Service. A disabled or unconfigured service is valid and
// answers every request with StateDisabled.
func NewService(cfg Config) *Service {
	if cfg.StaleAfter <= 0 {
		cfg.StaleAfter = defaultStaleSecs * time.Second
	}
	if cfg.RegistryDir == "" && cfg.Dir != "" {
		cfg.RegistryDir = filepath.Join(filepath.Dir(cfg.Dir), "registry")
	}
	if cfg.RegistryStaleAfter <= 0 {
		cfg.RegistryStaleAfter = 20 * time.Minute
	}
	if cfg.RiskStaleAfter <= 0 {
		cfg.RiskStaleAfter = 20 * time.Minute
	}
	if cfg.RegimeStaleAfter <= 0 {
		cfg.RegimeStaleAfter = 5*time.Hour + 30*time.Minute
	}
	if cfg.FusionStaleAfter <= 0 {
		cfg.FusionStaleAfter = 45 * time.Minute
	}
	if cfg.LeverageStaleAfter <= 0 {
		cfg.LeverageStaleAfter = 90 * time.Minute
	}
	if cfg.ReplayStaleAfter <= 0 {
		cfg.ReplayStaleAfter = 48 * time.Hour
	}
	if cfg.CampaignStaleAfter <= 0 {
		cfg.CampaignStaleAfter = 12 * time.Hour
	}
	if cfg.ReleaseStaleAfter <= 0 {
		cfg.ReleaseStaleAfter = 30 * 24 * time.Hour
	}
	if cfg.EconomicsStaleAfter <= 0 {
		cfg.EconomicsStaleAfter = 12 * time.Hour
	}
	if cfg.PromotionStaleAfter <= 0 {
		cfg.PromotionStaleAfter = 12 * time.Hour
	}
	if cfg.DecisionEvaluationStaleAfter <= 0 {
		cfg.DecisionEvaluationStaleAfter = 3 * time.Hour
	}
	if cfg.ExecutionStaleAfter <= 0 {
		cfg.ExecutionStaleAfter = 20 * time.Minute
	}
	if cfg.WeightingStaleAfter <= 0 {
		cfg.WeightingStaleAfter = 20 * time.Minute
	}
	if cfg.RehabilitationStaleAfter <= 0 {
		cfg.RehabilitationStaleAfter = 20 * time.Minute
	}
	return &Service{
		cfg:    cfg,
		now:    time.Now,
		cache:  make(map[string]*cachedSnapshot),
		ollama: newOllamaProbe(cfg.OllamaURL),
	}
}

// Enabled reports whether the Research Lab is switched on.
func (s *Service) Enabled() bool { return s != nil && s.cfg.Enabled }

// snapshot is the parsed form of one published snapshot file.
type snapshot struct {
	SchemaVersion int
	GeneratedAt   time.Time
	Items         []map[string]any // collection files
	Data          map[string]any   // object files
	Skipped       int              // items dropped for failing validation
	SnapshotID    string           // optional snapshot_id carried by the file
	Digest        string           // SHA-256 (hex) of the raw file bytes
	Manifest      *manifestInfo    // set only on a parsed manifest.json
}

type cachedSnapshot struct {
	modTime time.Time
	size    int64
	snap    *snapshot
}

type snapshotFile struct {
	SchemaVersion int             `json:"schema_version"`
	GeneratedAt   string          `json:"generated_at"`
	Items         json.RawMessage `json:"items"`
	Data          json.RawMessage `json:"data"`
	SnapshotID    string          `json:"snapshot_id"`
}

// loadResult is the outcome of trying to read one published file.
type loadResult struct {
	state   State
	message string
	snap    *snapshot
	// integrity says how the section was tied to its manifest (Integrity* constants); expired is set when the manifest's expires_at has passed.
	integrity string
	expired   bool
}

func (s *Service) disabledResult() loadResult {
	return loadResult{state: StateDisabled, message: "Research Lab is not enabled on this server (PEZ_RESEARCH_ENABLED)."}
}

// openRegular opens name inside the published directory, refusing symlinks and
// anything that is not a regular file.
func (s *Service) openRegular(name string) (*os.File, os.FileInfo, error) {
	return s.openRegularIn(s.cfg.Dir, name)
}

func (s *Service) openRegularIn(dir, name string) (*os.File, os.FileInfo, error) {
	path := filepath.Join(dir, name)
	li, err := os.Lstat(path)
	if err != nil {
		return nil, nil, err
	}
	if !li.Mode().IsRegular() {
		return nil, nil, fmt.Errorf("%s is not a regular file", name)
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, nil, err
	}
	fi, err := f.Stat()
	if err != nil {
		f.Close()
		return nil, nil, err
	}
	return f, fi, nil
}

// load reads, validates, normalizes and caches a snapshot file. Parsing is skipped when the
// file's size and modification time are unchanged, so frequent dashboard
// polling costs one stat call.
func (s *Service) load(name string, collection bool, norm func(*snapshot)) loadResult {
	return s.loadIn(s.cfg.Dir, name, collection, norm)
}

func (s *Service) loadIn(dir, name string, collection bool, norm func(*snapshot)) loadResult {
	if !s.Enabled() {
		return s.disabledResult()
	}
	if dir == "" {
		return loadResult{state: StateUnavailable, message: "The research directory is not configured."}
	}
	if name == manifestFile && !collection {
		return s.loadManifest(dir)
	}
	cacheKey := dir + "|" + name
	li, err := os.Lstat(filepath.Join(dir, name))
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return loadResult{state: StateUnavailable, message: "The research service has not published this data yet."}
		}
		slog.Warn("research: stat failed", "file", name, "err", err.Error())
		return loadResult{state: StateUnavailable, message: "Published research data cannot be read."}
	}

	s.mu.Lock()
	if c, ok := s.cache[cacheKey]; ok && c.size == li.Size() && c.modTime.Equal(li.ModTime()) {
		snap := c.snap
		s.mu.Unlock()
		return loadResult{state: StateOK, snap: snap}
	}
	s.mu.Unlock()

	f, fi, err := s.openRegularIn(dir, name)
	if err != nil {
		slog.Warn("research: open failed", "file", name, "err", err.Error())
		return loadResult{state: StateUnavailable, message: "Published research data cannot be read."}
	}
	defer f.Close()
	if fi.Size() > maxSnapshotBytes {
		return loadResult{state: StateInvalid, message: "Published data exceeds the size limit and was ignored."}
	}
	raw, err := io.ReadAll(io.LimitReader(f, maxSnapshotBytes+1))
	if err != nil || int64(len(raw)) > maxSnapshotBytes {
		return loadResult{state: StateInvalid, message: "Published data could not be read within limits."}
	}
	snap, perr := parseSnapshot(raw, collection)
	if perr == nil {
		sum := sha256.Sum256(raw)
		snap.Digest = hex.EncodeToString(sum[:])
	}
	if perr != nil {
		slog.Warn("research: invalid snapshot", "file", name, "err", perr.Error())
		return loadResult{state: StateInvalid, message: perr.Error()}
	}
	// Normalization runs once, before the snapshot is shared through the cache.
	// Cached snapshots are immutable afterwards.
	if norm != nil {
		norm(snap)
	}

	s.mu.Lock()
	if len(s.cache) >= maxCachedSnapshots {
		s.cache = make(map[string]*cachedSnapshot) // bounded: entries are cheap to rebuild
	}
	s.cache[cacheKey] = &cachedSnapshot{modTime: fi.ModTime(), size: fi.Size(), snap: snap}
	s.mu.Unlock()
	return loadResult{state: StateOK, snap: snap}
}

func parseSnapshot(raw []byte, collection bool) (*snapshot, error) {
	var f snapshotFile
	if err := json.Unmarshal(raw, &f); err != nil {
		return nil, errors.New("Published data is not valid JSON.")
	}
	if f.SchemaVersion < 1 || f.SchemaVersion > SchemaVersion {
		return nil, fmt.Errorf("Unsupported schema_version %d (this server understands up to %d).", f.SchemaVersion, SchemaVersion)
	}
	ts, err := time.Parse(time.RFC3339, f.GeneratedAt)
	if err != nil {
		return nil, errors.New("Published data has a missing or invalid generated_at timestamp (RFC 3339 UTC required).")
	}
	snap := &snapshot{SchemaVersion: f.SchemaVersion, GeneratedAt: ts.UTC(), SnapshotID: f.SnapshotID}
	if collection {
		if len(f.Items) == 0 || string(f.Items) == "null" {
			return nil, errors.New("Published collection is missing its items array.")
		}
		var items []json.RawMessage
		if err := json.Unmarshal(f.Items, &items); err != nil {
			return nil, errors.New("Published items is not an array.")
		}
		for _, it := range items {
			var obj map[string]any
			if json.Unmarshal(it, &obj) != nil || obj == nil {
				snap.Skipped++
				continue
			}
			if id, _ := obj["id"].(string); id == "" {
				snap.Skipped++
				continue
			}
			snap.Items = append(snap.Items, obj)
		}
		return snap, nil
	}
	if len(f.Data) == 0 || string(f.Data) == "null" {
		return nil, errors.New("Published snapshot is missing its data object.")
	}
	var data map[string]any
	if err := json.Unmarshal(f.Data, &data); err != nil || data == nil {
		return nil, errors.New("Published data is not an object.")
	}
	snap.Data = data
	return snap, nil
}

// freshness computes staleness relative to the service clock. Timestamps in the
// future (clock skew) are treated as age zero rather than hiding staleness.
func (s *Service) freshness(t *time.Time) Freshness {
	fr := Freshness{StaleAfterSeconds: int(s.cfg.StaleAfter / time.Second)}
	if t == nil {
		fr.Stale = true
		return fr
	}
	age := s.now().Sub(*t).Seconds()
	if age < 0 {
		age = 0
	}
	g := t.UTC()
	fr.GeneratedAt = &g
	fr.AgeSeconds = &age
	fr.Stale = time.Duration(age*float64(time.Second)) > s.cfg.StaleAfter
	return fr
}

func (s *Service) freshnessOf(r loadResult) Freshness {
	if r.snap == nil {
		return s.freshness(nil)
	}
	t := r.snap.GeneratedAt
	return s.freshness(&t)
}
