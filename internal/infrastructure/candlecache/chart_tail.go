package candlecache

import (
	"hyperliquid-go/internal/chartrequirements"
	"time"
)

// tailStart is shared by resident preload, dependency repair and chart reads.
// A proof and the last traded row can diverge on sparse/closed markets; overlap
// both plus the previous bucket, and never step past an unresolved seam.
type tailState struct {
	intervalMs, coverage, verified, lastOpen, gap int64
}

func tailStart(state tailState, now, lowerBound int64) int64 {
	from := int64(0)
	for _, candidate := range []int64{state.gap, state.verified - state.intervalMs, state.lastOpen - state.intervalMs} {
		if candidate > 0 && (from == 0 || candidate < from) {
			from = candidate
		}
	}
	if from == 0 {
		return 0
	}
	from = min(from, now/state.intervalMs*state.intervalMs-state.intervalMs)
	return max(from, state.coverage, lowerBound)
}

// Caller holds the series read lock. This method only plans; I/O and generation
// ownership remain with the caller's fetch/merge transaction.
func (ser *series) tailStartLocked(now, lowerBound int64) int64 {
	last := int64(0)
	if len(ser.candles) > 0 {
		last = ser.candles[len(ser.candles)-1].OpenMs
	}
	return tailStart(tailState{ser.intervalMs, ser.coverageStartMs, ser.verifiedThroughMs, last, ser.unverifiedGapFromMs}, now, lowerBound)
}

// ChartTailFresh is a metadata-only preflight. Avoid copying/enriching an
// expired resident chart when the HTTP boundary must validate its tail first.
func (s *Store) ChartTailFresh(body map[string]interface{}) bool {
	coin, interval, _, end, ok := parseSnapshotReq(body)
	if !ok {
		return false
	}
	ser := s.getSeries(coin, interval)
	if ser == nil {
		return false
	}
	now := time.Now().UnixMilli()
	if end < now-degradedLiveFreshMs {
		return true
	}
	ser.mu.RLock()
	fresh := ser.verifiedThroughMs > 0 && now-ser.verifiedThroughMs <= degradedLiveFreshMs
	ser.mu.RUnlock()
	return fresh
}

// ChartTailRequest plans a suffix-only REST validation when the complete
// requested display depth is resident. The merge closure owns the generation
// captured BEFORE I/O, so a new WS gap cannot be cleared by an older response.
// Callers must re-read the original request after merging; a suffix alone is
// never a valid substitute for the requested chart history.
func (s *Store) ChartTailRequest(body map[string]interface{}) (map[string]interface{}, func([]Candle), bool) {
	if s == nil {
		return nil, nil, false
	}
	coin, interval, start, end, ok := parseSnapshotReq(body)
	if !ok {
		return nil, nil, false
	}
	ser := s.getSeries(coin, interval)
	if ser == nil {
		return nil, nil, false
	}
	now := time.Now().UnixMilli()
	ser.mu.RLock()
	capCovered := len(ser.candles) >= chartrequirements.UpstreamCandleCap &&
		ser.coverageStartMs <= end-int64(chartrequirements.UpstreamCandleCap-1)*ser.intervalMs
	if ser.coverageStartMs == 0 || (ser.coverageStartMs > start && !capCovered) || len(ser.candles) == 0 || ser.verifiedThroughMs <= 0 || requestIsHistoricalOnly(ser.intervalMs, end, now) {
		ser.mu.RUnlock()
		return nil, nil, false
	}
	lowerBound := max(start, ser.coverageStartMs)
	// An explicit repair may extend the uncertain suffix to an earlier seam.
	state := tailState{ser.intervalMs, ser.coverageStartMs, ser.verifiedThroughMs, ser.candles[len(ser.candles)-1].OpenMs, ser.unverifiedGapFromMs}
	if repair := int64(numericToFloat64(body["repairFromTime"])); repair > 0 && (state.gap == 0 || repair < state.gap) {
		state.gap = repair
	}
	from := tailStart(state, now, lowerBound)
	gen := ser.gapGen
	ser.mu.RUnlock()
	// Keep suffix validation to one uncapped exchange read. Larger repairs use
	// the ordinary full-request path rather than risk returning a truncated seam.
	if from >= end || end/ser.intervalMs-from/ser.intervalMs+1 >= chartrequirements.UpstreamCandleCap {
		return nil, nil, false
	}
	inner := make(map[string]interface{})
	for k, v := range body["req"].(map[string]interface{}) {
		inner[k] = v
	}
	inner["startTime"] = from
	request := map[string]interface{}{"type": "candleSnapshot", "req": inner}
	merge := func(rows []Candle) { s.applyFetchedRange(ser, rows, from, end, gen) }
	return request, merge, true
}
