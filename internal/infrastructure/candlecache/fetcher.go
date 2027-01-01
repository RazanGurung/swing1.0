package candlecache

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"hyperliquid-go/internal/infrastructure/hlratelimit"
	"hyperliquid-go/internal/infrastructure/infogovernor"
	"hyperliquid-go/pkg/utils"
)

var fetchRetryDelays = []time.Duration{2 * time.Second, 5 * time.Second, 15 * time.Second}

// FetchPlan describes one HTTP attempt. Live ranges refresh immediately before
// dispatch; fixed historical ranges retain their requested boundary.
type FetchPlan struct {
	Coin, Interval    string
	FromMs, ThroughMs int64
	Live              bool
	LimitMs           int64
	Lane              infogovernor.Lane
	repair            *repairCheckpoint
}

type FetchResult struct {
	Candles      []Candle
	ThroughMs    int64
	repairStatus repairStatus
}

type FetchAttempt func(context.Context, FetchPlan) (FetchResult, error)
type retryableFetchError struct{ error }

func (e retryableFetchError) Unwrap() error { return e.error }

func (p FetchPlan) throughAt(now int64) int64 {
	if !p.Live {
		return p.ThroughMs
	}
	if p.LimitMs > 0 {
		return min(now, p.LimitMs)
	}
	return now
}

// NewHTTPFetcher performs exactly one attempt. The store owns retry scheduling,
// so retry delays never hold budget admission, HTTP slots or governor capacity.
func NewHTTPFetcher(client *http.Client, apiURL string, onRateLimited func()) FetchAttempt {
	return func(ctx context.Context, plan FetchPlan) (FetchResult, error) {
		ctx = infogovernor.WithLane(ctx, plan.Lane)
		req := map[string]interface{}{"coin": plan.Coin, "interval": plan.Interval, "startTime": plan.FromMs}
		if dex := utils.GetDexName(plan.Coin); dex != "" {
			req["dex"] = dex
		}
		result := FetchResult{ThroughMs: plan.ThroughMs}
		makeBody := func() []byte {
			result.ThroughMs = plan.throughAt(time.Now().UnixMilli())
			req["endTime"] = result.ThroughMs
			body, _ := json.Marshal(map[string]interface{}{"type": "candleSnapshot", "req": req})
			return body
		}
		rows, rateLimited, retryable, err := postCandleSnapshot(ctx, client, apiURL, makeBody, plan.Live)
		if rateLimited && onRateLimited != nil {
			onRateLimited()
		}
		result.Candles = rows
		if err != nil && retryable {
			err = retryableFetchError{err}
		}
		return result, err
	}
}

func postCandleSnapshot(ctx context.Context, client *http.Client, apiURL string, makeBody func() []byte, live bool) ([]Candle, bool, bool, error) {
	lane := infogovernor.LaneFromContext(ctx, infogovernor.Background)
	ctx = infogovernor.WithLane(ctx, lane)
	ctx = hlratelimit.WithRTTTimeout(ctx, 25*time.Second)
	release, err := infogovernor.Acquire(ctx, lane)
	if err != nil {
		return nil, false, false, err
	}
	defer release()
	if live {
		ctx = hlratelimit.WithBeforeSend(ctx, func(req *http.Request) error {
			body := makeBody()
			req.Body = io.NopCloser(bytes.NewReader(body))
			req.ContentLength = int64(len(body))
			req.GetBody = func() (io.ReadCloser, error) { return io.NopCloser(bytes.NewReader(body)), nil }
			return nil
		})
	}
	httpReq, err := http.NewRequestWithContext(ctx, "POST", apiURL+"/info", bytes.NewReader(makeBody()))
	if err != nil {
		return nil, false, false, err
	}
	httpReq.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(httpReq)
	if err != nil {
		return nil, false, true, err
	}
	defer resp.Body.Close()
	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, false, true, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		rateLimited := resp.StatusCode == http.StatusTooManyRequests
		retryable := rateLimited || resp.StatusCode >= 500
		return nil, rateLimited, retryable, fmt.Errorf("candleSnapshot upstream HTTP %d: %s", resp.StatusCode, truncate(string(respBody)))
	}
	var candles []Candle
	if err := json.Unmarshal(respBody, &candles); err != nil {
		return nil, false, false, fmt.Errorf("candleSnapshot decode: %w", err)
	}
	return candles, false, false, nil
}

// FetchLiquidity pulls metaAndAssetCtxs for each dex and returns per-coin
// notional open interest (openInterest × markPx), used to pick which tickers
// deserve a warm candle cache.
type CoinLiquidity struct {
	Coin       string
	OINotional float64
}

func FetchLiquidity(ctx context.Context, client *http.Client, apiURL string, dexes []string) ([]CoinLiquidity, error) {
	var rows []CoinLiquidity
	var lastErr error
	for _, dex := range dexes {
		dexRows, err := fetchDexLiquidity(ctx, client, apiURL, dex)
		if err != nil {
			lastErr = err
			continue
		}
		rows = append(rows, dexRows...)
	}
	if len(rows) == 0 && lastErr != nil {
		return nil, lastErr
	}
	return rows, nil
}

func fetchDexLiquidity(ctx context.Context, client *http.Client, apiURL, dex string) ([]CoinLiquidity, error) {
	ctx = infogovernor.WithLane(ctx, infogovernor.Background)
	ctx = hlratelimit.WithRTTTimeout(ctx, 10*time.Second)
	release, err := infogovernor.Acquire(ctx, infogovernor.Background)
	if err != nil {
		return nil, err
	}
	defer release()
	body := map[string]interface{}{"type": "metaAndAssetCtxs"}
	if dex != "" {
		body["dex"] = dex
	}
	bodyBytes, _ := json.Marshal(body)
	httpReq, err := http.NewRequestWithContext(ctx, "POST", apiURL+"/info", bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, err
	}
	httpReq.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(httpReq)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("metaAndAssetCtxs dex=%q HTTP %d", dex, resp.StatusCode)
	}

	var payload []json.RawMessage
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil || len(payload) < 2 {
		return nil, fmt.Errorf("metaAndAssetCtxs dex=%q: malformed response", dex)
	}
	var meta struct {
		Universe []struct {
			Name       string `json:"name"`
			IsDelisted bool   `json:"isDelisted"`
		} `json:"universe"`
	}
	var ctxs []struct {
		OpenInterest string `json:"openInterest"`
		MarkPx       string `json:"markPx"`
	}
	if err := json.Unmarshal(payload[0], &meta); err != nil {
		return nil, err
	}
	if err := json.Unmarshal(payload[1], &ctxs); err != nil {
		return nil, err
	}

	rows := make([]CoinLiquidity, 0, len(meta.Universe))
	for i, u := range meta.Universe {
		if i >= len(ctxs) || u.Name == "" || u.IsDelisted {
			continue
		}
		oi := parseFloatDefault(ctxs[i].OpenInterest) * parseFloatDefault(ctxs[i].MarkPx)
		name := u.Name
		// Per-dex universes may return bare symbols; re-attach the dex prefix
		// so names match the dex-qualified keys used everywhere else.
		if dex != "" && !strings.Contains(name, ":") {
			name = dex + ":" + name
		}
		rows = append(rows, CoinLiquidity{Coin: name, OINotional: oi})
	}
	return rows, nil
}

func parseFloatDefault(s string) float64 {
	return numericToFloat64(s)
}

func truncate(s string) string {
	if len(s) <= 160 {
		return s
	}
	return s[:160] + "..."
}
