// Package domprofile owns durable observed public-trade volume independently
// of browser sessions, rolling flow samples and whale marker identities.
package domprofile

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"sync"
)

const ReplayWindowMs int64 = 120000
const MaxSeen = 12000
const MaxLevels = 50000
const MaxRecords = 250000
const MaxProfiles = 256
const MaxLeases = 50
const MaxDiskBytes int64 = 64 << 20
const MaxFileBytes int64 = 32 << 20

var ErrCapacity = errors.New("profile capacity reached; existing history retained")
var ErrConflict = errors.New("profile changed; reload before resetting")
var ErrMissing = errors.New("profile not found")

type Gap struct {
	From   int64  `json:"from"`
	To     int64  `json:"to"`
	Reason string `json:"reason"`
}
type Level struct {
	Price string  `json:"price"`
	Buy   float64 `json:"buyVol"`
	Sell  float64 `json:"sellVol"`
	Count int64   `json:"count"`
	Last  int64   `json:"lastTime"`
}
type Meta struct {
	Coin        string  `json:"coin"`
	Network     string  `json:"network"`
	ID          string  `json:"profileId"`
	Generation  uint64  `json:"generation"`
	Revision    uint64  `json:"revision"`
	Started     int64   `json:"startedAt"`
	Covered     int64   `json:"coveredThrough"`
	Checkpoint  int64   `json:"checkpointAt"`
	Status      string  `json:"status"`
	Gaps        []Gap   `json:"gaps"`
	Paused      int64   `json:"pausedAt"`
	LevelCount  int     `json:"levelCount"`
	Buy         float64 `json:"buyVol"`
	Sell        float64 `json:"sellVol"`
	Count       int64   `json:"count"`
	Latest      int64   `json:"latestTime"`
	ReplayFloor int64   `json:"replayFloor"`
	Error       string  `json:"error,omitempty"`
}
type Snapshot struct {
	Meta
	ResetPolicy ResetPolicy `json:"resetPolicy"`
	Full        bool        `json:"full"`
	Base        uint64      `json:"baseRevision"`
	Levels      []Level     `json:"levels"`
}
type identity struct {
	Key  string `json:"key"`
	Time int64  `json:"time"`
}
type entry struct {
	meta      Meta
	levels    map[string]Level
	seen      map[string]int64
	dirty     bool
	resetFull bool
}
type Store struct {
	mu          sync.Mutex
	saveMu      sync.Mutex
	dir         string
	catalog     map[string]Meta
	loaded      map[string]*entry
	desired     []string
	ready       map[string]bool
	acked       map[string]bool
	connected   bool
	dirtyIntent bool
	diskError   string
	levelLimit  int
	recordLimit int
	diskLimit   int64
	resetPolicy ResetPolicy
}

func ValidCoin(coin string) bool {
	if len(coin) == 0 || len(coin) > 64 || strings.TrimSpace(coin) != coin {
		return false
	}
	for _, c := range coin {
		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.ContainsRune(":_-./", c)) {
			return false
		}
	}
	return true
}
func fileKey(coin string) string {
	h := sha256.Sum256([]byte("mainnet:" + coin))
	return hex.EncodeToString(h[:16])
}
func newEntry(coin string, generation uint64, now int64) *entry {
	return &entry{meta: Meta{Coin: coin, Network: "mainnet", ID: fmt.Sprintf("%s-%d-%d", fileKey(coin), generation, now), Generation: generation, Revision: 1, Started: now, Paused: now, Status: "WAITING", Gaps: []Gap{}}, levels: map[string]Level{}, seen: map[string]int64{}, dirty: true}
}
func cloneMeta(m Meta) Meta { m.Gaps = append([]Gap{}, m.Gaps...); return m }
func (s *Store) wanted(coin string) bool {
	for _, c := range s.desired {
		if c == coin {
			return true
		}
	}
	return false
}
func (s *Store) records() int {
	n := 0
	for _, e := range s.loaded {
		n += len(e.levels) + len(e.seen)
	}
	return n
}
func (s *Store) status(e *entry) {
	switch {
	case e.meta.Error != "":
		if strings.Contains(e.meta.Error, "capacity") {
			e.meta.Status = "CAPACITY"
		} else {
			e.meta.Status = "STORAGE ERROR"
		}
	case !s.wanted(e.meta.Coin):
		e.meta.Status = "PAUSED"
	case !s.connected:
		e.meta.Status = "OFFLINE"
	case !s.ready[e.meta.Coin]:
		e.meta.Status = "WAITING"
	case len(e.meta.Gaps) > 0:
		e.meta.Status = "GAPS"
	default:
		e.meta.Status = "LIVE"
	}
}
func gap(e *entry, from, to int64, reason string) {
	from = max(from, e.meta.Started)
	if to <= from {
		return
	}
	e.meta.Gaps = append(e.meta.Gaps, Gap{from, to, reason})
	sort.Slice(e.meta.Gaps, func(i, j int) bool { return e.meta.Gaps[i].From < e.meta.Gaps[j].From })
	merged := []Gap{}
	for _, next := range e.meta.Gaps {
		if len(merged) > 0 && merged[len(merged)-1].To >= next.From && merged[len(merged)-1].Reason == next.Reason {
			merged[len(merged)-1].To = max(merged[len(merged)-1].To, next.To)
		} else {
			merged = append(merged, next)
		}
	}
	if len(merged) > 128 {
		merged[1] = Gap{merged[0].From, max(merged[0].To, merged[1].To), "Multiple unverified intervals"}
		merged = merged[1:]
	}
	e.meta.Gaps = merged
}

// SetDesired retains the last selected/watchlist intent even without browsers.
// Paused profiles are checkpointed and subsequently unloaded, never evicted.
func (s *Store) SetDesired(coins []string, now int64) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	next := []string{}
	seen := map[string]bool{}
	for _, c := range coins {
		if ValidCoin(c) && !seen[c] && len(next) < MaxLeases {
			seen[c] = true
			next = append(next, c)
		}
	}
	for _, c := range next {
		if _, err := s.loadLocked(c, now, true); err != nil {
			return err
		}
	}
	for c, e := range s.loaded {
		if s.wanted(c) && !seen[c] {
			if e.meta.Error == "" && s.ready[c] && s.connected {
				e.meta.Covered = now
			}
			if e.meta.Paused == 0 {
				e.meta.Paused = max(e.meta.Covered, e.meta.Started)
			}
			e.meta.Revision++
			e.dirty = true
			delete(s.ready, c)
		}
	}
	s.desired = next
	s.dirtyIntent = true
	for c, e := range s.loaded {
		if seen[c] && e.meta.Paused == 0 && !s.ready[c] {
			e.meta.Paused = now
		}
		if seen[c] && s.acked[c] {
			s.resume(e, now)
		}
		s.status(e)
	}
	return nil
}
func (s *Store) Desired() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string{}, s.desired...)
}
func (s *Store) SetConnected(connected bool, now int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.connected = connected
	if !connected {
		clear(s.acked)
		for c, e := range s.loaded {
			if s.wanted(c) && s.ready[c] {
				if e.meta.Error == "" {
					e.meta.Covered = now
				}
				if e.meta.Paused == 0 {
					e.meta.Paused = max(e.meta.Covered, e.meta.Started)
				}
				e.meta.Revision++
				e.dirty = true
			}
			delete(s.ready, c)
			s.status(e)
		}
	}
}

// MarkReady is called on the upstream trades subscription acknowledgement.
func (s *Store) MarkReady(coin string, now int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.connected {
		return
	}
	s.acked[coin] = true
	e := s.loaded[coin]
	if e != nil && s.wanted(coin) {
		s.resume(e, now)
	}
}
func (s *Store) MarkUnready(coin string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.acked, coin)
}
func (s *Store) resume(e *entry, now int64) {
	coin := e.meta.Coin
	if !s.connected || s.ready[coin] {
		return
	}
	if e.meta.Paused > 0 {
		if e.meta.Count == 0 && e.meta.Covered == 0 {
			e.meta.Started = now
		} else {
			gap(e, e.meta.Paused, now, "Collection interrupted")
		}
	}
	e.meta.Paused = 0
	e.meta.Covered = now
	e.meta.Revision++
	e.dirty = true
	s.ready[coin] = true
	s.status(e)
}
func (s *Store) Touch(now int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for c, e := range s.loaded {
		if s.connected && s.ready[c] && s.wanted(c) && e.meta.Error == "" {
			e.meta.Covered = now
			e.dirty = true
		}
	}
}
func (s *Store) snapshot(e *entry, full bool, base uint64, changed map[string]Level) Snapshot {
	out := Snapshot{Meta: cloneMeta(e.meta), ResetPolicy: s.resetPolicy, Full: full, Base: base, Levels: []Level{}}
	if full {
		changed = e.levels
	}
	for _, l := range changed {
		out.Levels = append(out.Levels, l)
	}
	sort.Slice(out.Levels, func(i, j int) bool {
		a, _ := strconv.ParseFloat(out.Levels[i].Price, 64)
		b, _ := strconv.ParseFloat(out.Levels[j].Price, 64)
		return a < b
	})
	return out
}
func (s *Store) Snapshot(coin string, now int64) (Snapshot, error) {
	if _, err := s.ensureReset(coin, now); err != nil {
		return Snapshot{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	e, err := s.loadLocked(coin, now, false)
	if err != nil {
		return Snapshot{}, err
	}
	s.status(e)
	return s.snapshot(e, true, 0, nil), nil
}

func (s *Store) SnapshotSince(coin, id string, revision uint64, now int64) (Snapshot, error) {
	if _, err := s.ensureReset(coin, now); err != nil {
		return Snapshot{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	e, err := s.loadLocked(coin, now, false)
	if err != nil {
		return Snapshot{}, err
	}
	s.status(e)
	return s.snapshot(e, e.meta.ID != id || e.meta.Revision != revision, revision, nil), nil
}

// Apply folds a batch once at upstream ingress. Returned levels are absolute
// values, with an explicit predecessor revision for downstream loss detection.
func (s *Store) Apply(coin string, raw []interface{}, now int64) *Snapshot {
	rotated, err := s.ensureReset(coin, now)
	if err != nil {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	e := s.loaded[coin]
	if e == nil || !s.wanted(coin) || !s.ready[coin] || !s.connected || e.meta.Error != "" {
		return nil
	}
	// The quiet-period worker may have rotated before any trade arrived.
	// Its first trade frame must replace every browser's prior generation.
	full := rotated || e.resetFull
	base := e.meta.Revision
	changed := map[string]Level{}
	occ := map[string]int{}
	metadataChanged := false
	recordCount := s.records()
	type print struct {
		key, price string
		size       float64
		time       int64
		buy        bool
	}
	valid := []print{}
	for _, r := range raw {
		t, ok := r.(map[string]interface{})
		if !ok {
			continue
		}
		if c, _ := t["coin"].(string); c != "" && c != coin {
			continue
		}
		p, ok1 := t["px"].(string)
		z, ok2 := t["sz"].(string)
		side, _ := t["side"].(string)
		px, err1 := strconv.ParseFloat(p, 64)
		sz, err2 := strconv.ParseFloat(z, 64)
		ts, err3 := strconv.ParseFloat(scalar(t["time"]), 64)
		if !ok1 || !ok2 || err1 != nil || err2 != nil || err3 != nil || !(px > 0) || !(sz > 0) || !finite(px) || !finite(sz) || !finite(px*sz) || !finite(ts) || ts != math.Trunc(ts) || ts < float64(e.meta.Started) || ts > float64(now+2000) || (side != "B" && side != "A") {
			continue
		}
		when := int64(ts)
		price := strconv.FormatFloat(px, 'f', -1, 64)
		tid := scalar(t["tid"])
		fingerprint := fmt.Sprintf("%d:%s:%s:%s", when, price, strconv.FormatFloat(sz, 'f', -1, 64), side)
		key := ""
		if tid != "" {
			key = fmt.Sprintf("%d:%s:%s", when, coin, tid)
		} else if hash, _ := t["hash"].(string); hash != "" {
			key = hash + ":" + fingerprint
		} else {
			key = fmt.Sprintf("fallback:%s:%d", fingerprint, occ[fingerprint])
			occ[fingerprint]++
		}
		if len(key) > 512 {
			continue
		}
		valid = append(valid, print{key, price, sz, when, side == "B"})
	}
	sort.SliceStable(valid, func(i, j int) bool { return valid[i].time < valid[j].time })
	for _, t := range valid {
		if _, ok := e.seen[t.key]; ok {
			continue
		}
		if t.time <= e.meta.ReplayFloor {
			gap(e, t.time, t.time+1, "Print outside replay coverage")
			metadataChanged = true
			continue
		}
		_, exists := e.levels[t.price]
		if (!exists && len(e.levels) >= s.levelLimit) || recordCount+1+boolInt(!exists) > s.recordLimit {
			e.meta.Error = "profile capacity reached"
			metadataChanged = true
			break
		}
		l := e.levels[t.price]
		l.Price = t.price
		nextBuy, nextSell := l.Buy, l.Sell
		if t.buy {
			nextBuy += t.size
		} else {
			nextSell += t.size
		}
		b, v := e.meta.Buy, e.meta.Sell
		if t.buy {
			b += t.size
		} else {
			v += t.size
		}
		if !finite(nextBuy+nextSell) || !finite(b+v) {
			e.meta.Error = "profile capacity reached: numeric range"
			metadataChanged = true
			break
		}
		l.Buy = nextBuy
		l.Sell = nextSell
		l.Count++
		l.Last = max(l.Last, t.time)
		e.levels[t.price] = l
		changed[t.price] = l
		e.meta.Buy = b
		e.meta.Sell = v
		e.meta.Count++
		e.meta.Latest = max(e.meta.Latest, t.time)
		e.seen[t.key] = t.time
		recordCount++
		if !exists {
			recordCount++
		}

	}
	// Expire replay identities once per batch, away from the per-print hot path.
	floor := e.meta.Latest - ReplayWindowMs
	for k, tm := range e.seen {
		if tm <= floor {
			delete(e.seen, k)
		}
	}
	e.meta.ReplayFloor = max(e.meta.ReplayFloor, floor)
	if len(e.seen) > MaxSeen {
		ids := make([]identity, 0, len(e.seen))
		for k, tm := range e.seen {
			ids = append(ids, identity{k, tm})
		}
		sort.Slice(ids, func(i, j int) bool { return ids[i].Time < ids[j].Time })
		cut := ids[len(ids)-MaxSeen-1].Time
		e.meta.ReplayFloor = max(e.meta.ReplayFloor, cut)
		for k, tm := range e.seen {
			if tm <= cut {
				delete(e.seen, k)
			}
		}
	}
	if len(changed) == 0 && !metadataChanged && !full {
		return nil
	}
	e.meta.LevelCount = len(e.levels)
	if e.meta.Error == "" {
		e.meta.Covered = now
	} else if e.meta.Paused == 0 {
		e.meta.Paused = max(e.meta.Started, e.meta.Covered)
	}
	e.meta.Revision++
	e.dirty = true
	s.status(e)
	out := s.snapshot(e, full, base, changed)
	e.resetFull = false
	return &out
}
func finite(v float64) bool { return !math.IsNaN(v) && !math.IsInf(v, 0) }
func scalar(v interface{}) string {
	switch x := v.(type) {
	case string:
		return x
	case json.Number:
		return string(x)
	case float64:
		return strconv.FormatFloat(x, 'f', -1, 64)
	case int64:
		return strconv.FormatInt(x, 10)
	case int:
		return strconv.Itoa(x)
	}
	return ""
}

func boolInt(v bool) int {
	if v {
		return 1
	}
	return 0
}
