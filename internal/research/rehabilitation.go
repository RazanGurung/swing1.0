package research

import (
	"encoding/json"
	"net/url"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// Model Rehabilitation (AMRE) snapshots are published by the isolated rehabilitation engine under
// <parent of Dir>/rehabilitation. This service only reads them; it never starts, triggers or alters the engine.

var rehabSafe = regexp.MustCompile(`[^a-zA-Z0-9_.-]`)
var rehabIDPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`)

func (s *Service) rehabDir() string {
	if s.cfg.RehabilitationDir != "" {
		return s.cfg.RehabilitationDir
	}
	if s.cfg.Dir != "" {
		return filepath.Join(filepath.Dir(s.cfg.Dir), "rehabilitation")
	}
	return ""
}

func (s *Service) rehabFreshness(fallback loadResult) Freshness {
	m := s.loadIn(s.rehabDir(), "manifest.json", false, nil)
	t := fallback.snap
	if m.snap != nil {
		t = m.snap
	}
	stale := s.cfg.RehabilitationStaleAfter
	if t == nil {
		return Freshness{StaleAfterSeconds: int(stale / time.Second), Stale: true}
	}
	g := t.GeneratedAt
	age := s.now().Sub(g).Seconds()
	if age < 0 {
		age = 0
	}
	return Freshness{GeneratedAt: &g, AgeSeconds: &age, Stale: time.Duration(age*float64(time.Second)) > stale,
		StaleAfterSeconds: int(stale / time.Second)}
}

func (s *Service) rehabObject(file string) ObjectResponse {
	res := s.loadConsistent(s.rehabDir(), file, false)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.rehabFreshness(res), Data: map[string]any{}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The model rehabilitation engine has not published any data yet."
	}
	if res.snap != nil {
		b, _ := json.Marshal(res.snap.Data) // copy: cached snapshots are shared
		_ = json.Unmarshal(b, &out.Data)
		redactSealed(out.Data)
	}
	return out
}

// RehabilitationSection serves the single-document endpoints (status, summary, learning, incidents, performance).
func (s *Service) RehabilitationSection(name string) (ObjectResponse, error) {
	switch name {
	case "status", "summary", "learning", "incidents", "performance":
		return s.rehabObject(name + ".json"), nil
	}
	return ObjectResponse{}, badQuery("unknown rehabilitation section")
}

// RehabilitationList serves the paged collections (models, candidates) with exact-match filters.
func (s *Service) RehabilitationList(name string, params url.Values) (ListResponse, error) {
	if name != "models" && name != "candidates" {
		return ListResponse{}, badQuery("unknown rehabilitation collection")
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
	for _, k := range []string{"asset", "family", "classification", "stage", "verdict", "parent", "status"} {
		if v := strings.TrimSpace(params.Get(k)); v != "" {
			if len(v) > 80 {
				return ListResponse{}, badQuery(k + " is too long")
			}
			filters[k] = v
		}
	}
	search := strings.ToLower(strings.TrimSpace(params.Get("q")))
	if len(search) > 80 {
		return ListResponse{}, badQuery("q is too long")
	}
	res := s.loadConsistent(s.rehabDir(), name+".json", true)
	out := ListResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.rehabFreshness(res),
		Items: []map[string]any{}, Page: Page{Limit: limit, Offset: offset}, Caveats: []string{
			"Rehabilitation results are research evidence only; nothing is activated in production.",
			"Historical and walk-forward results are not prospective performance."}}
	if res.state == StateUnavailable && s.Enabled() {
		out.Message = "The model rehabilitation engine has not published any data yet."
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
		if ok && search != "" {
			hay := strings.ToLower(fieldString(it, "id") + " " + fieldString(it, "name") + " " + fieldString(it, "parent"))
			ok = strings.Contains(hay, search)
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
		out.Message = "No models are registered with the rehabilitation engine yet."
	}
	return out, nil
}

func fieldString(m map[string]any, k string) string {
	switch v := m[k].(type) {
	case string:
		return v
	case float64:
		return strconv.FormatFloat(v, 'f', -1, 64)
	case bool:
		return strconv.FormatBool(v)
	}
	return ""
}

// RehabilitationModel serves one model's detail. The id must exist in the published index, so only
// registered models can ever cause a file to be opened.
func (s *Service) RehabilitationModel(id string) (ObjectResponse, error) {
	if !rehabIDPattern.MatchString(id) {
		return ObjectResponse{}, badQuery("invalid model id")
	}
	idx := s.loadConsistent(s.rehabDir(), "models.json", true)
	if idx.snap != nil {
		found := false
		for _, it := range idx.snap.Items {
			if it["id"] == id {
				found = true
				break
			}
		}
		if !found {
			return ObjectResponse{}, &NotFoundError{Msg: "model not found"}
		}
	}
	return s.rehabObject("models/" + rehabSafe.ReplaceAllString(id, "_") + ".json"), nil
}
