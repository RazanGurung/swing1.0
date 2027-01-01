package websocket

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"hyperliquid-go/internal/infrastructure/hlratelimit"
	"hyperliquid-go/internal/infrastructure/infogovernor"
)

const (
	whalePositionWalletCap = 24
	whalePositionCoinCap   = 100
	whalePositionPoll      = 2500 * time.Millisecond
	whalePositionRefresh   = time.Minute
	whalePositionWindow    = 10 * time.Minute
	whalePositionFresh     = 90 * time.Second
	whalePositionMinChange = 50_000.0
)

type positionObservation struct {
	timeMs int64
	sizes  map[string]float64
}

type trackedWhaleWallet struct {
	address, dex          string
	coins                 map[string]int64
	lastSeen, attemptedAt int64
	history               []positionObservation
	failed                bool
}

type whalePositionQuote struct {
	price  float64
	timeMs int64
}

// A bounded sample of public large-trade participants. Comparing signed base
// quantity distinguishes position additions from closes and price-only changes.
// Network work is confined to one low-priority worker, never the WS read pump.
type whalePositionTracker struct {
	mu           sync.Mutex
	wallets      map[string]*trackedWhaleWallet
	quotes       map[string]whalePositionQuote
	client       *http.Client
	url          string
	startOnce    sync.Once
	done         chan struct{}
	backoffUntil int64
	revision     uint64
	events       []whalePositionEvent
}

func newWhalePositionTracker() *whalePositionTracker {
	return &whalePositionTracker{wallets: make(map[string]*trackedWhaleWallet),
		quotes: make(map[string]whalePositionQuote), done: make(chan struct{}),
		client: &http.Client{Timeout: 8 * time.Second, Transport: hlratelimit.WrapTransport(http.DefaultTransport)},
		url:    "https://api.hyperliquid.xyz/info"}
}

func validWhaleAddress(address string) bool {
	if len(address) != 42 || !strings.HasPrefix(address, "0x") || address == "0x"+strings.Repeat("0", 40) {
		return false
	}
	for _, c := range address[2:] {
		if !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')) {
			return false
		}
	}
	return true
}

func positionDex(coin string) (string, bool) {
	if strings.HasPrefix(coin, "xyz:") && len(coin) > 4 {
		return "xyz", true
	}
	if coin == "" || strings.ContainsAny(coin, ":@/ ") {
		return "", false
	}
	return "", true
}

func (p *whalePositionTracker) pruneLocked(now int64) {
	cutoff := now - whalePositionWindow.Milliseconds()
	for key, wallet := range p.wallets {
		for coin, seen := range wallet.coins {
			if seen < cutoff {
				delete(wallet.coins, coin)
			}
		}
		if wallet.lastSeen < cutoff || len(wallet.coins) == 0 {
			delete(p.wallets, key)
		}
	}
	for coin, quote := range p.quotes {
		if quote.timeMs < cutoff {
			delete(p.quotes, coin)
		}
	}
}

func (p *whalePositionTracker) observe(coin string, trades []interface{}, now int64) {
	dex, ok := positionDex(coin)
	if !ok {
		return
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	p.pruneLocked(now)
	for _, raw := range trades {
		t, ok := raw.(map[string]interface{})
		if !ok {
			continue
		}
		if (t["coin"] != nil && t["coin"] != coin) || (t["s"] != nil && t["s"] != coin) || (t["coin"] == nil && t["s"] == nil) {
			continue
		}
		price, e1 := strconv.ParseFloat(jsonScalarString(t["px"]), 64)
		size, e2 := strconv.ParseFloat(jsonScalarString(t["sz"]), 64)
		timestamp, e3 := strconv.ParseInt(jsonScalarString(t["time"]), 10, 64)
		if e1 != nil || e2 != nil || e3 != nil || !finitePositionNumber(price) || !finitePositionNumber(size) || price <= 0 || size <= 0 || timestamp < now-whalePositionFresh.Milliseconds() || timestamp > now+5000 {
			continue
		}
		if existing, has := p.quotes[coin]; !has || timestamp >= existing.timeMs {
			if has || len(p.quotes) < whalePositionCoinCap {
				p.quotes[coin] = whalePositionQuote{price, timestamp}
			}
		}
		if price*size < whaleFlowThreshold || !finitePositionNumber(price*size) {
			continue
		}
		users, ok := t["users"].([]interface{})
		if !ok || len(users) != 2 {
			continue
		}
		for _, user := range users {
			address, ok := user.(string)
			address = strings.ToLower(strings.TrimSpace(address))
			if !ok || !validWhaleAddress(address) {
				continue
			}
			key := dex + ":" + address
			wallet := p.wallets[key]
			if wallet == nil {
				// Admission stays stable while full; expired participants are pruned.
				// Busy feeds cannot continually evict a baseline before its second poll.
				if len(p.wallets) >= whalePositionWalletCap {
					continue
				}
				wallet = &trackedWhaleWallet{address: address, dex: dex, coins: make(map[string]int64)}
				p.wallets[key] = wallet
			}
			wallet.lastSeen = max(wallet.lastSeen, timestamp)
			if _, exists := wallet.coins[coin]; exists || len(wallet.coins) < whalePositionCoinCap {
				wallet.coins[coin] = max(wallet.coins[coin], timestamp)
			}
		}
	}
}

func finitePositionNumber(n float64) bool { return !math.IsNaN(n) && !math.IsInf(n, 0) }

// Malformed or incomplete responses must not become an empty/closed position.
func decodeWhalePositions(body []byte, dex string, now int64) (positionObservation, error) {
	var state struct {
		Time      int64           `json:"time"`
		Positions json.RawMessage `json:"assetPositions"`
	}
	if err := json.Unmarshal(body, &state); err != nil {
		return positionObservation{}, err
	}
	if state.Time <= 0 || state.Time > now+5000 || state.Time < now-whalePositionFresh.Milliseconds() {
		return positionObservation{}, fmt.Errorf("stale or missing position timestamp")
	}
	if len(state.Positions) == 0 || bytes.Equal(bytes.TrimSpace(state.Positions), []byte("null")) {
		return positionObservation{}, fmt.Errorf("missing positions")
	}
	var rows []struct {
		Position struct {
			Coin string  `json:"coin"`
			Size *string `json:"szi"`
		} `json:"position"`
	}
	if err := json.Unmarshal(state.Positions, &rows); err != nil {
		return positionObservation{}, err
	}
	if len(rows) > 1000 {
		return positionObservation{}, fmt.Errorf("too many positions")
	}
	observation := positionObservation{timeMs: state.Time, sizes: make(map[string]float64)}
	for _, row := range rows {
		coin := row.Position.Coin
		rowDex, valid := positionDex(coin)
		if !valid || rowDex != dex || row.Position.Size == nil {
			return positionObservation{}, fmt.Errorf("invalid position identity/size")
		}
		if _, duplicate := observation.sizes[coin]; duplicate {
			return positionObservation{}, fmt.Errorf("duplicate position")
		}
		size, err := strconv.ParseFloat(*row.Position.Size, 64)
		if err != nil || !finitePositionNumber(size) {
			return positionObservation{}, fmt.Errorf("invalid signed position size")
		}
		observation.sizes[coin] = size
	}
	return observation, nil
}

func (p *whalePositionTracker) pollOnce(ctx context.Context, now int64) {
	p.mu.Lock()
	p.pruneLocked(now)
	if now < p.backoffUntil {
		p.mu.Unlock()
		return
	}
	var selected *trackedWhaleWallet
	key := ""
	for candidateKey, wallet := range p.wallets {
		if wallet.attemptedAt > 0 && now-wallet.attemptedAt < whalePositionRefresh.Milliseconds() {
			continue
		}
		if selected == nil || wallet.attemptedAt < selected.attemptedAt || (wallet.attemptedAt == selected.attemptedAt && candidateKey < key) {
			selected = wallet
			key = candidateKey
		}
	}
	if selected == nil {
		p.mu.Unlock()
		return
	}
	selected.attemptedAt = now
	address, dex := selected.address, selected.dex
	p.mu.Unlock()
	body, _ := json.Marshal(map[string]string{"type": "clearinghouseState", "user": address, "dex": dex})
	requestCtx, cancel := context.WithTimeout(infogovernor.WithLane(ctx, infogovernor.Enrichment), 8*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(requestCtx, http.MethodPost, p.url, bytes.NewReader(body))
	var observation positionObservation
	backoff := int64(0)
	if err == nil {
		req.Header.Set("Content-Type", "application/json")
		var response *http.Response
		response, err = p.client.Do(req)
		if err == nil {
			if response.StatusCode == http.StatusTooManyRequests {
				seconds, parseErr := strconv.ParseInt(response.Header.Get("Retry-After"), 10, 64)
				if parseErr != nil {
					if retryAt, dateErr := http.ParseTime(response.Header.Get("Retry-After")); dateErr == nil {
						seconds = int64(math.Ceil(time.Until(retryAt).Seconds()))
					}
				}
				if seconds < 60 {
					seconds = 60
				}
				if seconds > 600 {
					seconds = 600
				}
				backoff = time.Now().UnixMilli() + seconds*1000
			} else if response.StatusCode >= 500 {
				backoff = time.Now().UnixMilli() + 15_000
			}
			data, readErr := io.ReadAll(io.LimitReader(response.Body, 2*1024*1024+1))
			response.Body.Close()
			if readErr != nil {
				err = readErr
			} else if response.StatusCode != http.StatusOK || len(data) > 2*1024*1024 {
				err = fmt.Errorf("position response %d", response.StatusCode)
			} else {
				observation, err = decodeWhalePositions(data, dex, time.Now().UnixMilli())
			}
		}
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	if backoff > p.backoffUntil {
		p.backoffUntil = backoff
	}
	if p.wallets[key] != selected {
		return
	}
	if err != nil {
		selected.failed = true
		return
	}
	p.applyObservationLocked(selected, observation)
}

func (p *whalePositionTracker) applyObservationLocked(wallet *trackedWhaleWallet, observation positionObservation) {
	if n := len(wallet.history); n > 0 && observation.timeMs <= wallet.history[n-1].timeMs {
		return
	}
	wallet.failed = false
	// A long outage invalidates the old baseline rather than inventing continuity.
	if n := len(wallet.history); n > 0 && observation.timeMs-wallet.history[n-1].timeMs > 2*whalePositionFresh.Milliseconds() {
		wallet.history = nil
	}
	p.recordEventsLocked(wallet, observation)
	wallet.history = append(wallet.history, observation)
	cutoff := observation.timeMs - whalePositionWindow.Milliseconds()
	for len(wallet.history) > 1 && wallet.history[0].timeMs < cutoff {
		wallet.history = wallet.history[1:]
	}
	if len(wallet.history) > 12 {
		wallet.history = wallet.history[len(wallet.history)-12:]
	}
}

func (p *whalePositionTracker) start(parent context.Context, stop <-chan struct{}, publish ...func()) {
	p.startOnce.Do(func() {
		go func() {
			defer close(p.done)
			ctx, cancel := context.WithCancel(parent)
			defer cancel()
			go func() {
				select {
				case <-stop:
					cancel()
				case <-ctx.Done():
				}
			}()
			timer := time.NewTicker(whalePositionPoll)
			defer timer.Stop()
			nextPublish := time.Time{}
			for {
				select {
				case <-ctx.Done():
					return
				case <-timer.C:
					p.pollOnce(ctx, time.Now().UnixMilli())
					if len(publish) > 0 && ctx.Err() == nil && time.Now().After(nextPublish) {
						publish[0]()
						nextPublish = time.Now().Add(10 * time.Second)
					}
				}
			}
		}()
	})
}

func (p *whalePositionTracker) snapshot(coin string, now int64) map[string]interface{} {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.snapshotLocked(coin, now)
}

func (p *whalePositionTracker) snapshotWithSample(coin string, now int64) map[string]interface{} {
	p.mu.Lock()
	defer p.mu.Unlock()
	out := p.snapshotLocked(coin, now)
	out["sample"] = p.sampleLocked(coin, now, p.quotes[coin])
	return out
}

func (p *whalePositionTracker) snapshotLocked(coin string, now int64) map[string]interface{} {
	p.pruneLocked(now)
	p.revision++
	out := map[string]interface{}{"version": 2, "source": "hyperliquid-clearinghouse", "coin": coin, "status": "unavailable", "sampledWallets": 0, "verifiedWallets": 0, "changes": []map[string]interface{}{},
		"revision":                 p.revision,
		"maxTrackedWalletDexPairs": whalePositionWalletCap, "windowMs": whalePositionWindow.Milliseconds(), "maxAgeMs": whalePositionFresh.Milliseconds(),
		"minChangeUsd": whalePositionMinChange, "asOfMs": now, "longAddedUsd": 0.0, "shortAddedUsd": 0.0, "longReducedUsd": 0.0, "shortReducedUsd": 0.0,
		"longAddingWallets": 0, "shortAddingWallets": 0, "longNetUsd": 0.0, "shortNetUsd": 0.0, "oldestObservationMs": int64(0), "verifiedThroughMs": int64(0), "direction": "none"}
	quote := p.quotes[coin]
	sampled, verified, longCount, shortCount := 0, 0, 0, 0
	hasFailure, hasHistory := false, false
	longAdded, shortAdded, longReduced, shortReduced := 0.0, 0.0, 0.0, 0.0
	longNet, shortNet := 0.0, 0.0
	oldest, newest := int64(0), int64(0)
	changes := make([]map[string]interface{}, 0)
	keys := make([]string, 0, len(p.wallets))
	for key := range p.wallets {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		wallet := p.wallets[key]
		if _, exists := wallet.coins[coin]; !exists {
			continue
		}
		sampled++
		hasFailure = hasFailure || wallet.failed
		hasHistory = hasHistory || len(wallet.history) > 1
		if wallet.failed || len(wallet.history) < 2 || quote.price <= 0 || now-quote.timeMs > whalePositionFresh.Milliseconds() {
			continue
		}
		first, last := wallet.history[0], wallet.history[len(wallet.history)-1]
		if now-last.timeMs > whalePositionFresh.Milliseconds() || last.timeMs-first.timeMs < 30_000 {
			continue
		}
		before, after := first.sizes[coin], last.sizes[coin]
		// All USD differences use the SAME latest print price. Revaluation alone
		// cannot count as growth. Missing rows in a valid full snapshot mean zero.
		longDelta := (math.Max(after, 0) - math.Max(before, 0)) * quote.price
		shortDelta := (math.Max(-after, 0) - math.Max(-before, 0)) * quote.price
		if !finitePositionNumber(longDelta) || !finitePositionNumber(shortDelta) {
			continue
		}
		verified++
		if oldest == 0 || first.timeMs < oldest {
			oldest = first.timeMs
		}
		if newest == 0 || last.timeMs < newest {
			newest = last.timeMs
		}
		// Include sub-threshold reductions in net totals: many small closes must
		// not make a contracting sample look like directional size growth.
		longNet += longDelta
		shortNet += shortDelta
		if longDelta >= whalePositionMinChange {
			longAdded += longDelta
			longCount++
		}
		if shortDelta >= whalePositionMinChange {
			shortAdded += shortDelta
			shortCount++
		}
		if -longDelta >= whalePositionMinChange {
			longReduced -= longDelta
		}
		if -shortDelta >= whalePositionMinChange {
			shortReduced -= shortDelta
		}
		if math.Abs(longDelta) >= whalePositionMinChange || math.Abs(shortDelta) >= whalePositionMinChange {
			changes = append(changes, map[string]interface{}{"wallet": wallet.address, "beforeSize": before, "afterSize": after, "fromMs": first.timeMs, "toMs": last.timeMs, "changeUsd": math.Abs(longDelta) + math.Abs(shortDelta)})
		}
	}
	status := "unavailable"
	if sampled > 0 {
		status = "warming"
	}
	if sampled > 0 && hasFailure {
		status = "unavailable"
	} else if sampled > 0 && hasHistory {
		status = "stale"
	}
	if verified > 0 {
		status = "ready"
		if verified < sampled {
			status = "partial"
		}
	}
	if !finitePositionNumber(longAdded+shortAdded+longReduced+shortReduced) || !finitePositionNumber(longNet) || !finitePositionNumber(shortNet) {
		return out
	}
	direction := "none"
	longGrowth, shortGrowth := 0.0, 0.0
	if longNet >= whalePositionMinChange && longCount > 0 {
		longGrowth = longNet
	}
	if shortNet >= whalePositionMinChange && shortCount > 0 {
		shortGrowth = shortNet
	}
	if longGrowth > 0 || shortGrowth > 0 {
		direction = "mixed"
		if longGrowth > shortGrowth*1.25 {
			direction = "long"
		}
		if shortGrowth > longGrowth*1.25 {
			direction = "short"
		}
	}
	out["status"], out["sampledWallets"], out["verifiedWallets"] = status, sampled, verified
	out["longAddedUsd"], out["shortAddedUsd"], out["longReducedUsd"], out["shortReducedUsd"] = longAdded, shortAdded, longReduced, shortReduced
	out["longAddingWallets"], out["shortAddingWallets"] = longCount, shortCount
	out["longNetUsd"], out["shortNetUsd"] = longNet, shortNet
	out["oldestObservationMs"], out["verifiedThroughMs"], out["direction"] = oldest, newest, direction
	sort.Slice(changes, func(i, j int) bool {
		a, b := changes[i]["changeUsd"].(float64), changes[j]["changeUsd"].(float64)
		if a != b {
			return a > b
		}
		return changes[i]["wallet"].(string) < changes[j]["wallet"].(string)
	})
	if len(changes) > 3 {
		changes = changes[:3]
	}
	out["changes"] = changes
	return out
}
