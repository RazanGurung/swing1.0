package research

import (
	"bytes"
	"encoding/json"
	"io"
	"log/slog"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

// Event is one append-only record from events.jsonl. Unknown event types are
// passed through as-is: the type vocabulary belongs to the publisher.
type Event struct {
	Seq          int64          `json:"seq"`
	Timestamp    time.Time      `json:"ts"`
	Type         string         `json:"type"`
	Component    string         `json:"component"`
	RunID        string         `json:"run_id,omitempty"`
	Status       string         `json:"status,omitempty"`
	Message      string         `json:"message,omitempty"`
	HypothesisID string         `json:"hypothesis_id,omitempty"`
	ExperimentID string         `json:"experiment_id,omitempty"`
	Detail       map[string]any `json:"detail,omitempty"`
}

type cachedEvents struct {
	modTime   time.Time
	size      int64
	events    []Event // ascending by file order
	truncated bool    // file is larger than the window that was read
	skipped   int
}

// ActivityResponse is the envelope for GET /api/research/activity.
type ActivityResponse struct {
	APIVersion      int       `json:"api_version"`
	State           State     `json:"state"`
	Message         string    `json:"message,omitempty"`
	Freshness       Freshness `json:"freshness"`
	Items           []Event   `json:"items"`
	LatestSeq       int64     `json:"latest_seq"`
	NextBeforeSeq   *int64    `json:"next_before_seq"`
	WindowTruncated bool      `json:"window_truncated"`
	Skipped         int       `json:"skipped_invalid"`
}

// loadEvents reads the tail of events.jsonl (bounded by maxEventWindow) and
// caches the parsed window by size and modification time.
func (s *Service) loadEvents() (*cachedEvents, State, string) {
	if !s.Enabled() {
		return nil, StateDisabled, s.disabledResult().message
	}
	if s.cfg.Dir == "" {
		return nil, StateUnavailable, "PEZ_RESEARCH_DIR is not configured."
	}
	f, fi, err := s.openRegular(fileEvents)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, StateUnavailable, "The research service has not published any activity yet."
		}
		slog.Warn("research: events open failed", "err", err.Error())
		return nil, StateUnavailable, "Published research activity cannot be read."
	}
	defer f.Close()

	s.mu.Lock()
	if c := s.events; c != nil && c.size == fi.Size() && c.modTime.Equal(fi.ModTime()) {
		s.mu.Unlock()
		return c, StateOK, ""
	}
	s.mu.Unlock()

	size := fi.Size()
	start := int64(0)
	truncated := false
	if size > maxEventWindow {
		start = size - maxEventWindow
		truncated = true
	}
	if _, err := f.Seek(start, io.SeekStart); err != nil {
		return nil, StateUnavailable, "Published research activity cannot be read."
	}
	raw, err := io.ReadAll(io.LimitReader(f, maxEventWindow+1))
	if err != nil {
		return nil, StateUnavailable, "Published research activity cannot be read."
	}
	// A reader can observe a half-written final line; only complete lines count.
	if i := bytes.LastIndexByte(raw, '\n'); i >= 0 {
		raw = raw[:i+1]
	} else {
		raw = nil
	}
	if truncated {
		// The window starts mid-line; discard the partial first line.
		if i := bytes.IndexByte(raw, '\n'); i >= 0 {
			raw = raw[i+1:]
		} else {
			raw = nil
		}
	}

	c := &cachedEvents{modTime: fi.ModTime(), size: fi.Size(), truncated: truncated}
	for _, line := range bytes.Split(raw, []byte{'\n'}) {
		line = bytes.TrimSpace(line)
		if len(line) == 0 {
			continue
		}
		var ev Event
		if json.Unmarshal(line, &ev) != nil || ev.Seq < 1 || ev.Type == "" || ev.Component == "" || ev.Timestamp.IsZero() {
			c.skipped++
			continue
		}
		ev.Timestamp = ev.Timestamp.UTC()
		c.events = append(c.events, ev)
	}
	s.mu.Lock()
	s.events = c
	s.mu.Unlock()
	return c, StateOK, ""
}

// latestEvent returns the newest event in the window, if any.
func (s *Service) latestEvent() *Event {
	c, st, _ := s.loadEvents()
	if st != StateOK || c == nil || len(c.events) == 0 {
		return nil
	}
	ev := c.events[len(c.events)-1]
	return &ev
}

// Activity serves the activity feed, newest first.
//
// Query: limit (1-200, default 50), before_seq (older page), after_seq (only
// events newer than a sequence number, used by incremental polling), and exact
// filters type, component, run_id, status.
func (s *Service) Activity(params url.Values) (ActivityResponse, error) {
	limit := DefaultLimit
	if raw := params.Get("limit"); raw != "" {
		n, err := strconv.Atoi(raw)
		if err != nil || n < 1 || n > MaxLimit {
			return ActivityResponse{}, badQuery("limit must be an integer between 1 and " + strconv.Itoa(MaxLimit))
		}
		limit = n
	}
	parseSeq := func(name string) (int64, bool, error) {
		raw := params.Get(name)
		if raw == "" {
			return 0, false, nil
		}
		n, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || n < 0 {
			return 0, false, badQuery(name + " must be a non-negative integer")
		}
		return n, true, nil
	}
	beforeSeq, hasBefore, err := parseSeq("before_seq")
	if err != nil {
		return ActivityResponse{}, err
	}
	afterSeq, hasAfter, err := parseSeq("after_seq")
	if err != nil {
		return ActivityResponse{}, err
	}
	filters := map[string]string{}
	for _, k := range []string{"type", "component", "run_id", "status"} {
		if v := strings.TrimSpace(params.Get(k)); v != "" {
			if len(v) > maxQueryLen {
				return ActivityResponse{}, badQuery(k + " is too long")
			}
			filters[k] = v
		}
	}

	c, state, msg := s.loadEvents()
	out := ActivityResponse{APIVersion: APIVersion, State: state, Message: msg, Items: []Event{}}
	if c == nil {
		out.Freshness = s.freshness(nil)
		return out, nil
	}
	out.WindowTruncated = c.truncated
	out.Skipped = c.skipped
	if n := len(c.events); n > 0 {
		out.LatestSeq = c.events[n-1].Seq
		t := c.events[n-1].Timestamp
		out.Freshness = s.freshness(&t)
	} else {
		out.Freshness = s.freshness(nil)
		out.State = StateEmpty
		out.Message = "The research service has not recorded any activity."
		return out, nil
	}

	// Walk newest to oldest.
	for i := len(c.events) - 1; i >= 0; i-- {
		ev := c.events[i]
		if hasAfter && ev.Seq <= afterSeq {
			break
		}
		if hasBefore && ev.Seq >= beforeSeq {
			continue
		}
		if v, ok := filters["type"]; ok && ev.Type != v {
			continue
		}
		if v, ok := filters["component"]; ok && ev.Component != v {
			continue
		}
		if v, ok := filters["run_id"]; ok && ev.RunID != v {
			continue
		}
		if v, ok := filters["status"]; ok && ev.Status != v {
			continue
		}
		if len(out.Items) == limit {
			next := out.Items[len(out.Items)-1].Seq
			out.NextBeforeSeq = &next
			break
		}
		out.Items = append(out.Items, ev)
	}
	return out, nil
}
