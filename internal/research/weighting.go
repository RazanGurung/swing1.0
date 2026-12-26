package research

import (
	"encoding/json"
	"net/url"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Dynamic Model Weighting (DMWE) snapshots are published by the isolated weighting engine under
// <parent of Dir>/weighting. This service only reads them; it never starts, triggers or alters the engine, and
// nothing it serves can reach Central Intelligence's active weighting.

var weightingSections = map[string]string{
	"status": "status.json", "summary": "summary.json", "current": "current.json", "reliability": "reliability.json",
	"correlations": "correlations.json", "regimes": "regimes.json", "comparisons": "comparisons.json", "learning": "learning.json",
	"incidents": "incidents.json", "performance": "performance.json", "integration": "integration/central-weighting-shadow.json",
	"diagnostics": "diagnostics.json", "netpaper": "netpaper.json", "integrations": "integrations.json",
}

var weightingAssets = map[string]bool{"BTC": true, "ETH": true}

func (s *Service) weightingDir() string {
	if s.cfg.WeightingDir != "" {
		return s.cfg.WeightingDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "weighting")
	}
	return ""
}

func (s *Service) weightingFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.weightingDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.WeightingStaleAfter
	if t == nil {
		return Freshness{StaleAfterSeconds: int(stale / time.Second), Stale: true}
	}
	g := t.GeneratedAt
	age := s.now().Sub(g).Seconds()
	if age < 0 {
		age = 0
	}
	return Freshness{GeneratedAt: &g, AgeSeconds: &age, Stale: time.Duration(age*float64(time.Second)) > stale, StaleAfterSeconds: int(stale / time.Second)}
}

func (s *Service) weightingObject(file string) ObjectResponse {
	res := s.loadConsistent(s.weightingDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.weightingFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The dynamic model weighting engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out
}

// WeightingSection serves the single-document endpoints through a fixed allowlist of snapshot files.
func (s *Service) WeightingSection(name string) (ObjectResponse, error) {
	file, ok := weightingSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown weighting section")
	}
	return s.weightingObject(file), nil
}

// WeightingHistory serves the per-asset prospective weight history (BTC or ETH only).
func (s *Service) WeightingHistory(asset string) (ObjectResponse, error) {
	asset = strings.ToUpper(strings.TrimSpace(asset))
	if !weightingAssets[asset] {
		return ObjectResponse{}, badQuery("asset must be BTC or ETH")
	}
	return s.weightingObject("history/" + asset + ".json"), nil
}

// WeightingList serves the paged collections (models, policies).
func (s *Service) WeightingList(name string, params url.Values) (ListResponse, error) {
	if name != "models" && name != "policies" {
		return ListResponse{}, badQuery("unknown weighting collection")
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
	filters := map[string]string{}
	for _, k := range []string{"role", "kind", "verdict", "family", "category"} {
		if v := strings.TrimSpace(params.Get(k)); v != "" {
			if len(v) > 80 {
				return ListResponse{}, badQuery(k + " is too long")
			}
			filters[k] = v
		}
	}
	res := s.loadConsistent(s.weightingDir(), name+".json", true)
	out := ListResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.weightingFreshness(res), Items: []map[string]any{},
		Page: Page{Limit: limit, Offset: offset}, Caveats: []string{
			"Shadow weighting is experimental; Central Intelligence's own recorded weights remain the only active ones.",
			"Interim figures are descriptive. Only a completed fixed-window review is a verdict."}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The dynamic model weighting engine has not published any data yet."
	}
	if res.snap == nil {
		return out, nil
	}
	out.Skipped = res.snap.Skipped
	matched := make([]map[string]any, 0, len(res.snap.Items))
	for _, it := range res.snap.Items {
		ok := true
		for k, v := range filters {
			if fieldString(it, k) != v {
				ok = false
				break
			}
		}
		if ok {
			matched = append(matched, it)
		}
	}
	out.Page.Total = len(matched)
	if offset < len(matched) {
		end := offset + limit
		if end >= len(matched) {
			end = len(matched)
		} else {
			next := end
			out.Page.NextOffset = &next
		}
		out.Items = matched[offset:end]
	}
	if len(res.snap.Items) == 0 {
		out.State = StateEmpty
		out.Message = "No weighting policies are registered yet."
	}
	return out, nil
}
