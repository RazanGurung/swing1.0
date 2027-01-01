package domprofile

import (
	"errors"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func utcDate(day int) int64 { return time.Date(2026, 10, day, 0, 0, 0, 0, time.UTC).UnixMilli() }

func scheduledStore(t *testing.T, mode string, now int64) *Store {
	t.Helper()
	s, err := New(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	// Exercise the public update path even when selecting the default mode.
	p, err := s.SetResetPolicy("manual", s.ResetPolicy().Revision, now)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.SetResetPolicy(mode, p.Revision, now); err != nil {
		t.Fatal(err)
	}
	if err = s.SetDesired([]string{"BTC"}, now); err != nil {
		t.Fatal(err)
	}
	s.SetConnected(true, now)
	s.MarkReady("BTC", now)
	return s
}

func TestResetPolicyDefaultsToDurableUniversalUTCWeek(t *testing.T) {
	dir := t.TempDir()
	s, err := New(dir)
	if err != nil {
		t.Fatal(err)
	}
	p := s.ResetPolicy()
	if p.Mode != "weekly" || p.Timezone != "UTC" || p.Revision != 1 || p.EffectiveAt <= 0 {
		t.Fatal(p)
	}
	restored, err := New(dir)
	if err != nil || restored.ResetPolicy() != p {
		t.Fatal("restart changed the schedule", err)
	}
	if resetBoundary("weekly", utcDate(25)) != utcDate(19) || resetBoundary("weekly", utcDate(26)) != utcDate(26) {
		t.Fatal("weekly boundary must be Monday 00:00 UTC")
	}
}

func TestDailyResetSeparatesBoundaryBatchAndArchivesOnce(t *testing.T) {
	now := utcDate(25) + 12*time.Hour.Milliseconds()
	s := scheduledStore(t, "daily", now)
	s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
	old, _ := s.Snapshot("BTC", now+2)
	boundary := utcDate(26)
	if _, err := s.ensureReset("BTC", boundary-1); err != nil || s.loaded["BTC"].meta.ID != old.ID {
		t.Fatal("reset before midnight", err)
	}
	batch := []interface{}{trade(boundary-1, "late", "100", "8", "A"), trade(boundary, "new", "101", "3", "B")}
	got := s.Apply("BTC", batch, boundary)
	if got == nil || !got.Full || got.Generation != old.Generation+1 || got.Started != boundary || got.Count != 1 || got.Buy != 3 || got.Sell != 0 {
		t.Fatal("boundary batch leaked prior period", got)
	}
	archived, err := readDisk(filepath.Join(s.dir, "archive", old.ID+".json.gz"))
	if err != nil || archived.Meta.Count != 1 || archived.Meta.Buy != 2 {
		t.Fatal("old profile was not retained", err, archived.Meta)
	}
	if got := s.Apply("BTC", batch, boundary+1); got != nil {
		t.Fatal("boundary replay was counted twice", got)
	}
	snapshot, err := s.SnapshotSince("BTC", old.ID, old.Revision, boundary+2)
	if err != nil || !snapshot.Full || snapshot.Generation != old.Generation+1 {
		t.Fatal("old browser did not receive full replacement", err, snapshot)
	}
}

func TestWeeklyResetIncludesQuietUnloadedMarketsAndSurvivesRestart(t *testing.T) {
	now := utcDate(25) + time.Hour.Milliseconds()
	s := scheduledStore(t, "weekly", now)
	if err := s.SetDesired([]string{"BTC", "ETH"}, now); err != nil {
		t.Fatal(err)
	}
	s.MarkReady("ETH", now)
	s.Apply("BTC", []interface{}{trade(now+1, "btc", "100", "2", "B")}, now+1)
	eth := trade(now+1, "eth", "200", "3", "A").(map[string]interface{})
	eth["coin"] = "ETH"
	s.Apply("ETH", []interface{}{eth}, now+1)
	if err := s.SetDesired([]string{"BTC"}, now+2); err != nil {
		t.Fatal(err)
	}
	if err := s.Save(now + 3); err != nil || s.loaded["ETH"] != nil {
		t.Fatal("inactive profile did not unload", err)
	}
	// Several missed weeks create one current session, not empty archives.
	boundary := time.UnixMilli(utcDate(26)).AddDate(0, 0, 14).UnixMilli()
	if err := s.ResetDue(boundary + 100); err != nil {
		t.Fatal(err)
	}
	for _, coin := range []string{"BTC", "ETH"} {
		p, err := s.Snapshot(coin, boundary+200)
		if err != nil || p.Count != 0 || p.Generation != 2 || p.Started != boundary {
			t.Fatal(coin, err, p)
		}
	}
	if len(s.Desired()) != 1 || s.Desired()[0] != "BTC" {
		t.Fatal("schedule changed trade subscriptions")
	}
	if err := s.Save(boundary + 300); err != nil {
		t.Fatal(err)
	}
	restored, err := New(s.dir)
	if err != nil {
		t.Fatal(err)
	}
	if err = restored.ResetDue(boundary + 400); err != nil {
		t.Fatal(err)
	}
	p, _ := restored.Snapshot("BTC", boundary+500)
	if p.Generation != 2 {
		t.Fatal("restart reset the same period twice", p)
	}
	if err = restored.ResetDue(boundary - 1); err != nil {
		t.Fatal(err)
	}
	files, _ := os.ReadDir(filepath.Join(s.dir, "archive"))
	if len(files) != 2 {
		t.Fatal("unexpected empty/duplicate archives", len(files))
	}
}

func TestPolicyChangesAreFutureOnlyAndRejectStaleOrFailedWrites(t *testing.T) {
	now := utcDate(25) + time.Hour.Milliseconds()
	s := scheduledStore(t, "manual", now)
	s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
	old, _ := s.Snapshot("BTC", now+2)
	p, err := s.SetResetPolicy("daily", s.ResetPolicy().Revision, now+3)
	if err != nil {
		t.Fatal(err)
	}
	got, _ := s.Snapshot("BTC", now+4)
	if got.ID != old.ID || got.Count != old.Count {
		t.Fatal("changing the option erased history immediately", got)
	}
	if _, err = s.SetResetPolicy("weekly", p.Revision-1, now+5); !errors.Is(err, ErrConflict) {
		t.Fatal("stale tab overwrote global policy", err)
	}
	path := filepath.Join(s.dir, "reset-policy.json")
	if err = os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err = os.Mkdir(path, 0700); err != nil {
		t.Fatal(err)
	}
	if _, err = s.SetResetPolicy("weekly", p.Revision, now+6); err == nil || s.ResetPolicy() != p {
		t.Fatal("failed policy save changed memory", err)
	}
	if _, err = s.SetResetPolicy("local", p.Revision, now+7); !errors.Is(err, ErrResetPolicy) {
		t.Fatal("invalid mode accepted", err)
	}
}

func TestResetFailureRetainsHistoryAndConcurrentRetryRotatesOnce(t *testing.T) {
	now := utcDate(25) + time.Hour.Milliseconds()
	s := scheduledStore(t, "daily", now)
	s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
	old, _ := s.Snapshot("BTC", now+2)
	s.diskLimit = 1
	boundary := utcDate(26)
	if err := s.ResetDue(boundary); err == nil || s.loaded["BTC"].meta.ID != old.ID || s.loaded["BTC"].meta.Count != 1 {
		t.Fatal("failed archival lost history", err)
	}
	if p := s.Apply("BTC", []interface{}{trade(boundary, "new", "100", "8", "B")}, boundary); p != nil || s.loaded["BTC"].meta.Count != 1 {
		t.Fatal("failed reset mixed periods", p)
	}
	s.diskLimit = MaxDiskBytes
	var wg sync.WaitGroup
	for range 8 {
		wg.Go(func() {
			if err := s.ResetDue(boundary + 1); err != nil {
				t.Error(err)
			}
		})
	}
	wg.Wait()
	p, _ := s.Snapshot("BTC", boundary+2)
	files, _ := os.ReadDir(filepath.Join(s.dir, "archive"))
	if p.Generation != old.Generation+1 || len(files) != 1 {
		t.Fatal("concurrent boundary resets duplicated generation", p.Generation, len(files))
	}
}

func TestManualResetAndModeChangesKeepTheNextUTCBoundary(t *testing.T) {
	now := utcDate(25) + time.Hour.Milliseconds()
	s := scheduledStore(t, "weekly", now)
	s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
	old, _ := s.Snapshot("BTC", now+2)
	manual, err := s.Reset("BTC", old.ID, now+3)
	if err != nil || manual.Generation != 2 {
		t.Fatal(err, manual)
	}
	monday, err := s.Snapshot("BTC", utcDate(26))
	if err != nil || monday.Generation != 3 || monday.Started != utcDate(26) {
		t.Fatal("manual reset disabled the weekly boundary", err, monday)
	}
	if _, err = s.SetResetPolicy("daily", s.ResetPolicy().Revision, utcDate(26)+1); err != nil {
		t.Fatal(err)
	}
	tuesday, _ := s.Snapshot("BTC", utcDate(27))
	if tuesday.Generation != 4 || tuesday.Started != utcDate(27) {
		t.Fatal("daily option missed the next midnight", tuesday)
	}
	s.Apply("BTC", []interface{}{trade(utcDate(27)+1, "retained", "100", "3", "B")}, utcDate(27)+1)
	if _, err = s.SetResetPolicy("manual", s.ResetPolicy().Revision, utcDate(27)+2); err != nil {
		t.Fatal(err)
	}
	p, err := s.Snapshot("BTC", utcDate(35))
	if err != nil || p.Generation != 4 || p.Count != 1 {
		t.Fatal("manual mode reset itself", err, p)
	}
}

func TestResetPreservesTheCurrentPeriodsReconnectGap(t *testing.T) {
	boundary := utcDate(26)
	now := boundary - 1000
	s := scheduledStore(t, "daily", now)
	s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
	s.SetConnected(false, now+2)
	s.SetConnected(true, boundary+30000)
	s.MarkReady("BTC", boundary+30000)
	p, err := s.Snapshot("BTC", boundary+30001)
	if err != nil || p.Started != boundary || p.Count != 0 || p.Status != "GAPS" || len(p.Gaps) != 1 || p.Gaps[0].From != boundary || p.Gaps[0].To != boundary+30000 {
		t.Fatal("reset claimed coverage during an outage", err, p)
	}
	if err = s.Save(boundary + 30002); err != nil {
		t.Fatal(err)
	}
	if _, err = New(s.dir); err != nil {
		t.Fatal("coverage gaps did not survive checkpoint validation", err)
	}
}

func TestQuietRolloverFirstTradeReplacesBrowsersEvenAfterRestart(t *testing.T) {
	for _, restart := range []bool{false, true} {
		t.Run(map[bool]string{false: "worker", true: "restart"}[restart], func(t *testing.T) {
			now := utcDate(25) + time.Hour.Milliseconds()
			s := scheduledStore(t, "daily", now)
			s.Apply("BTC", []interface{}{trade(now+1, "old", "100", "2", "B")}, now+1)
			if err := s.Save(now + 2); err != nil {
				t.Fatal(err)
			}
			boundary := utcDate(26)
			if err := s.ResetDue(boundary); err != nil {
				t.Fatal(err)
			}
			if restart {
				var err error
				s, err = New(s.dir)
				if err != nil {
					t.Fatal(err)
				}
				if err = s.SetDesired(s.Desired(), boundary+1); err != nil {
					t.Fatal(err)
				}
				s.SetConnected(true, boundary+1)
				s.MarkReady("BTC", boundary+1)
			}
			first := s.Apply("BTC", []interface{}{trade(boundary+2, "new", "101", "3", "B")}, boundary+2)
			if first == nil || !first.Full || first.Count != 1 || first.LevelCount != 1 || first.Levels[0].Price != "101" {
				t.Fatal("first new-period whale would be lost during browser recovery", first)
			}
			second := s.Apply("BTC", []interface{}{trade(boundary+3, "next", "102", "4", "A")}, boundary+3)
			if second == nil || second.Full || second.Count != 2 {
				t.Fatal("ordinary incremental streaming did not resume", second)
			}
		})
	}
}
