package candlecache

import (
	"fmt"
	"testing"
	"time"
)

func TestMondayUtcWeekStart(t *testing.T) {
	// 2026-09-30 is Wednesday
	wednesday := time.Date(2026, 9, 30, 15, 30, 0, 0, time.UTC)
	got := MondayUtcWeekStart(wednesday)
	want := time.Date(2026, 9, 28, 0, 0, 0, 0, time.UTC)
	if !got.Equal(want) {
		t.Fatalf("MondayUtcWeekStart(%v) = %v, want %v", wednesday, got, want)
	}

	// 2026-09-28 is Monday
	monday := time.Date(2026, 9, 28, 23, 59, 59, 0, time.UTC)
	gotMonday := MondayUtcWeekStart(monday)
	if !gotMonday.Equal(want) {
		t.Fatalf("MondayUtcWeekStart(%v) = %v, want %v", monday, gotMonday, want)
	}

	// 2026-10-04 is Sunday (should still be week of Sept 28)
	sunday := time.Date(2026, 10, 4, 18, 0, 0, 0, time.UTC)
	gotSunday := MondayUtcWeekStart(sunday)
	if !gotSunday.Equal(want) {
		t.Fatalf("MondayUtcWeekStart(%v) = %v, want %v", sunday, gotSunday, want)
	}
}

func TestComputeWeeklyCVDRequiresCurrentWeekAndMarksBoundary(t *testing.T) {
	now := time.Date(2026, 10, 5, 0, 5, 0, 0, time.UTC)
	weekStart := MondayUtcWeekStart(now)
	previousStart := weekStart.AddDate(0, 0, -7)
	candles := make([]Candle, 7)
	for day := range candles {
		open := previousStart.Add(time.Duration(day) * 24 * time.Hour)
		candles[day] = Candle{OpenMs: open.UnixMilli(), CloseMs: open.Add(24*time.Hour).UnixMilli() - 1,
			Open: "99", High: "101", Low: "98", Close: "100", Volume: "10"}
	}
	if _, ok := ComputeWeeklyCVD(candles, now); ok {
		t.Fatal("previous-week bars alone must not produce a current-week reading")
	}
	candles = append(candles, Candle{OpenMs: weekStart.UnixMilli(), CloseMs: weekStart.Add(time.Hour).UnixMilli() - 1,
		Open: "100", High: "101", Low: "99", Close: "101", Volume: "10"})
	reading, ok := ComputeWeeklyCVD(candles, now)
	if !ok || reading.WeekStartMs != weekStart.UnixMilli() {
		t.Fatalf("weekly reading = %+v, ok=%v", reading, ok)
	}
}

func TestComputeWeeklyCVDRejectsSparsePreviousWeek(t *testing.T) {
	now := time.Date(2026, 10, 5, 8, 0, 0, 0, time.UTC)
	weekStart := MondayUtcWeekStart(now)
	candles := make([]Candle, 0, 5)
	for i := 3; i > 0; i-- {
		open := weekStart.Add(-time.Duration(i) * time.Hour)
		candles = append(candles, Candle{OpenMs: open.UnixMilli(), Open: "99", High: "101", Low: "98", Close: "100", Volume: "10"})
	}
	for i := 0; i < 2; i++ {
		open := weekStart.Add(time.Duration(i) * time.Hour)
		candles = append(candles, Candle{OpenMs: open.UnixMilli(), Open: "100", High: "102", Low: "99", Close: "101", Volume: "10"})
	}
	if _, ok := ComputeWeeklyCVD(candles, now); ok {
		t.Fatal("three Sunday bars are not a full previous-week baseline")
	}
}

func TestComputeWeeklyCVDBearDivergence(t *testing.T) {
	// Current time: Wednesday of current week
	now := time.Date(2026, 9, 30, 12, 0, 0, 0, time.UTC)
	currWeekMon := MondayUtcWeekStart(now)
	prevWeekMon := currWeekMon.AddDate(0, 0, -7)

	candles := make([]Candle, 0)
	// Previous week: price close was 100.0, net positive CVD
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 1000.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "95.0",
			High:     "105.0",
			Low:      "94.0",
			Close:    "100.0",
			Volume:   "1000.0",
			CvdDelta: &delta,
		})
	}

	// Current week: price went UP to 110.0 (+10% WoW), but CVD is negative (-3000.0)!
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -1000.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "100.0",
			High:     "112.0",
			Low:      "99.0",
			Close:    fmt.Sprintf("%f", 100.0+float64(day+1)*3.33),
			Volume:   "1000.0",
			CvdDelta: &delta,
		})
	}

	reading, ok := ComputeWeeklyCVD(candles, now)
	if !ok {
		t.Fatal("expected ok = true")
	}

	if reading.PreviousClose != 100.0 {
		t.Fatalf("expected PreviousClose = 100.0, got %v", reading.PreviousClose)
	}
	if reading.PriceChangeWowPct <= 0 {
		t.Fatalf("expected positive price change WoW, got %v", reading.PriceChangeWowPct)
	}
	if reading.CurrentCVD >= 0 {
		t.Fatalf("expected negative current CVD, got %v", reading.CurrentCVD)
	}
	if !reading.IsBearDiv {
		t.Fatalf("expected IsBearDiv = true for higher price + negative weekly CVD")
	}
	if reading.IsBullDiv {
		t.Fatalf("did not expect IsBullDiv")
	}
}

func TestComputeWeeklyCVDBullDivergence(t *testing.T) {
	now := time.Date(2026, 9, 30, 12, 0, 0, 0, time.UTC)
	currWeekMon := MondayUtcWeekStart(now)
	prevWeekMon := currWeekMon.AddDate(0, 0, -7)

	candles := make([]Candle, 0)
	// Previous week: price close was 100.0
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -500.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "105.0",
			High:     "106.0",
			Low:      "99.0",
			Close:    "100.0",
			Volume:   "1000.0",
			CvdDelta: &delta,
		})
	}

	// Current week: price went DOWN to 90.0 (-10% WoW), but CVD is positive (+4000.0)!
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 1500.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "100.0",
			High:     "101.0",
			Low:      "89.0",
			Close:    fmt.Sprintf("%f", 100.0-float64(day+1)*3.33),
			Volume:   "1500.0",
			CvdDelta: &delta,
		})
	}

	reading, ok := ComputeWeeklyCVD(candles, now)
	if !ok {
		t.Fatal("expected ok = true")
	}

	if reading.PreviousClose != 100.0 {
		t.Fatalf("expected PreviousClose = 100.0, got %v", reading.PreviousClose)
	}
	if reading.PriceChangeWowPct >= 0 {
		t.Fatalf("expected negative price change WoW, got %v", reading.PriceChangeWowPct)
	}
	if reading.CurrentCVD <= 0 {
		t.Fatalf("expected positive current CVD, got %v", reading.CurrentCVD)
	}
	if !reading.IsBullDiv {
		t.Fatalf("expected IsBullDiv = true for lower price + positive weekly CVD")
	}
	if reading.IsBearDiv {
		t.Fatalf("did not expect IsBearDiv")
	}
}

func TestComputeWeeklyCVDTrendConfirmation(t *testing.T) {
	now := time.Date(2026, 9, 30, 12, 0, 0, 0, time.UTC)
	currWeekMon := MondayUtcWeekStart(now)
	prevWeekMon := currWeekMon.AddDate(0, 0, -7)

	candles := make([]Candle, 0)
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 500.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "90.0",
			High:     "101.0",
			Low:      "89.0",
			Close:    "100.0",
			Volume:   "1000.0",
			CvdDelta: &delta,
		})
	}

	// Current week: higher price (110) + higher positive CVD (+5000)
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 2000.0
		candles = append(candles, Candle{
			OpenMs:   tOpen.UnixMilli(),
			CloseMs:  tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol:   "BTC",
			Interval: "1d",
			Open:     "100.0",
			High:     "112.0",
			Low:      "99.0",
			Close:    "110.0",
			Volume:   "2000.0",
			CvdDelta: &delta,
		})
	}

	reading, ok := ComputeWeeklyCVD(candles, now)
	if !ok {
		t.Fatal("expected ok = true")
	}
	if reading.Trend != "bullish" {
		t.Fatalf("expected Trend = 'bullish', got %q", reading.Trend)
	}
	if reading.IsBearDiv || reading.IsBullDiv {
		t.Fatalf("expected no divergence, got bear=%v bull=%v", reading.IsBearDiv, reading.IsBullDiv)
	}

	// Early Monday 01:00 UTC after a heavy negative week (-7000): a tiny +50 bar
	// must stay neutral instead of claiming a confirmed bullish weekly trend.
	earlyMon := currWeekMon.Add(time.Hour)
	earlyCandles := make([]Candle, 0, 8)
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -1000.0
		earlyCandles = append(earlyCandles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "BTC", Interval: "1d", Open: "105.0", High: "106.0", Low: "99.0", Close: "100.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	tinyPos := 50.0
	earlyCandles = append(earlyCandles, Candle{
		OpenMs: currWeekMon.UnixMilli(), CloseMs: earlyMon.UnixMilli() - 1,
		Symbol: "BTC", Interval: "1h", Open: "100.0", High: "102.0", Low: "99.5", Close: "101.0", Volume: "100.0", CvdDelta: &tinyPos,
	})
	earlyReading, ok := ComputeWeeklyCVD(earlyCandles, earlyMon)
	if !ok {
		t.Fatal("expected early Monday reading")
	}
	if earlyReading.Trend != "neutral" {
		t.Fatalf("expected tiny early-Monday bounce to stay 'neutral', got %q", earlyReading.Trend)
	}

	// Mid-week pace confirmation: by Wednesday 12:00 UTC (elapsedFraction ~0.357),
	// +1500 current CVD against +3500 previous full-week CVD projects to +4200 >= +3500.
	paceCandles := make([]Candle, 0, 10)
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 500.0
		paceCandles = append(paceCandles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "BTC", Interval: "1d", Open: "90.0", High: "101.0", Low: "89.0", Close: "100.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := 500.0
		paceCandles = append(paceCandles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "BTC", Interval: "1d", Open: "100.0", High: "106.0", Low: "99.0", Close: "105.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	paceReading, ok := ComputeWeeklyCVD(paceCandles, now)
	if !ok || paceReading.Trend != "bullish" {
		t.Fatalf("expected mid-week pace-projected bullish trend, got %+v ok=%v", paceReading, ok)
	}
}

func TestComputeWeeklyCVDDeltaRecoveryDoesNotTriggerBearDivergence(t *testing.T) {
	// Replicates DRAM / ZEC scenario: previous week had heavy negative delta (-7000),
	// current week has strong buying improvement (-500 total, +6500 better than prev week)
	// and price is +5% higher WoW. Must NOT trigger a false bear divergence.
	now := time.Date(2026, 9, 30, 12, 0, 0, 0, time.UTC)
	currWeekMon := MondayUtcWeekStart(now)
	prevWeekMon := currWeekMon.AddDate(0, 0, -7)

	candles := make([]Candle, 0)
	// Prev week: 7 days of -1000 delta = -7000 total CVD, close 100
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -1000.0
		candles = append(candles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "DRAM", Interval: "1d", Open: "105.0", High: "106.0", Low: "99.0", Close: "100.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	// Curr week: 3 days of +1500 delta = +4500 (or net -500 if early), price rises to 105 (+5% WoW)
	// Delta improved dramatically from -7000 to -500 (3 days of -166.6):
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -166.66
		candles = append(candles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "DRAM", Interval: "1d", Open: "100.0", High: "106.0", Low: "99.0", Close: "105.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	reading, ok := ComputeWeeklyCVD(candles, now)
	if !ok {
		t.Fatal("expected ok = true")
	}
	if reading.IsBearDiv {
		t.Fatalf("expected IsBearDiv = false for massive positive delta recovery (-500 vs prev -7000), got true")
	}

	// But if curr week delta is WORSE than prev week (-10000 vs -7000) on higher price, it IS a bear divergence!
	worseCandles := make([]Candle, 0)
	for day := 0; day < 7; day++ {
		tOpen := prevWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -1000.0
		worseCandles = append(worseCandles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "BLEED", Interval: "1d", Open: "105.0", High: "106.0", Low: "99.0", Close: "100.0", Volume: "1000.0", CvdDelta: &delta,
		})
	}
	for day := 0; day < 3; day++ {
		tOpen := currWeekMon.Add(time.Duration(day*24) * time.Hour)
		delta := -3000.0 // 3 days of -3000 = -9000, worse than prev full week -7000!
		worseCandles = append(worseCandles, Candle{
			OpenMs: tOpen.UnixMilli(), CloseMs: tOpen.Add(24*time.Hour).UnixMilli() - 1,
			Symbol: "BLEED", Interval: "1d", Open: "100.0", High: "106.0", Low: "99.0", Close: "105.0", Volume: "3000.0", CvdDelta: &delta,
		})
	}
	worseReading, ok := ComputeWeeklyCVD(worseCandles, now)
	if !ok {
		t.Fatal("expected ok = true")
	}
	if !worseReading.IsBearDiv {
		t.Fatalf("expected IsBearDiv = true for deteriorating sell bleed (-9000 vs prev -7000), got false")
	}
}
