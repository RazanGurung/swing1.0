package domprofile

import (
	"bytes"
	"compress/gzip"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"math"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

const diskFormatVersion = 1

type diskProfile struct {
	Version   int        `json:"version"`
	Meta      Meta       `json:"meta"`
	Levels    []Level    `json:"levels"`
	Seen      []identity `json:"seen"`
	ResetFull bool       `json:"resetFull,omitempty"`
}

func New(dir string) (*Store, error) {
	s := &Store{dir: dir, catalog: map[string]Meta{}, loaded: map[string]*entry{}, ready: map[string]bool{}, acked: map[string]bool{}, levelLimit: MaxLevels, recordLimit: MaxRecords, diskLimit: MaxDiskBytes}
	if err := os.MkdirAll(filepath.Join(dir, "archive"), 0700); err != nil {
		return nil, err
	}
	files, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	for _, f := range files {
		if !strings.HasSuffix(f.Name(), ".json.gz") {
			continue
		}
		d, err := readDisk(filepath.Join(dir, f.Name()))
		if err != nil {
			return nil, fmt.Errorf("profile restore %s: %w", f.Name(), err)
		}
		m := d.Meta
		if !ValidCoin(m.Coin) || m.Network != "mainnet" || !validMeta(m) || len(d.Levels) > MaxLevels || len(d.Seen) > MaxSeen || f.Name() != fileKey(m.Coin)+".json.gz" {
			return nil, fmt.Errorf("invalid profile metadata: %s", f.Name())
		}
		if len(s.catalog) >= MaxProfiles {
			return nil, ErrCapacity
		}
		s.catalog[m.Coin] = cloneMeta(m)
	}
	intent, err := os.ReadFile(filepath.Join(dir, "collection.json"))
	if err == nil {
		var coins []string
		if err = json.Unmarshal(intent, &coins); err != nil {
			return nil, err
		}
		for _, c := range coins {
			if ValidCoin(c) && !slices.Contains(s.desired, c) && len(s.desired) < MaxLeases {
				s.desired = append(s.desired, c)
			}
		}
	} else if !os.IsNotExist(err) {
		return nil, err
	}
	// Desired entries are loaded when their subscriptions are reapplied.
	if err := s.loadResetPolicy(); err != nil {
		return nil, err
	}
	return s, nil
}
func readDisk(path string) (diskProfile, error) {
	var d diskProfile
	f, err := os.Open(path)
	if err != nil {
		return d, err
	}
	defer f.Close()
	z, err := gzip.NewReader(io.LimitReader(f, MaxDiskBytes+1))
	if err != nil {
		return d, err
	}
	defer z.Close()
	data, err := io.ReadAll(io.LimitReader(z, MaxFileBytes+1))
	if err != nil {
		return d, err
	}
	if int64(len(data)) > MaxFileBytes {
		return d, ErrCapacity
	}
	err = json.Unmarshal(data, &d)
	if err == nil && d.Version != diskFormatVersion {
		err = fmt.Errorf("unsupported profile checkpoint version %d", d.Version)
	}
	return d, err
}
func (s *Store) loadLocked(coin string, now int64, create bool) (*entry, error) {
	if !ValidCoin(coin) {
		return nil, ErrMissing
	}
	if e := s.loaded[coin]; e != nil {
		return e, nil
	}
	m, exists := s.catalog[coin]
	if !exists {
		if !create {
			return nil, ErrMissing
		}
		if len(s.catalog) >= MaxProfiles || s.records() >= s.recordLimit {
			return nil, ErrCapacity
		}
		e := newEntry(coin, 1, now)
		s.loaded[coin] = e
		s.catalog[coin] = cloneMeta(e.meta)
		return e, nil
	}
	d, err := readDisk(filepath.Join(s.dir, fileKey(coin)+".json.gz"))
	if err != nil {
		return nil, err
	}
	if !validMeta(d.Meta) || d.Meta.Coin != coin || d.Meta.Network != "mainnet" || d.Meta.ID != m.ID || len(d.Levels) > s.levelLimit || len(d.Seen) > MaxSeen || s.records()+len(d.Levels)+len(d.Seen) > s.recordLimit {
		return nil, ErrCapacity
	}
	e := &entry{meta: cloneMeta(d.Meta), levels: map[string]Level{}, seen: map[string]int64{}, dirty: true, resetFull: d.ResetFull}
	var b, v float64
	var count int64
	for _, l := range d.Levels {
		px, err := strconvPrice(l.Price)
		if err != nil || !(px > 0) || !finite(px) || strconv.FormatFloat(px, 'f', -1, 64) != l.Price || !finite(l.Buy+l.Sell) || l.Buy < 0 || l.Sell < 0 || l.Count < 1 || l.Last < e.meta.Started {
			return nil, fmt.Errorf("invalid profile level")
		}
		if _, duplicate := e.levels[l.Price]; duplicate {
			return nil, fmt.Errorf("duplicate profile level")
		}
		e.levels[l.Price] = l
		b += l.Buy
		v += l.Sell
		count += l.Count
	}
	if !finite(b+v) || count != e.meta.Count || !near(b, e.meta.Buy) || !near(v, e.meta.Sell) || len(e.levels) != e.meta.LevelCount {
		return nil, fmt.Errorf("profile totals mismatch")
	}
	for _, id := range d.Seen {
		if id.Time > e.meta.ReplayFloor && len(id.Key) <= 512 {
			e.seen[id.Key] = id.Time
		}
	}
	if e.meta.Paused == 0 {
		e.meta.Paused = max(e.meta.Started, e.meta.Covered)
	}
	e.meta.Revision++
	s.loaded[coin] = e
	s.status(e)
	return e, nil
}
func strconvPrice(price string) (float64, error) { return strconv.ParseFloat(price, 64) }
func near(a, b float64) bool                     { return math.Abs(a-b) <= math.Max(1, math.Abs(b))*1e-9 }
func diskCopy(e *entry, now int64) diskProfile {
	d := diskProfile{Version: diskFormatVersion, Meta: cloneMeta(e.meta), Levels: []Level{}, Seen: []identity{}, ResetFull: e.resetFull}
	d.Meta.Checkpoint = now
	for _, l := range e.levels {
		d.Levels = append(d.Levels, l)
	}
	for k, t := range e.seen {
		d.Seen = append(d.Seen, identity{k, t})
	}
	return d
}
func encode(d diskProfile) ([]byte, error) {
	data, err := json.Marshal(d)
	if err != nil {
		return nil, err
	}
	if int64(len(data)) > MaxFileBytes {
		return nil, ErrCapacity
	}
	var buf bytes.Buffer
	z := gzip.NewWriter(&buf)
	if _, err = z.Write(data); err != nil {
		return nil, err
	}
	if err = z.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
func (s *Store) dirUsage() (int64, error) {
	var total int64
	err := filepath.WalkDir(s.dir, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() || !strings.HasSuffix(p, ".json.gz") {
			return nil
		}
		i, err := d.Info()
		if err != nil {
			return err
		}
		total += i.Size()
		return nil
	})
	return total, err
}

func (s *Store) writeFileWithUsage(path string, data []byte, currentDisk *int64) error {
	var oldSize int64
	if fi, err := os.Stat(path); err == nil {
		oldSize = fi.Size()
	}
	newTotal := *currentDisk - oldSize + int64(len(data))
	if newTotal > s.diskLimit {
		return ErrCapacity
	}
	if err := atomicFile(path, data); err != nil {
		return err
	}
	*currentDisk = newTotal
	return nil
}

func (s *Store) writeFile(path string, data []byte) error {
	currentDisk, err := s.dirUsage()
	if err != nil {
		return err
	}
	return s.writeFileWithUsage(path, data, &currentDisk)
}
func atomicFile(path string, data []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".profile-*.tmp")
	if err != nil {
		return err
	}
	name := f.Name()
	defer os.Remove(name)
	if err = f.Chmod(0600); err == nil {
		_, err = f.Write(data)
	}
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	if err = os.Rename(name, path); err != nil {
		return err
	}
	dir, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}
func (s *Store) Save(now int64) error {
	s.saveMu.Lock()
	defer s.saveMu.Unlock()
	s.mu.Lock()
	copies := map[string]diskProfile{}
	for c, e := range s.loaded {
		if e.dirty {
			copies[c] = diskCopy(e, now)
		}
	}
	intent := append([]string{}, s.desired...)
	dirtyIntent := s.dirtyIntent
	s.mu.Unlock()
	currentDisk, _ := s.dirUsage()
	var lastErr error
	for c, d := range copies {
		data, err := encode(d)
		if err == nil {
			err = s.writeFileWithUsage(filepath.Join(s.dir, fileKey(c)+".json.gz"), data, &currentDisk)
		}
		if err != nil {
			lastErr = err
			s.mu.Lock()
			s.diskError = err.Error()
			if e := s.loaded[c]; e != nil {
				e.meta.Error = "profile persistence: " + err.Error()
				if e.meta.Paused == 0 {
					e.meta.Paused = max(e.meta.Covered, e.meta.Started)
				}
				e.meta.Revision++
				e.dirty = true
				s.status(e)
			}
			s.mu.Unlock()
			continue
		}
		s.mu.Lock()
		if e := s.loaded[c]; e != nil && e.meta.ID == d.Meta.ID {
			e.meta.Checkpoint = now
			if strings.HasPrefix(e.meta.Error, "profile persistence:") {
				gap(e, max(e.meta.Started, e.meta.Covered), now, "Storage interrupted collection")
				e.meta.Error = ""
				e.meta.Revision++
				e.dirty = true
				if s.connected && s.ready[c] && s.wanted(c) {
					e.meta.Paused = 0
					e.meta.Covered = now
				}
				s.status(e)
			}
			s.catalog[c] = cloneMeta(e.meta)
			if e.meta.Revision == d.Meta.Revision && e.meta.Covered == d.Meta.Covered {
				e.dirty = false
				if !s.wanted(c) {
					delete(s.loaded, c)
				}
			}
		}
		s.mu.Unlock()
	}
	if dirtyIntent {
		data, _ := json.Marshal(intent)
		if err := atomicFile(filepath.Join(s.dir, "collection.json"), data); err != nil {
			return err
		}
		s.mu.Lock()
		if slices.Equal(intent, s.desired) {
			s.dirtyIntent = false
		}
		s.mu.Unlock()
	}
	return lastErr
}
func (s *Store) Reset(coin, expected string, now int64) (Snapshot, error) {
	if _, err := s.ensureReset(coin, now); err != nil {
		return Snapshot{}, err
	}
	s.saveMu.Lock()
	defer s.saveMu.Unlock()
	s.mu.Lock()
	defer s.mu.Unlock()
	old, err := s.loadLocked(coin, now, false)
	if err != nil {
		return Snapshot{}, err
	}
	if old.meta.ID != expected {
		return Snapshot{}, ErrConflict
	}
	return s.resetLocked(old, now, now)
}

// Caller holds saveMu and mu. Publish the new generation only after the old
// archive and replacement checkpoint have both been durably committed.
func (s *Store) resetLocked(old *entry, now, started int64) (Snapshot, error) {
	coin := old.meta.Coin
	// Hold profile mutation through the rare interactive archive/reset commit.
	d := diskCopy(old, now)
	data, err := encode(d)
	if err == nil {
		err = s.writeFile(filepath.Join(s.dir, "archive", old.meta.ID+".json.gz"), data)
	}
	if err != nil {
		return Snapshot{}, err
	}
	next := newEntry(coin, old.meta.Generation+1, now)
	next.meta.Started = started
	next.resetFull = true
	if s.ready[coin] && s.connected && s.wanted(coin) {
		next.meta.Paused = 0
		next.meta.Covered = now
		// A reconnect can finish before the first post-boundary read. Carry
		// the part of its coverage gap that belongs to the new UTC period.
		for _, g := range old.meta.Gaps {
			gap(next, max(started, g.From), min(now, g.To), g.Reason)
		}
		if old.meta.Covered < started && now-old.meta.Covered > 10000 {
			gap(next, started, now, "Collection interrupted")
		}
	}
	s.status(next)
	nd := diskCopy(next, now)
	data, err = encode(nd)
	if err == nil {
		err = s.writeFile(filepath.Join(s.dir, fileKey(coin)+".json.gz"), data)
	}
	if err != nil {
		return Snapshot{}, err
	}
	next.meta.Checkpoint = now
	next.dirty = false
	s.loaded[coin] = next
	s.catalog[coin] = cloneMeta(next.meta)
	return s.snapshot(next, true, 0, nil), nil
}

// Start checkpoints active coverage off the read pump. The returned function
// drains this worker and flushes even when the application context is canceled.
func (s *Store) Start(ctx context.Context) func() error {
	child, cancel := context.WithCancel(ctx)
	done := make(chan struct{})
	go func() {
		defer close(done)
		tick := time.NewTicker(5 * time.Second)
		defer tick.Stop()
		for {
			select {
			case <-child.Done():
				return
			case <-tick.C:
				now := time.Now().UnixMilli()
				if err := s.ResetDue(now); err != nil {
					log.Printf("DOM profile scheduled reset failed: %v", err)
				}
				s.Touch(now)
				if err := s.Save(now); err != nil {
					log.Printf("DOM profile checkpoint failed: %v", err)
				}
			}
		}
	}()
	return func() error { cancel(); <-done; return s.Save(time.Now().UnixMilli()) }
}

func validMeta(m Meta) bool {
	parts := strings.Split(m.ID, "-")
	if len(parts) != 3 || parts[0] != fileKey(m.Coin) {
		return false
	}
	g, err := strconv.ParseUint(parts[1], 10, 64)
	t, err2 := strconv.ParseInt(parts[2], 10, 64)
	if err != nil || err2 != nil || g != m.Generation || g == 0 || t <= 0 || m.Started <= 0 || m.Revision == 0 || m.Count < 0 || m.LevelCount < 0 || m.LevelCount > MaxLevels || !finite(m.Buy+m.Sell) || m.Buy < 0 || m.Sell < 0 || len(m.Gaps) > 128 {
		return false
	}
	for _, gap := range m.Gaps {
		if gap.From < m.Started || gap.To <= gap.From || len(gap.Reason) > 200 {
			return false
		}
	}
	return true
}
