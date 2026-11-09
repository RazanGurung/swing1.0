package candlecache

import (
	"context"
	"sync"
	"time"

	"hyperliquid-go/internal/infrastructure/infogovernor"
)

type tailRepairFlight struct {
	mu       sync.Mutex
	visible  bool
	finished bool
	from     int64
	cancel   context.CancelFunc
	done     chan struct{}
}

type repairStatus uint8

const (
	repairCurrent repairStatus = iota
	repairSatisfied
	repairChanged
)

// repairCheckpoint ties queued work to its original goal and gap generation.
// It is checked again after local admission and HTTP-slot acquisition, before
// any upstream attempt. Replanning releases and refunds the old reservation so
// an expanded range is charged at its own weight and still respects chunk caps.
type repairCheckpoint struct {
	flight        *tailRepairFlight
	series        *series
	from, through int64
	generation    uint64
}

func (r *repairCheckpoint) check(now int64) repairStatus {
	r.flight.mu.Lock()
	from := r.flight.from
	r.flight.mu.Unlock()
	r.series.mu.RLock()
	defer r.series.mu.RUnlock()
	ser := r.series
	if from < r.from || ser.gapGen != r.generation {
		return repairChanged
	}
	if ser.coverageStartMs > 0 && ser.coverageStartMs <= r.from &&
		ser.unverifiedGapFromMs == 0 && ser.verifiedFromMs > 0 && ser.verifiedFromMs <= r.from &&
		ser.verifiedThroughMs >= r.through && restTailVerified(ser.intervalMs, ser.verifiedThroughMs, now) {
		return repairSatisfied
	}
	return repairCurrent
}

// repairOnDemand shares one tail repair per series. Range demands accumulate
// even at the same priority; a visible request can promote queued hydration.
// Depth warming may coexist with a targeted verification of cached history.
func (s *Store) repairOnDemand(coin, interval string, fromMs int64) {
	s.repairWithContext(s.lifecycleCtx, coin, interval, fromMs)
}

func (s *Store) repairWithContext(parent context.Context, coin, interval string, fromMs int64) {
	if coin == "" || interval == "" || fromMs <= 0 || parent.Err() != nil {
		return
	}
	key := seriesKey(coin, interval)
	visible := infogovernor.LaneFromContext(parent, infogovernor.Enrichment) == infogovernor.VisibleChart
	flightCtx, cancel := context.WithCancel(parent)
	mine := &tailRepairFlight{visible: visible, from: fromMs, cancel: cancel, done: make(chan struct{})}
	if value, loaded := s.tailRepairs.LoadOrStore(key, mine); loaded {
		cancel()
		flight := value.(*tailRepairFlight)
		flight.mu.Lock()
		finished := flight.finished
		flight.from = min(fromMs, flight.from)
		promote := visible && !flight.visible
		if promote {
			flight.visible = true
			flight.cancel()
		}
		flight.mu.Unlock()
		if promote || finished {
			select {
			case <-flight.done:
				flight.mu.Lock()
				fromMs = flight.from
				flight.mu.Unlock()
				s.repairWithContext(parent, coin, interval, fromMs)
			case <-parent.Done():
			}
		}
		return
	}
	defer func() {
		cancel()
		mine.mu.Lock()
		mine.finished = true
		s.tailRepairs.Delete(key)
		close(mine.done)
		mine.mu.Unlock()
	}()
	if s.beginWarm(key, 0) {
		defer s.finishWarm(coin, interval, key, true)
	} else {
		s.warmMu.Lock()
		flight := s.warming[key]
		depthWarm := flight != nil && flight.startedMs > 0
		s.warmMu.Unlock()
		if !depthWarm {
			return
		}
	}
	ser := s.getSeries(coin, interval)
	if ser == nil {
		return
	}
	goal := time.Now().UnixMilli()
	for flightCtx.Err() == nil {
		mine.mu.Lock()
		from := mine.from
		mine.mu.Unlock()
		ser.mu.RLock()
		generation := ser.gapGen
		if gap := ser.unverifiedGapFromMs; gap > 0 {
			from = min(from, gap)
		}
		ser.mu.RUnlock()
		if from >= goal {
			return
		}
		checkpoint := &repairCheckpoint{flight: mine, series: ser, from: from, through: goal, generation: generation}
		status := checkpoint.check(time.Now().UnixMilli())
		if status == repairCurrent {
			result, err := s.fetchRange(flightCtx, FetchPlan{Coin: coin, Interval: interval, FromMs: from, ThroughMs: goal, Live: true, Lane: infogovernor.LaneFromContext(parent, infogovernor.Enrichment), repair: checkpoint})
			if err != nil {
				logFetchErr("hydrate repair", coin, interval, err)
				return
			}
			status = result.repairStatus
			if status == repairCurrent {
				s.applyVerifiedRange(ser, result.Candles, from, result.ThroughMs, generation, false)
			}
		}
		if status == repairChanged {
			continue
		}
		ser.mu.RLock()
		changedGap := ser.gapGen != generation
		ser.mu.RUnlock()
		mine.mu.Lock()
		finished := mine.from >= from && !changedGap
		if finished {
			// Publish completion before releasing ownership, so a caller that
			// already loaded this flight waits and retries instead of losing work.
			mine.finished = true
		}
		mine.mu.Unlock()
		if finished {
			return
		}
	}
}
