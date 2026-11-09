package domprofile

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"time"
)

// One durable UTC schedule owns every market. Changing it takes effect at the
// next boundary; enabling a schedule never erases an existing session early.
type ResetPolicy struct {
	Mode        string `json:"mode"`
	Timezone    string `json:"timezone"`
	Revision    uint64 `json:"revision"`
	EffectiveAt int64  `json:"effectiveAt"`
}

var ErrResetPolicy = errors.New("reset mode must be manual, daily or weekly in UTC")

func validResetMode(mode string) bool {
	return mode == "manual" || mode == "daily" || mode == "weekly"
}

func (s *Store) loadResetPolicy() error {
	path := filepath.Join(s.dir, "reset-policy.json")
	data, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		s.resetPolicy = ResetPolicy{"weekly", "UTC", 1, time.Now().UnixMilli()}
		data, _ = json.Marshal(s.resetPolicy)
		return atomicFile(path, data)
	}
	if err != nil {
		return err
	}
	if json.Unmarshal(data, &s.resetPolicy) != nil || !validResetMode(s.resetPolicy.Mode) || s.resetPolicy.Timezone != "UTC" || s.resetPolicy.Revision == 0 || s.resetPolicy.EffectiveAt <= 0 {
		return ErrResetPolicy
	}
	return nil
}

func (s *Store) ResetPolicy() ResetPolicy {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.resetPolicy
}

func (s *Store) SetResetPolicy(mode string, expected uint64, now int64) (ResetPolicy, error) {
	s.saveMu.Lock()
	defer s.saveMu.Unlock()
	s.mu.Lock()
	defer s.mu.Unlock()
	if !validResetMode(mode) || now <= 0 {
		return s.resetPolicy, ErrResetPolicy
	}
	if expected != s.resetPolicy.Revision {
		return s.resetPolicy, ErrConflict
	}
	if mode == s.resetPolicy.Mode {
		return s.resetPolicy, nil
	}
	next := ResetPolicy{mode, "UTC", s.resetPolicy.Revision + 1, now}
	data, err := json.Marshal(next)
	if err == nil {
		err = atomicFile(filepath.Join(s.dir, "reset-policy.json"), data)
	}
	if err != nil {
		return s.resetPolicy, err
	}
	s.resetPolicy = next
	return next, nil
}

func resetBoundary(mode string, now int64) int64 {
	if mode == "manual" {
		return 0
	}
	t := time.UnixMilli(now).UTC()
	day := time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
	if mode == "weekly" {
		day = day.AddDate(0, 0, -(int(day.Weekday())+6)%7)
	}
	return day.UnixMilli()
}

func (s *Store) resetDueLocked(coin string, now int64) int64 {
	boundary := resetBoundary(s.resetPolicy.Mode, now)
	m, exists := s.catalog[coin]
	if e := s.loaded[coin]; e != nil {
		m, exists = e.meta, true
	}
	if !exists || boundary <= s.resetPolicy.EffectiveAt || boundary <= m.Started {
		return 0
	}
	return boundary
}

// Ordinary ingestion only takes the existing in-memory lock. Archival I/O is
// needed once per boundary and uses the same commit locks as manual reset.
func (s *Store) ensureReset(coin string, now int64) (bool, error) {
	s.mu.Lock()
	due := s.resetDueLocked(coin, now)
	s.mu.Unlock()
	if due == 0 {
		return false, nil
	}
	s.saveMu.Lock()
	defer s.saveMu.Unlock()
	s.mu.Lock()
	defer s.mu.Unlock()
	due = s.resetDueLocked(coin, now)
	if due == 0 {
		return false, nil
	}
	old, err := s.loadLocked(coin, now, false)
	if err != nil {
		return false, err
	}
	if _, err = s.resetLocked(old, now, due); err != nil {
		return false, err
	}
	if !s.wanted(coin) {
		delete(s.loaded, coin)
	}
	return true, nil
}

// Include quiet and unloaded profiles without opening any new trade feeds.
// Active profiles go first, releasing their old record budget before cold loads.
func (s *Store) ResetDue(now int64) error {
	s.mu.Lock()
	coins := make([]string, 0, len(s.catalog))
	active := make(map[string]bool, len(s.loaded))
	for coin := range s.catalog {
		if s.resetDueLocked(coin, now) != 0 {
			coins = append(coins, coin)
			active[coin] = s.loaded[coin] != nil
		}
	}
	s.mu.Unlock()
	sort.Slice(coins, func(i, j int) bool {
		if active[coins[i]] != active[coins[j]] {
			return active[coins[i]]
		}
		return coins[i] < coins[j]
	})
	var last error
	for _, coin := range coins {
		if _, err := s.ensureReset(coin, now); err != nil {
			last = err
		}
	}
	return last
}
