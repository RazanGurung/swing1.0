package candlecache

import (
	"math"
	"time"
)

// WeeklyCVDReading holds weekly anchored cumulative volume delta metrics and
// week-over-week price divergence / trend indicators.
type WeeklyCVDReading struct {
	WeekStartMs       int64   `json:"weekStartMs"`
	CurrentCVD        float64 `json:"currentCvd"`
	PreviousCVD       float64 `json:"previousCvd"`
	PreviousClose     float64 `json:"previousClose"`
	CurrentPrice      float64 `json:"currentPrice"`
	PriceChangeWowPct float64 `json:"priceChangeWowPct"`
	IsBullDiv         bool    `json:"isBullDiv"`
	IsBearDiv         bool    `json:"isBearDiv"`
	Trend             string  `json:"trend"`
}

// MondayUtcWeekStart returns the canonical Monday 00:00:00 UTC time for the week containing t.
func MondayUtcWeekStart(t time.Time) time.Time {
	utc := t.UTC()
	weekday := int(utc.Weekday()) // 0=Sunday, 1=Monday, ..., 6=Saturday
	daysSinceMonday := (weekday + 6) % 7
	year, month, day := utc.Date()
	midnight := time.Date(year, month, day, 0, 0, 0, 0, time.UTC)
	return midnight.AddDate(0, 0, -daysSinceMonday)
}

// ComputeWeeklyCVD calculates weekly cumulative volume delta for the previous closed week
// and current forming/closed week, detecting potential bull/bear divergences against price.
func ComputeWeeklyCVD(candles []Candle, now time.Time) (WeeklyCVDReading, bool) {
	bars := dedupeOscillatorCandles(candles)
	if len(bars) < 5 {
		return WeeklyCVDReading{}, false
	}

	currWeekStart := MondayUtcWeekStart(now)
	prevWeekStart := currWeekStart.AddDate(0, 0, -7)
	currWeekStartMs := currWeekStart.UnixMilli()
	prevWeekStartMs := prevWeekStart.UnixMilli()
	nowMs := now.UnixMilli()

	var prevCvd, currCvd float64
	var prevClose, currPrice float64
	prevBars, currBars := 0, 0
	var firstPrevMs, lastPrevMs int64

	for _, bar := range bars {
		var delta float64
		if bar.CvdDelta != nil && isFinite(*bar.CvdDelta) {
			delta = *bar.CvdDelta
		} else {
			delta = directionalDelta(bar)
		}

		closePx := parseOscillatorFloat(bar.Close)

		if bar.OpenMs >= prevWeekStartMs && bar.OpenMs < currWeekStartMs {
			if prevBars == 0 {
				firstPrevMs = bar.OpenMs
			}
			lastPrevMs = bar.OpenMs
			prevCvd += delta
			if isFinite(closePx) && closePx > 0 {
				prevClose = closePx
			}
			prevBars++
		} else if bar.OpenMs >= currWeekStartMs && bar.OpenMs <= nowMs+60000 {
			currCvd += delta
			if isFinite(closePx) && closePx > 0 {
				currPrice = closePx
			}
			currBars++
		}
	}

	const dayMs = int64(24 * time.Hour / time.Millisecond)
	if prevBars < 3 || firstPrevMs > prevWeekStartMs+dayMs || lastPrevMs < currWeekStartMs-dayMs || !isFinite(prevClose) || prevClose <= 0 {
		return WeeklyCVDReading{}, false
	}

	if currBars == 0 || !isFinite(currPrice) || currPrice <= 0 {
		return WeeklyCVDReading{}, false
	}

	priceChangeWowPct := ((currPrice - prevClose) / prevClose) * 100.0

	// Elapsed fraction of current week
	elapsedMs := math.Max(3600*1000, float64(nowMs-currWeekStartMs))
	const weekDurationMs = 7 * 24 * 3600 * 1000.0
	elapsedFraction := math.Min(1.0, elapsedMs/weekDurationMs)

	projectedCvd := currCvd / elapsedFraction

	isHigherPrice := priceChangeWowPct >= 0.2
	isLowerPrice := priceChangeWowPct <= -0.2

	// Bearish Divergence: Price higher than previous week, but volume delta is deteriorating
	// significantly relative to previous week.
	// If previous week was positive: flipping negative (currCvd < 0) or pace dropping by >50% is a bear div.
	// If previous week was negative: delta must be deteriorating further (currCvd <= prevCvd or projectedCvd <= prevCvd),
	// NOT rebounding upward (which is accumulation/recovery, not bear div).
	isBearDiv := isHigherPrice && (
		(prevCvd > 0 && (currCvd < 0 || (projectedCvd < prevCvd*0.5 && elapsedFraction >= 0.25))) ||
			(prevCvd <= 0 && (currCvd <= prevCvd || (projectedCvd <= prevCvd && elapsedFraction >= 0.25))))

	// Bullish Divergence: Price lower than previous week, but volume delta is improving
	// significantly relative to previous week.
	// If previous week was negative: flipping positive (currCvd > 0) or negative pace slowing by >50% is a bull div.
	// If previous week was positive: delta must be expanding further (currCvd >= prevCvd or projectedCvd >= prevCvd),
	// NOT collapsing downward.
	isBullDiv := isLowerPrice && (
		(prevCvd < 0 && (currCvd > 0 || (projectedCvd > prevCvd*0.5 && elapsedFraction >= 0.25))) ||
			(prevCvd >= 0 && (currCvd >= prevCvd || (projectedCvd >= prevCvd && elapsedFraction >= 0.25))))

	trend := "neutral"
	bullishPace := (prevCvd >= 0 && (currCvd >= prevCvd || (elapsedFraction >= 0.15 && projectedCvd >= prevCvd))) ||
		(prevCvd < 0 && (currCvd >= math.Abs(prevCvd)*0.25 || (elapsedFraction >= 0.15 && projectedCvd >= math.Abs(prevCvd)*0.5)))
	bearishPace := (prevCvd <= 0 && (currCvd <= prevCvd || (elapsedFraction >= 0.15 && projectedCvd <= prevCvd))) ||
		(prevCvd > 0 && (currCvd <= -math.Abs(prevCvd)*0.25 || (elapsedFraction >= 0.15 && projectedCvd <= -math.Abs(prevCvd)*0.5)))
	if isHigherPrice && currCvd > 0 && bullishPace {
		trend = "bullish"
	} else if isLowerPrice && currCvd < 0 && bearishPace {
		trend = "bearish"
	}

	return WeeklyCVDReading{
		WeekStartMs:       currWeekStartMs,
		CurrentCVD:        currCvd,
		PreviousCVD:       prevCvd,
		PreviousClose:     prevClose,
		CurrentPrice:      currPrice,
		PriceChangeWowPct: priceChangeWowPct,
		IsBullDiv:         isBullDiv,
		IsBearDiv:         isBearDiv,
		Trend:             trend,
	}, true
}
