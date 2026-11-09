package candlecache

import (
	"context"
	"testing"
	"time"
)

func TestPassthroughBudgetSettlesActualRowsExactlyOnce(t *testing.T) {
	for _, rows := range []int{0, 1, 540, 5000, 6000} {
		s := New(func(context.Context, string, string, int64, int64) ([]Candle, error) { return nil, nil }, 800)
		clock := time.Unix(0, 0)
		s.budget = newWeightBudget(800, func() time.Time { return clock }, nil)
		body := snapshotBody("SPARSE", "1m", 1, 600*dayMs)
		settle := s.ChargePassthrough(body)
		if got := s.budget.tokens; got != s.budget.burst-103 {
			t.Fatalf("request was not reserved: %v", got)
		}
		settle(rows)
		want := s.budget.burst - float64(20+rows/60)
		if got := s.budget.tokens; got != want {
			t.Fatalf("rows=%d balance=%v, want %v", rows, got, want)
		}
		settle(0)
		if s.budget.tokens != want {
			t.Fatal("duplicate response settlement refunded twice")
		}
	}
	var absent *Store
	absent.ChargePassthrough(nil)(0)
}
