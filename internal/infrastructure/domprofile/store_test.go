package domprofile

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing"
)

const start int64 = 1700000000000

func trade(t int64, tid, price, size, side string) interface{} {
	return map[string]interface{}{"coin": "BTC", "time": t, "tid": tid, "px": price, "sz": size, "side": side}
}
func live(t *testing.T) *Store {
	t.Helper()
	s, err := New(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	if err = s.SetDesired([]string{"BTC"}, start); err != nil {
		t.Fatal(err)
	}
	s.SetConnected(true, start)
	s.MarkReady("BTC", start)
	return s
}
func read(t *testing.T, s *Store) Snapshot {
	t.Helper()
	p, err := s.Snapshot("BTC", start+10000)
	if err != nil {
		t.Fatal(err)
	}
	return p
}
func TestIdentityReplayAndDistinctTimestamp(t *testing.T) {
	s := live(t)
	batch := []interface{}{trade(start+1, "7", "100.00", "2", "B"), trade(start+2, "7", "100", "3", "A")}
	delta := s.Apply("BTC", batch, start+5)
	if delta == nil || delta.Full || len(delta.Levels) != 1 || delta.Buy != 2 || delta.Sell != 3 || delta.Count != 2 {
		t.Fatalf("delta %#v", delta)
	}
	if s.Apply("BTC", batch, start+6) != nil {
		t.Fatal("replay changed profile")
	}
	if p := read(t, s); p.Count != 2 || p.LevelCount != 1 || p.Levels[0].Last != start+2 {
		t.Fatal(p)
	}
}
func TestInvalidCannotPoisonIdentityOrTotals(t *testing.T) {
	s := live(t)
	for _, value := range []interface{}{trade(start+1, "7", "NaN", "1", "B"), trade(start+1, "7", "100", "+Inf", "B"), trade(start+1, "7", "100", "-1", "B"), trade(start+1, "7", "100", "1", "?"), trade(start+5000, "7", "100", "1", "B"), trade(start-1, "7", "100", "1", "B")} {
		s.Apply("BTC", []interface{}{value}, start+1)
	}
	s.Apply("BTC", []interface{}{trade(start+1, "7", "100", "1", "B")}, start+1)
	if p := read(t, s); p.Count != 1 || p.Buy != 1 {
		t.Fatal(p)
	}
}
func TestFallbackMultiplicityAndReplay(t *testing.T) {
	s := live(t)
	batch := []interface{}{trade(start+1, "", "100", "1", "B"), trade(start+1, "", "100", "1", "B")}
	s.Apply("BTC", batch, start+1)
	s.Apply("BTC", batch, start+1)
	if p := read(t, s); p.Count != 2 {
		t.Fatal(p)
	}
}
func TestPersistRestoreReplayAndQuietCoverage(t *testing.T) {
	s := live(t)
	batch := []interface{}{trade(start+1, "7", "100", "2", "B")}
	s.Apply("BTC", batch, start+1)
	s.Touch(start + 100)
	if err := s.Save(start + 100); err != nil {
		t.Fatal(err)
	}
	restored, err := New(s.dir)
	if err != nil {
		t.Fatal(err)
	}
	if len(restored.Desired()) != 1 {
		t.Fatal("collector intent lost")
	}
	if err = restored.SetDesired(restored.Desired(), start+200); err != nil {
		t.Fatal(err)
	}
	restored.SetConnected(true, start+200)
	restored.MarkReady("BTC", start+201)
	restored.Apply("BTC", batch, start+202)
	p := read(t, restored)
	if p.Count != 1 || p.Buy != 2 || len(p.Gaps) != 1 || p.Gaps[0].From != start+100 {
		t.Fatal(p)
	}
	restored.Touch(start + 300)
	if p = read(t, restored); p.Covered != start+300 || len(p.Gaps) != 1 {
		t.Fatal("quiet feed treated as gap", p)
	}
}
func TestMoreThan2000LevelsAndCoinPauseResume(t *testing.T) {
	s := live(t)
	batch := []interface{}{}
	for i := 0; i < 2100; i++ {
		batch = append(batch, trade(start+int64(i)+1, fmt.Sprint(i), fmt.Sprint(100+i), "1", "B"))
	}
	s.Apply("BTC", batch, start+3000)
	if err := s.SetDesired([]string{"ETH"}, start+4000); err != nil {
		t.Fatal(err)
	}
	if err := s.Save(start + 4001); err != nil {
		t.Fatal(err)
	}
	if s.loaded["BTC"] != nil {
		t.Fatal("paused data not unloaded")
	}
	p := read(t, s)
	if p.LevelCount != 2100 || p.Buy != 2100 || p.Status != "PAUSED" {
		t.Fatal(p)
	}
	if err := s.SetDesired([]string{"BTC"}, start+5000); err != nil {
		t.Fatal(err)
	}
	// Same physical subscription can still be ACKed by another client.
	p = read(t, s)
	if p.Status != "GAPS" || len(p.Gaps) != 1 || p.LevelCount != 2100 {
		t.Fatal(p)
	}
}
func TestDisconnectRetainsVolumeAndFlagsResume(t *testing.T) {
	s := live(t)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+1)
	s.SetConnected(false, start+100)
	s.Apply("BTC", []interface{}{trade(start+110, "2", "100", "5", "B")}, start+110)
	if p := read(t, s); p.Buy != 1 || p.Status != "OFFLINE" {
		t.Fatal(p)
	}
	s.SetConnected(true, start+200)
	s.MarkReady("BTC", start+201)
	if p := read(t, s); p.Status != "GAPS" || len(p.Gaps) != 1 {
		t.Fatal(p)
	}
}
func TestCapacityPreservesLevelsAndReplayHorizon(t *testing.T) {
	s := live(t)
	s.levelLimit = 1
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B"), trade(start+2, "2", "101", "2", "A")}, start+2)
	if p := read(t, s); p.Status != "CAPACITY" || p.Count != 1 || p.LevelCount != 1 {
		t.Fatal(p)
	}
	s = live(t)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+1)
	s.Apply("BTC", []interface{}{trade(start+ReplayWindowMs+10, "2", "100", "1", "B")}, start+ReplayWindowMs+10)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+ReplayWindowMs+11)
	if p := read(t, s); p.Count != 2 || p.Status != "GAPS" {
		t.Fatal(p)
	}
}
func TestResetArchivesAndNewGenerationRejectsOldStart(t *testing.T) {
	s := live(t)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+1)
	old := read(t, s)
	if _, err := s.Reset("BTC", "wrong", start+50); !errors.Is(err, ErrConflict) {
		t.Fatal(err)
	}
	p, err := s.Reset("BTC", old.ID, start+50)
	if err != nil {
		t.Fatal(err)
	}
	if p.Generation != 2 || p.ID == old.ID || p.Count != 0 {
		t.Fatal(p)
	}
	archived, err := readDisk(filepath.Join(s.dir, "archive", old.ID+".json.gz"))
	if err != nil || archived.Meta.Count != 1 {
		t.Fatal(err, archived)
	}
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+51)
	if p = read(t, s); p.Count != 0 {
		t.Fatal("pre-reset replay inserted", p)
	}
}
func TestAtomicWriteFailureDoesNotReplaceGoodCheckpoint(t *testing.T) {
	s := live(t)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+1)
	if err := s.Save(start + 2); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(filepath.Join(s.dir, fileKey("BTC")+".json.gz"))
	if err != nil {
		t.Fatal(err)
	}
	s.Apply("BTC", []interface{}{trade(start+3, "2", "100", "1", "A")}, start+3)
	s.diskLimit = 1
	if err = s.Save(start + 4); !errors.Is(err, ErrCapacity) {
		t.Fatal(err)
	}
	after, _ := os.ReadFile(filepath.Join(s.dir, fileKey("BTC")+".json.gz"))
	if string(before) != string(after) {
		t.Fatal("good checkpoint overwritten")
	}
	if p := read(t, s); p.Count != 2 || p.Status != "CAPACITY" {
		t.Fatal(p)
	}
}
func TestRejectTraversalProfileIDOnRestore(t *testing.T) {
	s := live(t)
	d := diskCopy(s.loaded["BTC"], start)
	d.Meta.ID = "../../escape"
	data, _ := encode(d)
	if err := atomicFile(filepath.Join(s.dir, fileKey("BTC")+".json.gz"), data); err != nil {
		t.Fatal(err)
	}
	if _, err := New(s.dir); err == nil {
		t.Fatal("unsafe archived ID accepted")
	}
}
func TestConcurrentSnapshotCheckpointAndIngress(t *testing.T) {
	s := live(t)
	var wg sync.WaitGroup
	for worker := 0; worker < 3; worker++ {
		wg.Go(func() {
			for i := 1; i <= 50; i++ {
				s.Apply("BTC", []interface{}{trade(start+int64(i), fmt.Sprint(i), "100", "1", "B")}, start+100)
				_, _ = s.Snapshot("BTC", start+100)
			}
		})
	}
	wg.Go(func() {
		for i := 0; i < 5; i++ {
			_ = s.Save(start + 100)
		}
	})
	wg.Wait()
	if p := read(t, s); p.Count != 50 || p.Buy != 50 {
		t.Fatal(p)
	}
	flush := s.Start(context.Background())
	if err := flush(); err != nil {
		t.Fatal(err)
	}
}
func TestConditionalSnapshotCarriesCoverageWithoutLevels(t *testing.T) {
	s := live(t)
	s.Apply("BTC", []interface{}{trade(start+1, "1", "100", "1", "B")}, start+1)
	p := read(t, s)
	s.Touch(start + 200)
	fresh, err := s.SnapshotSince("BTC", p.ID, p.Revision, start+200)
	if err != nil || fresh.Full || len(fresh.Levels) != 0 || fresh.Covered != start+200 {
		t.Fatal(err, fresh)
	}
}

func TestCheckpointFootprintAtLevelLimit(t *testing.T) {
	e := newEntry("BTC", 1, start)
	for i := 0; i < MaxLevels; i++ {
		price := fmt.Sprint(10000 + i)
		e.levels[price] = Level{Price: price, Buy: 1, Sell: 1, Count: 2, Last: start + 100}
	}
	for i := 0; i < MaxSeen; i++ {
		e.seen[fmt.Sprintf("%d:BTC:%d", start+100, i)] = start + 100
	}
	e.meta.Buy = MaxLevels
	e.meta.Sell = MaxLevels
	e.meta.Count = 2 * MaxLevels
	e.meta.LevelCount = MaxLevels
	d := diskCopy(e, start+100)
	data, err := encode(d)
	if err != nil || int64(len(data)) > MaxFileBytes {
		t.Fatal(err, len(data))
	}
	t.Logf("50000 exact prices + 12000 replay IDs: %d compressed checkpoint bytes", len(data))
}
