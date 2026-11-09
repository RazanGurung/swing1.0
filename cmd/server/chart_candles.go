package main

// Chart candle serve lanes: interactive passthrough, hydrate, bound chart-candle handler.

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/chartrequirements"
	"hyperliquid-go/internal/infrastructure/candlecache"
	"hyperliquid-go/internal/infrastructure/exchange"
	"hyperliquid-go/internal/infrastructure/hlratelimit"
	"hyperliquid-go/internal/infrastructure/infogovernor"
	"io"
	"log"
	"math"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"
)

// candlePassthroughSem bounds concurrent interactive candleSnapshot
// passthroughs to Hyperliquid. Client-side concurrency gates (the frontend's
// own background-fetch cap and scanner batching) each cap
// their own source independently and don't coordinate with each other or with
// candlecache's fetchSem/weight budget (background *store* paths only, by
// design — interactive must never be delayed by them) — so an ordinary click
// plus its own adjacent-timeframe prefetches and concurrent scanners can
// still stack into enough simultaneous real HTTP calls to trip Hyperliquid's
// burst limit even though no single source is misbehaving. Sized well above
// fetchSem's hard 1 (background) so the common single-click case is never
// queued; only a genuine pile-up waits, and briefly (each upstream call is
// ~150-600ms).
var candlePassthroughSem = make(chan struct{}, 4)

// chartPrefetchSem is intentionally separate from the visible chart lane.
// Adjacent-timeframe and scanner preparation can make progress, but can never
// occupy one of the four slots reserved for a chart the user is viewing.
var chartPrefetchSem = make(chan struct{}, 1)

// jevCandleSem isolates Jev System One trade signal and pre-trade audit candle reads
// onto their own priority lane so discretionary signals never queue behind background
// prefetch sweeps or multi-minute warm coordinator passes.
var jevCandleSem = make(chan struct{}, 2)

// 499 is the conventional server-side classification for a client that closed
// an in-flight request. Go's net/http has no named constant for it, but keeping
// it distinct prevents intentional chart-switch aborts from polluting 5xx
// upstream-failure metrics.
const statusClientClosedRequest = 499

func canceledRequestStatus(err error) int {
	if err == context.Canceled {
		return statusClientClosedRequest
	}
	return http.StatusGatewayTimeout
}

// acquireCandlePassthroughSlot blocks until sem has a free slot or ctx is
// done, whichever comes first — so a superseded/aborted request (whose
// context is already canceled) gives up immediately instead of sitting in the
// queue behind traffic it no longer needs. Shared by candleSnapshot
// passthrough lanes and parameterized by their semaphore.
func acquireCandlePassthroughSlot(ctx context.Context, sem chan struct{}) bool {
	select {
	case sem <- struct{}{}:
		return true
	case <-ctx.Done():
		return false
	}
}

func releaseCandlePassthroughSlot(sem chan struct{}) {
	<-sem
}

// serveStoredChartCandles requires fresh live-tail proof before materialization.
func serveStoredChartCandles(body map[string]interface{}, visible ...bool) ([]byte, candlecache.CandleProvenance, bool) {
	if runtime.candleStore != nil {
		if !runtime.candleStore.ChartTailFresh(body) {
			return nil, candlecache.CandleProvenance{}, false
		}
		if served, proof, ok := runtime.candleStore.ServeChartInfoRequestForConsumer(body, len(visible) == 0 || visible[0]); ok {
			if len(served) <= 2 || bytes.Equal(bytes.TrimSpace(served), []byte("[]")) {
				return nil, candlecache.CandleProvenance{}, false
			}
			repairFrom := int64(numericRequestValue(body["repairFromTime"]))
			inner, _ := body["req"].(map[string]interface{})
			through := int64(numericRequestValue(inner["endTime"]))
			coverageFrom := proof.CoverageStartMs
			if coverageFrom == 0 {
				coverageFrom = proof.VerifiedFromMs
			}
			now := time.Now().UnixMilli()
			// For live-edge requests, resident cache must have a fresh tail so the chart loads full current candles
			// on first paint, without serving a stale preview that triggers a delayed history update.
			if through >= now-2*time.Minute.Milliseconds() && (proof.VerifiedThroughMs <= 0 || now-proof.VerifiedThroughMs > 2*time.Minute.Milliseconds()) {
				return nil, candlecache.CandleProvenance{}, false
			}
			if repairFrom == 0 || proof.GapFromMs == 0 && coverageFrom > 0 && coverageFrom <= repairFrom && proof.VerifiedThroughMs >= through {
				return served, proof, true
			}
		}
	}
	return nil, candlecache.CandleProvenance{}, false
}

type chartTailAttemptedKey struct{}

// passthroughCandleSnapshot serves a candleSnapshot body from the in-memory
// store when covered, else fetches it from Hyperliquid on the given
// semaphore-bounded lane — charging/penalizing the shared weight budget and
// folding the result back into the store exactly the same way regardless of
// caller.
//
// Return shape: servedFromStore=true means respBody is a free memory-store
// hit (ignore the rest). canceled=true means the request was aborted via ctx
// (499 for client cancellation, 504 for a deadline). Otherwise a non-nil err
// with status>0 is an upstream HTTP failure (upstreamBody carries the truncated raw
// response); status==0 covers request-setup/network/malformed-response
// errors, none of which have a meaningful upstream status to report.
func passthroughCandleSnapshot(ctx context.Context, apiURL string, sem chan struct{}, body map[string]interface{}, proofOut ...*candlecache.CandleProvenance) (respBody []byte, servedFromStore, canceled bool, status int, upstreamBody string, err error) {
	serveStore := func() ([]byte, bool) {
		served, proof, ok := serveStoredChartCandles(body, sem == candlePassthroughSem)
		if ok {
			setCandleProof(proofOut, proof)
			candleServeTotal.WithLabelValues("store").Inc()
		}
		return served, ok
	}
	if served, ok := serveStore(); ok {
		return served, true, false, 0, "", nil
	}

	lane := infogovernor.Background
	if sem == candlePassthroughSem {
		lane = infogovernor.VisibleChart
	} else if sem == jevCandleSem || sem == chartPrefetchSem {
		lane = infogovernor.Enrichment
	}
	ctx = infogovernor.WithLane(ctx, lane)
	ctx = hlratelimit.WithRTTTimeout(ctx, 25*time.Second)
	if !acquireCandlePassthroughSlot(ctx, sem) {
		return nil, false, true, canceledRequestStatus(ctx.Err()), "", ctx.Err()
	}
	var slotOnce sync.Once
	releaseSlot := func() { slotOnce.Do(func() { releaseCandlePassthroughSlot(sem) }) }
	defer releaseSlot()
	// A request ahead of us may have repaired this series while we queued.
	if served, ok := serveStore(); ok {
		return served, true, false, 0, "", nil
	}

	releaseLane, laneErr := infogovernor.Acquire(ctx, lane)
	if laneErr != nil {
		return nil, false, true, canceledRequestStatus(ctx.Err()), "", laneErr
	}
	var laneOnce sync.Once
	releaseGovernor := func() { laneOnce.Do(releaseLane) }
	defer releaseGovernor()

	fetchBody := body
	var mergeTail func([]candlecache.Candle)
	if attempted, _ := ctx.Value(chartTailAttemptedKey{}).(bool); !attempted && runtime.candleStore != nil {
		if tail, merge, ok := runtime.candleStore.ChartTailRequest(body); ok {
			fetchBody, mergeTail = tail, merge
		}
	}
	// Repair policy is local metadata, not part of the exchange request.
	bodyBytes, merr := json.Marshal(map[string]interface{}{"type": fetchBody["type"], "req": fetchBody["req"]})
	if merr != nil {
		return nil, false, false, 0, "", merr
	}
	req, rerr := http.NewRequestWithContext(ctx, "POST", apiURL+"/info", bytes.NewReader(bodyBytes))
	if rerr != nil {
		return nil, false, false, 0, "", rerr
	}
	req.Header.Set("Content-Type", "application/json")

	// Candle history uses the longer-timeout client; metadata/proxy paths keep
	// the short general client so one slow chart cannot monopolize short probes.
	// Charge only a request that acquired its send slots. Canceled queue
	// entries and serialization failures never consumed upstream weight.
	if ctx.Err() != nil {
		return nil, false, true, canceledRequestStatus(ctx.Err()), "", ctx.Err()
	}
	settleBudget := runtime.candleStore.ChargePassthrough(fetchBody)
	resp, derr := candleHTTPClient.Do(req)
	if derr != nil {
		if ctx.Err() != nil {
			return nil, false, true, canceledRequestStatus(ctx.Err()), "", ctx.Err()
		}
		// Self-heal after a hard timeout the same way as an upstream 5xx: kick
		// background warm so the browser's retry can hit the store.
		warmSeriesFromBody(body)
		candleServeTotal.WithLabelValues("passthrough_error").Inc()
		return nil, false, false, 0, "", derr
	}
	defer resp.Body.Close()

	respBytes, readErr := io.ReadAll(resp.Body)
	if readErr != nil {
		warmSeriesFromBody(body)
		candleServeTotal.WithLabelValues("passthrough_error").Inc()
		return nil, false, false, 0, "", fmt.Errorf("upstream body: %w", readErr)
	}
	trimmed := strings.TrimSpace(string(respBytes))

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		settleBudget(0)
		if resp.StatusCode == http.StatusTooManyRequests {
			// Surface HL rate-limiting (otherwise masked as a 502 to the client):
			// throttled so a burst doesn't flood the log.
			logUpstreamRateLimit("candleSnapshot")
			// Live correction: this is ground truth that the real per-IP allowance
			// is tighter than the budget's static perMin assumes right now, so make
			// background traffic yield extra room immediately instead of only
			// pacing off the configured average rate.
			if runtime.candleStore != nil {
				runtime.candleStore.PenalizeRateLimit()
			}
		}
		// Self-heal: even though this passthrough failed, start warming the series
		// in the background (budget-paced, so it waits out a 429 storm) so the
		// client's retry serves from the store instead of hitting the same wall.
		warmSeriesFromBody(body)
		candleServeTotal.WithLabelValues("passthrough_error").Inc()
		return nil, false, false, resp.StatusCode, truncateForLog(trimmed), fmt.Errorf("/info upstream HTTP %d", resp.StatusCode)
	}
	if trimmed == "" {
		return nil, false, false, 0, "", fmt.Errorf("empty upstream response")
	}
	if firstChar := trimmed[0]; firstChar != '{' && firstChar != '[' {
		return nil, false, false, 0, truncateForLog(trimmed), fmt.Errorf("non-json upstream response")
	}

	var verifiedRows []candlecache.Candle
	if err := json.Unmarshal(respBytes, &verifiedRows); err != nil {
		return nil, false, false, 0, "", fmt.Errorf("invalid candle array: %w", err)
	}
	settleBudget(len(verifiedRows))
	if mergeTail != nil {
		mergeTail(verifiedRows)
		if full, proof, ok := serveStoredChartCandles(body, sem == candlePassthroughSem); ok {
			setCandleProof(proofOut, proof)
			candleServeTotal.WithLabelValues("tail_revalidated").Inc()
			return full, false, false, 0, "", nil
		}
		// A concurrent gap, eviction or cap-sized response invalidated the plan.
		// Release both slots before the bounded fallback, and never expose a suffix
		// as if it were the full requested history.
		releaseGovernor()
		releaseSlot()
		return passthroughCandleSnapshot(context.WithValue(ctx, chartTailAttemptedKey{}, true), apiURL, sem, body, proofOut...)
	}
	inner, _ := body["req"].(map[string]interface{})
	proof := candlecache.CandleProvenance{VerifiedFromMs: int64(numericRequestValue(inner["startTime"])), VerifiedThroughMs: min(int64(numericRequestValue(inner["endTime"])), time.Now().UnixMilli()), FetchedAtMs: time.Now().UnixMilli(), ServerTimeMs: time.Now().UnixMilli()}
	if len(verifiedRows) >= chartrequirements.UpstreamCandleCap {
		first := verifiedRows[0].OpenMs
		for _, row := range verifiedRows {
			if row.OpenMs < first {
				first = row.OpenMs
			}
		}
		if first > proof.VerifiedFromMs {
			proof.VerifiedFromMs = first
			proof.TruncatedBeforeMs = first
		}
	}
	proof.CoverageStartMs = proof.VerifiedFromMs
	setCandleProof(proofOut, proof)
	if runtime.candleStore != nil {
		// Fold passthrough responses into the store so cold or degraded series
		// are repaired by the very requests they let through.
		runtime.candleStore.MergePassthroughCandles(body, verifiedRows)
		// Re-read the just-repaired range through the store before returning it.
		// That read attaches backend-computed cvdDelta values. Returning the raw
		// upstream body here made the first/default chart paint directional
		// fallback even when startup had already verified the 5m/30m sources;
		// only a later refetch could become enriched. If the merged range still
		// is not safely servable (for example a truncated/gapped response), keep
		// the honest raw passthrough and let the normal warm path finish repair.
		if enriched, storedProof, ok := serveStoredChartCandles(body, sem == candlePassthroughSem); ok {
			setCandleProof(proofOut, storedProof)
			respBytes = enriched
		}
	}
	// Warm the series in the background to its full lookback (and, for an
	// off-list coin, register it + wire the WS feed) so the next view serves
	// from memory instead of another passthrough. Never blocks this response.
	warmSeriesFromBody(body)
	candleServeTotal.WithLabelValues("passthrough").Inc()
	return respBytes, false, false, 0, "", nil
}

// writeCandleSnapshotResponse maps passthroughCandleSnapshot's result onto the
// gin response, identically for every caller (interactive, radar).
func writeCandleSnapshotResponse(c *gin.Context, respBody []byte, servedFromStore, canceled bool, status int, upstreamBody string, err error) {
	if servedFromStore {
		c.Header("X-PEZ-Candle-Store", "1")
		writeCandleData(c, respBody)
		return
	}
	if canceled {
		if status == 0 {
			status = http.StatusGatewayTimeout
		}
		c.JSON(status, gin.H{"error": "request canceled"})
		return
	}
	if err != nil {
		resp := gin.H{"error": err.Error()}
		if status != 0 {
			resp["status"] = status
		}
		if upstreamBody != "" {
			resp["body"] = upstreamBody
		}
		c.JSON(http.StatusBadGateway, resp)
		return
	}
	writeCandleData(c, respBody)
}

var candleCoinPattern = regexp.MustCompile(`^[A-Za-z0-9_@.:-]+$`)

// Validate both public candle boundaries before store scheduling or upstream I/O.
func validateChartCandleRequest(coin, interval string, start, end int64, dex string) error {
	if len(coin) == 0 || len(coin) > 128 || !candleCoinPattern.MatchString(coin) {
		return fmt.Errorf("invalid coin")
	}
	switch interval {
	case "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "8h", "12h", "1d", "3d", "1w", "1M":
	default:
		return fmt.Errorf("unsupported candle interval")
	}
	if start < 0 || end <= start || end > 9007199254740991 {
		return fmt.Errorf("invalid candle range")
	}
	if dex != "" {
		prefix, _, found := strings.Cut(coin, ":")
		if !found || !strings.EqualFold(prefix, dex) {
			return fmt.Errorf("dex does not match coin")
		}
	}
	return nil
}

func validateProxyCandleRequest(body map[string]interface{}) error {
	req, ok := body["req"].(map[string]interface{})
	if !ok {
		return fmt.Errorf("candle req is required")
	}
	coin, _ := req["coin"].(string)
	interval, _ := req["interval"].(string)
	dex, _ := req["dex"].(string)
	start, startOK := numberFromJSON(req["startTime"])
	end, endOK := numberFromJSON(req["endTime"])
	if !startOK || !endOK || math.IsNaN(start) || math.IsNaN(end) || math.IsInf(start, 0) || math.IsInf(end, 0) || start < 0 || end > 9007199254740991 || math.Trunc(start) != start || math.Trunc(end) != end {
		return fmt.Errorf("invalid candle range")
	}
	return validateChartCandleRequest(coin, interval, int64(start), int64(end), dex)
}

// chartCandleHandler is the backend-owned chart data boundary. Unlike the raw
// /api/hl compatibility proxy it accepts only candle reads and assigns them to
// a visible or prefetch lane before the request can touch Hyperliquid.
func chartCandleHandler(c *gin.Context) {
	var envelope struct {
		Coin               string `json:"coin"`
		Interval           string `json:"interval"`
		StartTime          int64  `json:"startTime"`
		EndTime            int64  `json:"endTime"`
		Dex                string `json:"dex"`
		Urgency            string `json:"urgency"`
		ForceAuthoritative bool   `json:"forceAuthoritative"`
		Authoritative      bool   `json:"authoritative"`
		RepairFromTime     int64  `json:"repairFromTime"`
	}
	if err := c.ShouldBindJSON(&envelope); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	urgency := strings.ToLower(strings.TrimSpace(envelope.Urgency))
	if urgency != "" && urgency != "visible" && urgency != "prefetch" && urgency != "hydrate" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "unsupported candle urgency"})
		return
	}
	if envelope.RepairFromTime != 0 && (envelope.RepairFromTime < envelope.StartTime || envelope.RepairFromTime >= envelope.EndTime || urgency == "hydrate") {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid candle repair range"})
		return
	}
	if strings.EqualFold(strings.TrimSpace(envelope.Urgency), "hydrate") {
		serveHydrateChartCandleRequest(c, envelope.Coin, envelope.Interval, envelope.StartTime, envelope.EndTime, envelope.Dex)
		return
	}
	sem := candlePassthroughSem
	if strings.EqualFold(strings.TrimSpace(envelope.Urgency), "prefetch") {
		sem = chartPrefetchSem
	}
	serveBoundChartCandleRequest(c, sem, envelope.Coin, envelope.Interval, envelope.StartTime, envelope.EndTime, envelope.Dex, envelope.ForceAuthoritative || envelope.Authoritative || envelope.RepairFromTime > 0, envelope.RepairFromTime)
}

// serveHydrateChartCandleRequest is a non-blocking, store-only probe for
// speculative browser hydration. A miss schedules the store's budgeted
// full/tail repair and returns 202; it never falls through to an interactive
// Hyperliquid passthrough. A user-visible request can therefore use its own
// lane without waiting behind watchlist preparation.
func serveHydrateChartCandleRequest(c *gin.Context, coin, interval string, startTime, endTime int64, dex string) {
	if err := validateChartCandleRequest(coin, interval, startTime, endTime, dex); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	innerReq := map[string]interface{}{
		"coin": coin, "interval": interval, "startTime": startTime, "endTime": endTime,
	}
	if dex != "" {
		innerReq["dex"] = dex
	}
	body := map[string]interface{}{"type": "candleSnapshot", "req": innerReq}
	if runtime.candleStore == nil {
		// PEZ_CANDLE_PRELOAD=0 intentionally removes the store. Report a clean
		// no-op instead of promising a 202 warm that can never happen; the user's
		// later visible request still owns the ordinary passthrough path.
		candleServeTotal.WithLabelValues("hydrate_unavailable").Inc()
		c.Status(http.StatusNoContent)
		return
	}
	payload, proof, ok := runtime.candleStore.HydrateProvenanceInfoRequest(body)
	if ok {
		candleServeTotal.WithLabelValues("hydrate_hit").Inc()
		writeCandleProvenance(c, proof)
		c.Header("X-PEZ-Candle-Store", "1")
		writeCandleData(c, payload)
		return
	}
	candleServeTotal.WithLabelValues("hydrate_pending").Inc()
	c.Header("Retry-After", "1")
	writeCandleProvenance(c, proof)
	reason := "tail verification pending"
	if proof.CoverageStartMs == 0 || proof.CoverageStartMs > startTime {
		reason = "history coverage pending"
	} else if proof.GapFromMs > 0 {
		reason = "history gap pending"
	}
	c.JSON(http.StatusAccepted, gin.H{"status": "warming", "reason": reason})
}

func serveBoundChartCandleRequest(c *gin.Context, sem chan struct{}, coin, interval string, startTime, endTime int64, dex string, authoritative bool, repairFromTime int64) {
	if err := validateChartCandleRequest(coin, interval, startTime, endTime, dex); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	innerReq := map[string]interface{}{
		"coin":      coin,
		"interval":  interval,
		"startTime": startTime,
		"endTime":   endTime,
	}
	if dex != "" {
		innerReq["dex"] = dex
	}
	if authoritative {
		innerReq["authoritative"] = true
		innerReq["forceAuthoritative"] = true
	}
	body := map[string]interface{}{"type": "candleSnapshot", "req": innerReq}
	if repairFromTime > 0 {
		body["repairFromTime"] = repairFromTime
	}
	if authoritative {
		body["authoritative"] = true
		body["forceAuthoritative"] = true
	}

	// Client abort still cancels. Wait may use this parent; HTTP RTT is 25s
	// after tokens are reserved. Do not fold Wait into a 30s Client-style
	// budget or limiter queue time becomes a 504.
	ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Minute)
	defer cancel()

	var proof candlecache.CandleProvenance
	respBody, servedFromStore, canceled, status, upstreamBody, err := passthroughCandleSnapshot(ctx, exchange.MainnetAPIURL, sem, body, &proof)
	if err == nil && !canceled {
		writeCandleProvenance(c, proof)
	}
	writeCandleSnapshotResponse(c, respBody, servedFromStore, canceled, status, upstreamBody, err)
}

// warmSeriesFromBody kicks a background, budget-paced WarmOnDemand for the
// candleSnapshot's (coin, interval). Single-flighted and idempotent, so it is
// safe on both the success and failure paths: a passthrough that 429'd still
// starts the series warming (the budget makes it wait out the storm), so the
// client's retry serves from memory instead of hitting the same wall.
func warmSeriesFromBody(body map[string]interface{}) {
	if runtime.candleStore == nil {
		return
	}
	req, ok := body["req"].(map[string]interface{})
	if !ok {
		return
	}
	coin, _ := req["coin"].(string)
	interval, _ := req["interval"].(string)
	if coin != "" && interval != "" {
		go runtime.candleStore.WarmOnDemand(coin, interval)
	}
}

var (
	rlLogMu   sync.Mutex
	rlLogAt   time.Time
	rlLogHits int
)

// logUpstreamRateLimit reports Hyperliquid 429s at most once per 5s, with a
// running count, so cold-start throttling is visible in the logs without a
// burst flooding them.
func logUpstreamRateLimit(reqType string) {
	upstreamRateLimitedTotal.WithLabelValues(reqType).Inc()
	rlLogMu.Lock()
	defer rlLogMu.Unlock()
	rlLogHits++
	if time.Since(rlLogAt) < 5*time.Second {
		return
	}
	log.Printf("proxyHL: Hyperliquid HTTP 429 (rate limited) x%d in last window (type=%s) — interactive passthrough returned an error; lower PEZ_CANDLE_PRELOAD_WEIGHT_PER_MIN if this persists past cold-start", rlLogHits, reqType)
	rlLogAt = time.Now()
	rlLogHits = 0
}

func truncateForLog(value string) string {
	if len(value) <= 160 {
		return value
	}
	return value[:160] + "..."
}

func numericRequestValue(value interface{}) float64 {
	switch v := value.(type) {
	case int64:
		return float64(v)
	case float64:
		return v
	case int:
		return float64(v)
	}
	return 0
}

func setCandleProof(outputs []*candlecache.CandleProvenance, proof candlecache.CandleProvenance) {
	for _, out := range outputs {
		if out != nil {
			*out = proof
		}
	}
}

func writeCandleProvenance(c *gin.Context, proof candlecache.CandleProvenance) {
	encoded, _ := json.Marshal(proof)
	c.Header("X-PEZ-Candle-Provenance", string(encoded))
	c.Header("X-PEZ-Candle-Verified-Through", fmt.Sprint(proof.VerifiedThroughMs))
	c.Header("X-PEZ-Candle-Max-Age", fmt.Sprint(candlecache.ScannerSourceMaxAgeMs))
	c.Header("X-PEZ-Candle-Live-Max-Age", fmt.Sprint(candlecache.ScannerLiveEstimateMaxAgeMs))
}
