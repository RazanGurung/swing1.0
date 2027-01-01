package warmcoordinator

import (
	"context"
	"testing"
	"time"
)

func TestWatchlistRefreshProgressesDuringColdWarm(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	entered := make(chan struct{})
	release := make(chan struct{})
	refreshed := make(chan struct{}, 1)
	done := make(chan struct{})
	c := New(Deps{Pinned: []string{"WATCH", "COLD"}, MaxCoins: 2, CoreIntervals: []string{"1h"},
		Watchlist: func() []string { return []string{"WATCH"} }, ActiveSeries: func() [][2]string { return [][2]string{{"WATCH", "1h"}} },
		NeedsWarm: func(coin, interval string) bool { return coin == "COLD" },
		Warm: func(coin, interval string) {
			if coin == "COLD" {
				close(entered)
				select {
				case <-release:
				case <-ctx.Done():
				}
			}
		},
		RefreshTail: func(coin, interval string) { refreshed <- struct{}{} },
	})
	go func() { c.Run(ctx); close(done) }()
	<-entered
	select {
	case <-refreshed:
		t.Log("ready watchlist tail refreshed independently")
	case <-time.After(50 * time.Millisecond):
		t.Error("ready watchlist tail refresh waited behind unrelated cold depth warming")
	}
	close(release)
	cancel()
	<-done
}

func TestDiscoveryCannotDelayActiveWarmOrReadyTail(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	active := make(chan struct{}, 1)
	discovery := make(chan struct{})
	refreshed := make(chan struct{}, 1)
	done := make(chan struct{})
	c := New(Deps{Pinned: []string{"WATCH"}, MaxCoins: 2, CoreIntervals: []string{"1h"},
		Watchlist: func() []string { return []string{"WATCH"} }, ActiveSeries: func() [][2]string { return [][2]string{{"ACTIVE", "1h"}} },
		NeedsWarm: func(coin, interval string) bool { return coin == "ACTIVE" }, Warm: func(coin, interval string) {
			select {
			case active <- struct{}{}:
			default:
			}
		},
		MoverCoins: func(ctx context.Context) []string { close(discovery); <-ctx.Done(); return nil },
		RefreshTail: func(coin, interval string) {
			select {
			case refreshed <- struct{}{}:
			default:
			}
		},
	})
	go func() { c.Run(ctx); close(done) }()
	select {
	case <-active:
	case <-time.After(time.Second):
		t.Error("discovery delayed the active chart")
	}
	<-discovery
	select {
	case <-refreshed:
	case <-time.After(time.Second):
		t.Error("discovery delayed ready watchlist tails")
	}
	cancel()
	<-done
}
