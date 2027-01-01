package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/infrastructure/candlecache"
	"hyperliquid-go/internal/infrastructure/exchange"
	"hyperliquid-go/pkg/utils"
)

const (
	maxCVDScanCoins = 40
	cvdScanInterval = "1h"
	cvdLookbackDays = 90.0
)

type cvdScanMemoEntry struct {
	hourBucket    int64
	payloadDigest [32]byte
	barTime       int64
	value         float64
	ok            bool
	method        string
	coverage      float64
	closedCandles []candlecache.Candle
}

var (
	cvdScanMemoMu sync.Mutex
	cvdScanMemo   = make(map[string]cvdScanMemoEntry, 64)
)

type cvdScanReading struct {
	Coin               string                        `json:"coin"`
	BarTime            int64                         `json:"barTime"`
	Value              float64                       `json:"value"`
	Finalized          bool                          `json:"finalized"`
	VerifiedThroughMs  int64                         `json:"verifiedThroughMs"`
	SourceRevision     uint64                        `json:"sourceRevision"`
	DeltaMethod        string                        `json:"deltaMethod"`
	EnrichmentCoverage float64                       `json:"enrichmentCoverage"`
	WeeklyCVD          *candlecache.WeeklyCVDReading `json:"weeklyCvd,omitempty"`
	ResultID           string                        `json:"resultId,omitempty"`
	ComputedAtMs       int64                         `json:"computedAtMs,omitempty"`
}

// cvdScanHandler is a compact backend-owned scanner read model. The browser
// sends only its monitored coin set and receives confirmed oscillator values;
// candle cache reads, upstream healing, CVD enrichment and oscillator math all
// stay on the server.
func cvdScanHandler(c *gin.Context) {
	var req struct {
		Coins []string `json:"coins"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	coins := normalizeCVDScanCoins(req.Coins)
	if len(coins) == 0 {
		c.JSON(http.StatusOK, gin.H{"readings": []cvdScanReading{}, "asOf": time.Now().UnixMilli()})
		return
	}
	if len(coins) > maxCVDScanCoins {
		c.JSON(http.StatusBadRequest, gin.H{"error": "too many scan coins"})
		return
	}

	ctx, cancel := context.WithTimeout(c.Request.Context(), 25*time.Second)
	defer cancel()
	now := time.Now()
	hourBucket := now.Truncate(time.Hour).UnixMilli()
	readings := make([]cvdScanReading, 0, len(coins))
	errors := 0
	for _, coin := range coins {
		// Capture ordering before any dependency reads. An older overlapping
		// scan must not acquire a newer timestamp merely by finishing later.
		computedAtMs := time.Now().UnixMilli()
		var proof candlecache.CandleProvenance
		entry, source, err := loadAndComputeCVDScanEntry(ctx, coin, now, hourBucket, &proof)
		if err != nil {
			errors++
			cvdScanSeriesTotal.WithLabelValues("error").Inc()
			continue
		}
		if !entry.ok {
			cvdScanSeriesTotal.WithLabelValues("not_ready").Inc()
			continue
		}
		cvdScanSeriesTotal.WithLabelValues(source).Inc()
		closedAt := entry.barTime*1000 + int64(time.Hour/time.Millisecond)
		finalized := proof.VerifiedThroughMs >= closedAt && proof.VerifiedFromMs > 0 && proof.VerifiedFromMs <= entry.barTime*1000 && proof.GapFromMs == 0
		var weeklyPtr *candlecache.WeeklyCVDReading
		// The oscillator is a closed 1h reading. Keep its weekly companion on
		// the same boundary so a partially formed hour cannot be frozen in the
		// browser's finalized-bar cache. Derived repairs remain versioned.
		if finalized && weeklyCVDHistoryCovered(proof, now) {
			if weekly, okWeekly := candlecache.ComputeWeeklyCVD(entry.closedCandles, now); okWeekly {
				weeklyPtr = &weekly
			}
		}
		reading := cvdScanReading{Coin: coin, BarTime: entry.barTime, Value: entry.value, Finalized: finalized,
			VerifiedThroughMs: proof.VerifiedThroughMs, SourceRevision: proof.Revision, DeltaMethod: entry.method, EnrichmentCoverage: entry.coverage,
			WeeklyCVD: weeklyPtr}
		// The 1h series revision does not version its independently repaired
		// 5m/30m enrichment. Identify the complete published result as well.
		reading.ResultID = cvdScanResultID(reading)
		reading.ComputedAtMs = computedAtMs
		readings = append(readings, reading)
	}
	c.JSON(http.StatusOK, gin.H{
		"readings":  readings,
		"asOf":      now.UnixMilli(),
		"requested": len(coins),
		"errors":    errors,
	})
}

func cvdScanResultID(reading cvdScanReading) string {
	reading.ResultID = ""
	reading.ComputedAtMs = 0
	payload, err := json.Marshal(reading)
	if err != nil {
		return ""
	}
	hash := sha256.Sum256(payload)
	return hex.EncodeToString(hash[:])
}

func weeklyCVDHistoryCovered(proof candlecache.CandleProvenance, now time.Time) bool {
	prevWeekStartMs := candlecache.MondayUtcWeekStart(now).AddDate(0, 0, -7).UnixMilli()
	// The store's verifiedFromMs describes its latest REST suffix check, while
	// coverageStartMs and gapFromMs describe the full retained history.
	return proof.CoverageStartMs > 0 && proof.CoverageStartMs <= prevWeekStartMs && proof.GapFromMs == 0
}

func normalizeCVDScanCoins(input []string) []string {
	seen := make(map[string]struct{}, len(input))
	out := make([]string, 0, len(input))
	for _, coin := range input {
		coin = strings.TrimSpace(coin)
		if coin == "" || len(coin) > 64 {
			continue
		}
		if _, ok := seen[coin]; ok {
			continue
		}
		seen[coin] = struct{}{}
		out = append(out, coin)
	}
	return out
}

func loadCVDScanPayload(ctx context.Context, coin string, now time.Time, proofOut ...*candlecache.CandleProvenance) ([]byte, string, error) {
	endMs := now.UnixMilli()
	// One extra day gives the rolling windows a clean boundary sample while
	// remaining far smaller than the old generic 165-day chart hydration.
	startMs := endMs - int64((cvdLookbackDays+1)*24*float64(time.Hour/time.Millisecond))
	innerReq := map[string]interface{}{
		"coin":      coin,
		"interval":  cvdScanInterval,
		"startTime": startMs,
		"endTime":   endMs,
	}
	if dex := utils.GetDexName(coin); dex != "" {
		innerReq["dex"] = dex
	}
	body := map[string]interface{}{"type": "candleSnapshot", "req": innerReq}
	var respBody []byte
	var fromStore, canceled bool
	var status int
	var upstreamBody string
	var err error
	if runtime.candleStore != nil {
		var proof candlecache.CandleProvenance
		respBody, proof, fromStore = runtime.candleStore.ServeClosedInfoRequest(body)
		if fromStore {
			setCandleProof(proofOut, proof)
		}
	}
	if !fromStore {
		respBody, fromStore, canceled, status, upstreamBody, err = passthroughCandleSnapshot(ctx, exchange.MainnetAPIURL, chartPrefetchSem, body, proofOut...)
	}
	if canceled {
		return nil, "", ctx.Err()
	}
	if err != nil {
		if status > 0 {
			return nil, "", &cvdUpstreamError{status: status, body: upstreamBody}
		}
		return nil, "", err
	}
	// A passthrough response is folded into the store by the shared helper.
	// Read it back once so server-computed cvdDelta enrichment is used when its
	// source series are ready; otherwise the raw response remains a safe fallback.
	if !fromStore && runtime.candleStore != nil {
		if enriched, proof, ok := runtime.candleStore.ServeVerifiedInfoRequest(body); ok {
			setCandleProof(proofOut, proof)
			respBody = enriched
			fromStore = true
		}
	}
	if fromStore {
		// A connected stream does not prove the prior 1h bar's final revision.
		// Queue a bounded suffix check once per boundary, then retain a
		// provisional reading until the next compact scan sees the proof.
		if len(proofOut) > 0 && proofOut[0] != nil && runtime.candleStore != nil {
			proof := proofOut[0]
			boundary := now.Truncate(time.Hour).UnixMilli()
			if proof.VerifiedThroughMs < boundary || proof.VerifiedFromMs == 0 {
				runtime.candleStore.HydrateProvenanceInfoRequest(body)
			}
		}
		return respBody, "store", nil
	}
	return respBody, "passthrough", nil
}

func loadAndComputeCVDScanEntry(ctx context.Context, coin string, now time.Time, hourBucket int64, proofOut ...*candlecache.CandleProvenance) (cvdScanMemoEntry, string, error) {
	respBody, source, err := loadCVDScanPayload(ctx, coin, now, proofOut...)
	if err != nil {
		return cvdScanMemoEntry{}, "", err
	}
	digest := sha256.Sum256(respBody)
	if source == "store" {
		cvdScanMemoMu.Lock()
		cached, hit := cvdScanMemo[coin]
		cvdScanMemoMu.Unlock()
		if hit && cached.hourBucket == hourBucket && cached.payloadDigest == digest {
			return cached, source, nil
		}
	}
	var candles []candlecache.Candle
	if err := json.Unmarshal(respBody, &candles); err != nil {
		return cvdScanMemoEntry{}, "", err
	}
	barTime, value, ok := candlecache.LatestClosedCVDOscillator(candles, cvdScanInterval, cvdLookbackDays, now)
	if !ok {
		return cvdScanMemoEntry{hourBucket: hourBucket, payloadDigest: digest, ok: false}, source, nil
	}
	enriched := 0
	closedCandles := make([]candlecache.Candle, 0, len(candles))
	hourMs := int64(time.Hour / time.Millisecond)
	for _, row := range candles {
		if row.CvdDelta != nil {
			enriched++
		}
		if row.OpenMs+hourMs <= hourBucket {
			closedCandles = append(closedCandles, row)
		}
	}
	method := "directional-ohlcv"
	coverage := 0.0
	if len(candles) > 0 {
		coverage = float64(enriched) / float64(len(candles))
	}
	if enriched > 0 {
		method = "composite-ohlcv"
	}
	entry := cvdScanMemoEntry{
		hourBucket:    hourBucket,
		payloadDigest: digest,
		barTime:       barTime,
		value:         value,
		ok:            true,
		method:        method,
		coverage:      coverage,
		closedCandles: closedCandles,
	}
	if source == "store" {
		cvdScanMemoMu.Lock()
		if len(cvdScanMemo) >= 256 {
			for k := range cvdScanMemo {
				delete(cvdScanMemo, k)
				break
			}
		}
		cvdScanMemo[coin] = entry
		cvdScanMemoMu.Unlock()
	}
	return entry, source, nil
}

type cvdUpstreamError struct {
	status int
	body   string
}

func (e *cvdUpstreamError) Error() string {
	if e.body == "" {
		return http.StatusText(e.status)
	}
	return http.StatusText(e.status) + ": " + e.body
}
