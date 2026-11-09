package exchange

import (
	"context"
	"io"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	exchangeport "hyperliquid-go/internal/ports/exchange"
)

func TestEvictStaleCachesBoundsAddressScopedFallbacks(t *testing.T) {
	h := NewHyperliquidAdapter()
	old := time.Now().Add(-25 * time.Hour)
	recent := time.Now().Add(-time.Hour)

	h.builderStateCache["old:xyz"] = builderStateEntry{
		state: exchangeport.BuilderDexState{Dex: "xyz"}, time: old,
	}
	h.builderStateCache["recent:xyz"] = builderStateEntry{
		state: exchangeport.BuilderDexState{Dex: "xyz"}, time: recent,
	}
	h.accountModeCache["old"] = accountModeEntry{mode: "standard", time: old}
	h.accountModeCache["recent"] = accountModeEntry{mode: "standard", time: recent}

	h.evictStaleCaches()

	if _, ok := h.builderStateCache["old:xyz"]; ok {
		t.Fatal("expired builder state was retained")
	}
	if _, ok := h.accountModeCache["old"]; ok {
		t.Fatal("expired account mode was retained")
	}
	if _, ok := h.builderStateCache["recent:xyz"]; !ok {
		t.Fatal("recent builder state was evicted")
	}
	if _, ok := h.accountModeCache["recent"]; !ok {
		t.Fatal("recent account mode was evicted")
	}
}

func TestEvictStaleCachesRetainsVerifiedExecutionMetadataForOutages(t *testing.T) {
	h := NewHyperliquidAdapter()
	old := time.Now().Add(-executionMetaRetentionTTL - time.Minute)
	retained := time.Now().Add(-szCacheTTL - time.Minute)

	h.szCache["old"] = szDecimalEntry{value: 5, time: old}
	h.szCache["retained"] = szDecimalEntry{value: 3, time: retained}
	h.standardMetaCache["old"] = xyzMetaEntry{time: old}
	h.standardMetaCache["retained"] = xyzMetaEntry{time: retained}

	h.evictStaleCaches()

	if _, ok := h.szCache["old"]; ok {
		t.Fatal("expired size metadata was retained")
	}
	if _, ok := h.standardMetaCache["old"]; ok {
		t.Fatal("expired standard metadata was retained")
	}
	if _, ok := h.szCache["retained"]; !ok {
		t.Fatal("verified size metadata was evicted at the refresh TTL")
	}
	if _, ok := h.standardMetaCache["retained"]; !ok {
		t.Fatal("verified standard metadata was evicted at the refresh TTL")
	}
}

func TestBuilderReadStartOrdersConcurrentCacheCommits(t *testing.T) {
	h := NewHyperliquidAdapter()
	firstStarted, releaseFirst := make(chan struct{}), make(chan struct{})
	var calls atomic.Int32
	h.httpClient = &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		body := `{"assetPositions":[]}`
		if calls.Add(1) == 1 {
			close(firstStarted)
			<-releaseFirst
			body = `{"assetPositions":[{"position":{"coin":"xyz:CL","szi":"1"}}]}`
		}
		return &http.Response{StatusCode: 200, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	done := make(chan exchangeport.BuilderDexState, 1)
	go func() {
		state, err := h.GetBuilderDexState(context.Background(), "owner", "xyz", false)
		if err != nil {
			t.Error(err)
		}
		done <- state
	}()
	<-firstStarted
	time.Sleep(2 * time.Millisecond) // distinct read-start timestamp, while the first read remains blocked
	latest, err := h.GetBuilderDexState(context.Background(), "owner", "xyz", false)
	if err != nil {
		t.Fatal(err)
	}
	close(releaseFirst)
	old := <-done
	if old.AsOf >= latest.AsOf {
		t.Fatalf("read ordering not stamped: %d >= %d", old.AsOf, latest.AsOf)
	}
	h.builderStateMu.RLock()
	cached := h.builderStateCache["owner:xyz"].state
	h.builderStateMu.RUnlock()
	if cached.AsOf != latest.AsOf || len(cached.Positions) != 0 {
		t.Fatalf("late read rewound builder cache: %+v", cached)
	}
}
