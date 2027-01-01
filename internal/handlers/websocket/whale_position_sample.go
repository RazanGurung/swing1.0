package websocket

import (
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"time"
)

const whalePositionEventCap = 100
const whalePositionCoinEventCap = 20

type whalePositionEvent struct {
	ID         string  `json:"id"`
	Wallet     string  `json:"wallet"`
	Coin       string  `json:"coin"`
	Kind       string  `json:"kind"`
	BeforeSize float64 `json:"beforeSize"`
	AfterSize  float64 `json:"afterSize"`
	FromMs     int64   `json:"fromMs"`
	ToMs       int64   `json:"toMs"`
	Price      float64 `json:"price"`
	QuoteMs    int64   `json:"quoteMs"`
}

type whaleSampleWallet struct {
	Wallet             string  `json:"wallet"`
	Status             string  `json:"status"`
	ExposureEligible   bool    `json:"exposureEligible"`
	ComparisonEligible bool    `json:"comparisonEligible"`
	BeforeSize         float64 `json:"beforeSize"`
	AfterSize          float64 `json:"afterSize"`
	FromMs             int64   `json:"fromMs"`
	ToMs               int64   `json:"toMs"`
}

// Adjacent complete observations establish an interval, never an execution time.
// First observations and post-outage baselines cannot create opens or exits.
func positionChangeKind(before, after float64) string {
	switch {
	case before > 0 && after < 0:
		return "flip-long-short"
	case before < 0 && after > 0:
		return "flip-short-long"
	case before == 0 && after > 0:
		return "open-long"
	case before == 0 && after < 0:
		return "open-short"
	case before > 0 && after == 0:
		return "close-long"
	case before < 0 && after == 0:
		return "close-short"
	case after > before && after > 0:
		return "add-long"
	case after < before && after < 0:
		return "add-short"
	case after < before && after > 0:
		return "reduce-long"
	case after > before && after < 0:
		return "reduce-short"
	default:
		return ""
	}
}

func (p *whalePositionTracker) recordEventsLocked(wallet *trackedWhaleWallet, next positionObservation) {
	if len(wallet.history) == 0 {
		return
	}
	previous := wallet.history[len(wallet.history)-1]
	if next.timeMs-previous.timeMs < 30_000 {
		return
	}
	coins := make([]string, 0, len(wallet.coins))
	for coin, seen := range wallet.coins {
		if seen >= next.timeMs-whalePositionWindow.Milliseconds() {
			coins = append(coins, coin)
		}
	}
	sort.Strings(coins)
	for _, coin := range coins {
		quote := p.quotes[coin]
		if quote.price <= 0 || next.timeMs-quote.timeMs > whalePositionFresh.Milliseconds() || quote.timeMs > next.timeMs+5000 {
			continue
		}
		before, after := previous.sizes[coin], next.sizes[coin]
		longDelta := (math.Max(after, 0) - math.Max(before, 0)) * quote.price
		shortDelta := (math.Max(-after, 0) - math.Max(-before, 0)) * quote.price
		if !finitePositionNumber(longDelta) || !finitePositionNumber(shortDelta) ||
			(math.Abs(longDelta) < whalePositionMinChange && math.Abs(shortDelta) < whalePositionMinChange) {
			continue
		}
		p.events = append(p.events, whalePositionEvent{
			ID:     fmt.Sprintf("%s:%s:%d:%d", coin, wallet.address, previous.timeMs, next.timeMs),
			Wallet: wallet.address, Coin: coin, Kind: positionChangeKind(before, after),
			BeforeSize: before, AfterSize: after, FromMs: previous.timeMs, ToMs: next.timeMs,
			Price: quote.price, QuoteMs: quote.timeMs,
		})
	}
	if len(p.events) > whalePositionEventCap {
		// Copy so the discarded backing array cannot retain earlier events.
		p.events = append([]whalePositionEvent(nil), p.events[len(p.events)-whalePositionEventCap:]...)
	}
}

func (p *whalePositionTracker) sampleLocked(coin string, now int64, quote whalePositionQuote) map[string]interface{} {
	wallets := make([]whaleSampleWallet, 0)
	current, comparisons, longReducing, shortReducing, opened, closed, flipped := 0, 0, 0, 0, 0, 0, 0
	longAdding, shortAdding := 0, 0
	longExposure, shortExposure, longPositive, shortPositive, longLargest, shortLargest := 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
	longNet, shortNet := 0.0, 0.0
	minSpan, maxSpan := int64(0), int64(0)
	for _, wallet := range p.wallets {
		if _, observed := wallet.coins[coin]; !observed {
			continue
		}
		row := whaleSampleWallet{Wallet: wallet.address, Status: "warming"}
		if wallet.failed {
			row.Status = "unavailable"
		} else if n := len(wallet.history); n > 0 {
			first, last := wallet.history[0], wallet.history[n-1]
			row.BeforeSize, row.AfterSize, row.FromMs, row.ToMs = first.sizes[coin], last.sizes[coin], first.timeMs, last.timeMs
			longUsd, shortUsd := math.Max(row.AfterSize, 0)*quote.price, math.Max(-row.AfterSize, 0)*quote.price
			row.Status = "stale"
			if quote.price > 0 && now-quote.timeMs <= whalePositionFresh.Milliseconds() &&
				now-last.timeMs <= whalePositionFresh.Milliseconds() && finitePositionNumber(longUsd+shortUsd) {
				row.ExposureEligible = true
				current++
				longExposure += longUsd
				shortExposure += shortUsd
				row.Status = "warming"
				longDelta := (math.Max(row.AfterSize, 0) - math.Max(row.BeforeSize, 0)) * quote.price
				shortDelta := (math.Max(-row.AfterSize, 0) - math.Max(-row.BeforeSize, 0)) * quote.price
				if n >= 2 && last.timeMs-first.timeMs >= 30_000 && finitePositionNumber(longDelta) && finitePositionNumber(shortDelta) {
					row.ComparisonEligible, row.Status = true, "verified"
					comparisons++
					span := last.timeMs - first.timeMs
					if minSpan == 0 || span < minSpan {
						minSpan = span
					}
					maxSpan = max(maxSpan, span)
					longNet += longDelta
					shortNet += shortDelta
					if longDelta >= whalePositionMinChange {
						longAdding++
						longPositive += longDelta
						longLargest = max(longLargest, longDelta)
					}
					if shortDelta >= whalePositionMinChange {
						shortAdding++
						shortPositive += shortDelta
						shortLargest = max(shortLargest, shortDelta)
					}
					if longDelta <= -whalePositionMinChange {
						longReducing++
					}
					if shortDelta <= -whalePositionMinChange {
						shortReducing++
					}
					material := math.Abs(longDelta) >= whalePositionMinChange || math.Abs(shortDelta) >= whalePositionMinChange
					if material {
						switch {
						case row.BeforeSize == 0 && row.AfterSize != 0:
							opened++
						case row.BeforeSize != 0 && row.AfterSize == 0:
							closed++
						case (row.BeforeSize > 0 && row.AfterSize < 0) || (row.BeforeSize < 0 && row.AfterSize > 0):
							flipped++
						}
					}
				}
			}
		}
		wallets = append(wallets, row)
	}
	sort.Slice(wallets, func(i, j int) bool { return wallets[i].Wallet < wallets[j].Wallet })
	events := make([]whalePositionEvent, 0)
	retained := p.events[:0]
	for _, event := range p.events {
		if event.ToMs >= now-whalePositionWindow.Milliseconds() {
			retained = append(retained, event)
		}
	}
	clear(p.events[len(retained):])
	p.events = retained
	for i := len(p.events) - 1; i >= 0 && len(events) < whalePositionCoinEventCap; i-- {
		if p.events[i].Coin == coin {
			events = append(events, p.events[i])
		}
	}
	longShare, shortShare := 0.0, 0.0
	if longPositive > 0 {
		longShare = longLargest / longPositive
	}
	if shortPositive > 0 {
		shortShare = shortLargest / shortPositive
	}
	if !finitePositionNumber(longExposure+shortExposure) || !finitePositionNumber(longNet+shortNet) ||
		!finitePositionNumber(longPositive+shortPositive) {
		return map[string]interface{}{"version": 1, "wallets": []whaleSampleWallet{}, "events": events}
	}
	return map[string]interface{}{"version": 1, "price": quote.price, "quoteMs": quote.timeMs,
		"exposureWallets": current, "comparisonWallets": comparisons, "longExposureUsd": longExposure, "shortExposureUsd": shortExposure,
		"longAddingWallets": longAdding, "shortAddingWallets": shortAdding,
		"longReducingWallets": longReducing, "shortReducingWallets": shortReducing, "openedWallets": opened, "closedWallets": closed, "flippedWallets": flipped,
		"longLargestShare": longShare, "shortLargestShare": shortShare, "longNetExLargestUsd": longNet - longLargest, "shortNetExLargestUsd": shortNet - shortLargest,
		"minSpanMs": minSpan, "maxSpanMs": maxSpan, "wallets": wallets, "events": events}
}

// Account observations have their own revision. Publishing them never renews
// trade-flow freshness, and uses the same subscription routing as trade frames.
func (m *WebSocketManager) broadcastWhalePositions() {
	m.MarketSubMu.Lock()
	coins := make([]string, 0, len(m.MarketTradeRefs))
	for coin, refs := range m.MarketTradeRefs {
		if refs > 0 {
			coins = append(coins, coin)
		}
	}
	m.MarketSubMu.Unlock()
	for _, coin := range coins {
		growth := m.whalePositions.snapshotWithSample(coin, time.Now().UnixMilli())
		sample, _ := growth["sample"].(map[string]interface{})
		if growth["sampledWallets"] == 0 && len(sample["events"].([]whalePositionEvent)) == 0 {
			continue
		}
		msg := map[string]interface{}{"channel": "whalePositions", "data": growth}
		raw, err := json.Marshal(msg)
		if err == nil {
			m.BroadcastMarketMessage("whalePositions", msg, raw)
		}
	}
}
