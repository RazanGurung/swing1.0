package services

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestDirectNewsRetryAfterAt(t *testing.T) {
	now := time.Date(2026, 10, 8, 12, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		name, header string
		want         time.Time
	}{
		{"seconds", "300", now.Add(5 * time.Minute)},
		{"trimmed", " 300 ", now.Add(5 * time.Minute)},
		{"date", now.Add(5 * time.Minute).Format(http.TimeFormat), now.Add(5 * time.Minute)},
		{"past date", now.Add(-time.Minute).Format(http.TimeFormat), time.Time{}},
		{"empty", "", time.Time{}},
		{"invalid", "later", time.Time{}},
		{"negative", "-300", time.Time{}},
		{"fraction", "0.5", time.Time{}},
		{"zero", "0", now},
		{"maximum integer", "18446744073709551615", now.Add(24 * time.Hour)},
		{"unparseable integer", "18446744073709551616", time.Time{}},
		{"long date bounded", now.Add(48 * time.Hour).Format(http.TimeFormat), now.Add(24 * time.Hour)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := directNewsRetryAfterAt(tc.header, now); !got.Equal(tc.want) {
				t.Fatalf("deadline %v, want %v", got, tc.want)
			}
		})
	}
}

func TestDirectNewsRetryAfterRecoveryAndIsolation(t *testing.T) {
	for _, status := range []int{http.StatusTooManyRequests, http.StatusServiceUnavailable} {
		t.Run(http.StatusText(status), func(t *testing.T) {
			var limitedHits, otherHits atomic.Int32
			var recovered atomic.Bool
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/limited" {
					limitedHits.Add(1)
					if !recovered.Load() {
						w.Header().Set("Retry-After", "300")
						w.WriteHeader(status)
						return
					}
				} else {
					otherHits.Add(1)
				}
				_, _ = w.Write([]byte(`<rss><channel></channel></rss>`))
			}))
			defer server.Close()
			svc := NewMarketDataService(nil, nil, nil, &http.Client{Timeout: time.Second, Transport: rewriteTransport{baseURL: server.URL}}, MarketNewsOptions{})
			feed := &newsFeedState{Name: "limited-test", URL: "https://example.test/limited"}
			svc.directNewsFeeds = []*newsFeedState{feed, {Name: "other-test", URL: "https://example.test/other"}}
			before := time.Now()
			svc.refreshDirectNewsAt(context.Background(), before)
			after := time.Now()
			if feed.RetryAt.Before(before.Add(5*time.Minute)) || feed.RetryAt.After(after.Add(5*time.Minute)) {
				t.Fatalf("publisher delay was shortened: %v", feed.RetryAt)
			}
			svc.refreshDirectNewsAt(context.Background(), before.Add(time.Minute))
			if limitedHits.Load() != 1 || otherHits.Load() != 2 {
				t.Fatalf("cooldown/isolation failed: limited=%d other=%d", limitedHits.Load(), otherHits.Load())
			}
			recovered.Store(true)
			svc.refreshDirectNewsAt(context.Background(), feed.RetryAt)
			if limitedHits.Load() != 2 || feed.ConsecutiveFailures != 0 || !feed.RetryAt.IsZero() {
				t.Fatalf("success did not reset backoff: %+v", feed)
			}
		})
	}
}

type directNewsHTTPTestTransport func(*http.Request) (*http.Response, error)

func (f directNewsHTTPTestTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestDirectNewsRetryAfterDateAndLocalBackoff(t *testing.T) {
	now := time.Now().UTC().Truncate(time.Second)
	for _, tc := range []struct {
		name, header string
		failures     int
		want         time.Time
	}{
		{"date honored", now.Add(5 * time.Minute).Format(http.TimeFormat), 0, now.Add(5 * time.Minute)},
		{"short header cannot reduce local backoff", "5", 0, now.Add(time.Minute)},
		{"past header fallback", now.Add(-time.Minute).Format(http.TimeFormat), 0, now.Add(time.Minute)},
		{"bad header fallback", "invalid", 0, now.Add(time.Minute)},
		{"local cap retained", "300", 5, now.Add(30 * time.Minute)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			client := &http.Client{Transport: directNewsHTTPTestTransport(func(req *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: 429, Header: http.Header{"Retry-After": {tc.header}}, Body: io.NopCloser(strings.NewReader("")), Request: req}, nil
			})}
			svc := NewMarketDataService(nil, nil, nil, client, MarketNewsOptions{})
			feed := &newsFeedState{Name: "retry-test", URL: "https://example.test/feed", ConsecutiveFailures: tc.failures}
			svc.directNewsFeeds = []*newsFeedState{feed}
			svc.refreshDirectNewsAt(context.Background(), now)
			if !feed.RetryAt.Equal(tc.want) {
				t.Fatalf("deadline %v, want %v", feed.RetryAt, tc.want)
			}
		})
	}
}

type directNewsBrokenBody struct{}

func (directNewsBrokenBody) Read([]byte) (int, error) { return 0, errors.New("read failed") }
func (directNewsBrokenBody) Close() error             { return nil }

func TestDirectFeedRejectedBodyPreservesValidators(t *testing.T) {
	for _, tc := range []struct {
		name string
		body func() io.ReadCloser
	}{
		{"truncated XML", func() io.ReadCloser { return io.NopCloser(strings.NewReader("<rss><channel>")) }},
		{"oversized body", func() io.ReadCloser { return io.NopCloser(strings.NewReader(strings.Repeat("x", maxDirectFeedBody+1))) }},
		{"read failure", func() io.ReadCloser { return directNewsBrokenBody{} }},
		{"HTML error page", func() io.ReadCloser { return io.NopCloser(strings.NewReader("<html><body>Unavailable</body></html>")) }},
		{"XML error document", func() io.ReadCloser { return io.NopCloser(strings.NewReader("<error>Unavailable</error>")) }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			client := &http.Client{Transport: directNewsHTTPTestTransport(func(req *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: 200, Header: http.Header{"Etag": {`"bad"`}, "Last-Modified": {"Thu, 08 Oct 2026 12:00:00 GMT"}}, Body: tc.body(), Request: req}, nil
			})}
			svc := NewMarketDataService(nil, nil, nil, client, MarketNewsOptions{})
			deadline := time.Now().Add(time.Minute)
			feed := &newsFeedState{Name: "validator-test", URL: "https://example.test/feed", ETag: `"accepted"`, LastModified: "Wed, 07 Oct 2026 12:00:00 GMT",
				cacheControl: "max-age=60", expires: "Wed, 07 Oct 2026 12:01:00 GMT", nextPollAt: deadline}
			if _, _, err := svc.fetchDirectFeed(context.Background(), feed); err == nil {
				t.Fatal("invalid body was accepted")
			}
			if feed.ETag != `"accepted"` || feed.LastModified != "Wed, 07 Oct 2026 12:00:00 GMT" {
				t.Fatalf("rejected body poisoned validators: %+v", feed)
			}
			if feed.cacheControl != "max-age=60" || feed.expires != "Wed, 07 Oct 2026 12:01:00 GMT" || !feed.nextPollAt.Equal(deadline) {
				t.Fatalf("rejected body poisoned polling policy: %+v", feed)
			}
		})
	}
}

func TestDirectNewsPublisherFreshnessSkipsOnlyFreshFeed(t *testing.T) {
	var cachedHits, otherHits int
	client := &http.Client{Transport: directNewsHTTPTestTransport(func(req *http.Request) (*http.Response, error) {
		headers := http.Header{}
		if req.URL.Path == "/cached" {
			cachedHits++
			headers.Set("Cache-Control", "max-age=3600")
		} else {
			otherHits++
		}
		return &http.Response{StatusCode: 200, Header: headers,
			Body: io.NopCloser(strings.NewReader(`<rss><channel></channel></rss>`)), Request: req}, nil
	})}
	svc := NewMarketDataService(nil, nil, nil, client, MarketNewsOptions{})
	svc.directNewsFeeds = []*newsFeedState{
		{Name: "cached-test", URL: "https://example.test/cached"},
		{Name: "other-test", URL: "https://example.test/other"},
	}
	now := time.Now()
	svc.refreshDirectNewsAt(context.Background(), now)
	svc.refreshDirectNewsAt(context.Background(), now.Add(20*time.Second))
	if cachedHits != 1 || otherHits != 2 {
		t.Fatalf("publisher freshness/isolation not honored: cached=%d other=%d", cachedHits, otherHits)
	}
	deadline := svc.directNewsFeeds[0].nextPollAt
	if deadline.Before(now.Add(4*time.Minute)) || deadline.After(time.Now().Add(5*time.Minute)) {
		t.Fatalf("one-hour freshness was not capped at five minutes: %v", deadline)
	}
	svc.refreshDirectNewsAt(context.Background(), deadline)
	if cachedHits != 2 || otherHits != 3 {
		t.Fatalf("expired freshness did not resume isolated polling: cached=%d other=%d", cachedHits, otherHits)
	}
}

func TestDirectNewsPollDelay(t *testing.T) {
	now := time.Date(2026, 10, 13, 12, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		name        string
		headers     http.Header
		transitTime time.Duration
		want        time.Duration
	}{
		{"no freshness", nil, 0, 0},
		{"max age", http.Header{"Cache-Control": {"public, max-age=120"}}, 0, 2 * time.Minute},
		{"quoted max age", http.Header{"Cache-Control": {`MAX-AGE="120"`}}, 0, 2 * time.Minute},
		{"long pause capped", http.Header{"Cache-Control": {"max-age=3600"}}, 0, 5 * time.Minute},
		{"large integer bounded", http.Header{"Cache-Control": {"max-age=18446744073709551615"}}, 0, 5 * time.Minute},
		{"zero age", http.Header{"Cache-Control": {"max-age=0"}}, 0, 0},
		{"negative age", http.Header{"Cache-Control": {"max-age=-5"}}, 0, 0},
		{"fractional age", http.Header{"Cache-Control": {"max-age=0.5"}}, 0, 0},
		{"invalid age blocks expires fallback", http.Header{"Cache-Control": {"max-age=later"}, "Expires": {now.Add(time.Hour).Format(http.TimeFormat)}}, 0, 0},
		{"duplicate age", http.Header{"Cache-Control": {"max-age=120", "max-age=120"}}, 0, 0},
		{"no cache wins", http.Header{"Cache-Control": {"max-age=3600, no-cache"}}, 0, 0},
		{"no store wins", http.Header{"Cache-Control": {"no-store, max-age=3600"}}, 0, 0},
		{"qualified no cache", http.Header{"Cache-Control": {`max-age=3600, no-cache="Set-Cookie"`}}, 0, 0},
		{"age subtracted", http.Header{"Cache-Control": {"max-age=120"}, "Age": {"100"}}, 0, 20 * time.Second},
		{"age and transit subtracted", http.Header{"Cache-Control": {"max-age=120"}, "Age": {"100"}}, 2 * time.Second, 18 * time.Second},
		{"apparent age wins", http.Header{"Cache-Control": {"max-age=120"}, "Date": {now.Add(-80 * time.Second).Format(http.TimeFormat)}, "Age": {"10"}}, time.Second, 40 * time.Second},
		{"date already expired", http.Header{"Cache-Control": {"max-age=120"}, "Date": {now.Add(-150 * time.Second).Format(http.TimeFormat)}}, 0, 0},
		{"future date cannot extend age", http.Header{"Cache-Control": {"max-age=120"}, "Date": {now.Add(time.Hour).Format(http.TimeFormat)}}, time.Second, 119 * time.Second},
		{"invalid Age", http.Header{"Cache-Control": {"max-age=120"}, "Age": {"bad"}}, 0, 0},
		{"huge Age", http.Header{"Cache-Control": {"max-age=3600"}, "Age": {"18446744073709551615"}}, 0, 0},
		{"duplicate Age", http.Header{"Cache-Control": {"max-age=120"}, "Age": {"10", "20"}}, 0, 0},
		{"expires with date", http.Header{"Date": {now.Add(-20 * time.Second).Format(http.TimeFormat)}, "Expires": {now.Add(100 * time.Second).Format(http.TimeFormat)}}, 0, 100 * time.Second},
		{"expires without date", http.Header{"Expires": {now.Add(100 * time.Second).Format(http.TimeFormat)}}, 0, 100 * time.Second},
		{"expired expires", http.Header{"Expires": {now.Add(-time.Minute).Format(http.TimeFormat)}}, 0, 0},
		{"duplicate expires", http.Header{"Expires": {now.Add(time.Hour).Format(http.TimeFormat), now.Add(time.Hour).Format(http.TimeFormat)}}, 0, 0},
		{"max age overrides expires", http.Header{"Cache-Control": {"max-age=0"}, "Expires": {now.Add(time.Hour).Format(http.TimeFormat)}}, 0, 0},
		{"shared cache directive ignored", http.Header{"Cache-Control": {"s-maxage=3600"}}, 0, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := directNewsPollDelay(tc.headers, now.Add(-tc.transitTime), now); got != tc.want {
				t.Fatalf("poll delay %v, want %v", got, tc.want)
			}
		})
	}
}

func TestDirectNewsPollingPolicyTransitions(t *testing.T) {
	now := time.Date(2026, 10, 13, 12, 0, 0, 0, time.UTC)
	feed := &newsFeedState{}
	feed.updatePollingDeadline(http.Header{"Cache-Control": {"max-age=120"}}, now, now, false)
	if !feed.nextPollAt.Equal(now.Add(2 * time.Minute)) {
		t.Fatal("200 did not adopt publisher freshness")
	}
	feed.updatePollingDeadline(nil, now.Add(2*time.Minute), now.Add(2*time.Minute), true)
	if !feed.nextPollAt.Equal(now.Add(4*time.Minute)) || feed.cacheControl != "max-age=120" {
		t.Fatal("304 lost accepted max-age policy")
	}
	feed.updatePollingDeadline(http.Header{"Cache-Control": {"no-cache"}}, now, now, true)
	if !feed.nextPollAt.IsZero() {
		t.Fatal("304 no-cache did not override prior policy")
	}
	feed.updatePollingDeadline(http.Header{"Cache-Control": {"max-age=120"}}, now, now, false)
	feed.updatePollingDeadline(nil, now, now, false)
	if !feed.nextPollAt.IsZero() || feed.cacheControl != "" || feed.expires != "" {
		t.Fatal("new 200 without hints retained old policy")
	}
	expires := now.Add(2 * time.Minute).Format(http.TimeFormat)
	feed.updatePollingDeadline(http.Header{"Expires": {expires}}, now, now, false)
	feed.updatePollingDeadline(nil, now.Add(time.Minute), now.Add(time.Minute), true)
	if !feed.nextPollAt.Equal(now.Add(2 * time.Minute)) {
		t.Fatal("304 extended absolute Expires time")
	}
}

func TestDirectFeedMalformedVersionCanRecover(t *testing.T) {
	var hits int
	client := &http.Client{Transport: directNewsHTTPTestTransport(func(req *http.Request) (*http.Response, error) {
		hits++
		status, body := 200, "<rss><channel>"
		if hits > 1 {
			if req.Header.Get("If-None-Match") == `"new"` {
				status, body = 304, ""
			} else {
				body = `<rss><channel><item><title>Recovered headline</title><link>https://example.test/story</link></item></channel></rss>`
			}
		}
		return &http.Response{StatusCode: status, Header: http.Header{"Etag": {`"new"`}, "Last-Modified": {"Thu, 08 Oct 2026 12:00:00 GMT"}}, Body: io.NopCloser(strings.NewReader(body)), Request: req}, nil
	})}
	svc := NewMarketDataService(nil, nil, nil, client, MarketNewsOptions{})
	feed := &newsFeedState{Name: "recovery-test", URL: "https://example.test/feed", ETag: `"old"`}
	if _, _, err := svc.fetchDirectFeed(context.Background(), feed); err == nil {
		t.Fatal("malformed first version did not fail")
	}
	items, unchanged, err := svc.fetchDirectFeed(context.Background(), feed)
	if err != nil || unchanged || len(items) != 1 || items[0].Headline != "Recovered headline" || feed.ETag != `"new"` {
		t.Fatalf("new version was skipped after a parse failure: items=%+v unchanged=%v err=%v feed=%+v", items, unchanged, err, feed)
	}
}

func TestDirectFeedSuccessfulValidatorTransitions(t *testing.T) {
	for _, tc := range []struct {
		name         string
		status       int
		body         string
		etag, lm     string
		wantETag     string
		wantModified string
	}{
		{"valid RSS commits", 200, `<rss><channel><item><title>News</title></item></channel></rss>`, `"new"`, "Thu, 08 Oct 2026 12:00:00 GMT", `"new"`, "Thu, 08 Oct 2026 12:00:00 GMT"},
		{"valid empty RSS commits", 200, `<rss><channel></channel></rss>`, `"empty"`, "", `"empty"`, ""},
		{"valid Atom commits", 200, `<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>News</title></entry></feed>`, `"atom"`, "", `"atom"`, ""},
		{"missing validators clears old", 200, `<rss><channel></channel></rss>`, "", "", "", ""},
		{"304 retains accepted validators", 304, "", `"unexpected"`, "", `"old"`, "Wed, 07 Oct 2026 12:00:00 GMT"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			client := &http.Client{Transport: directNewsHTTPTestTransport(func(req *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: tc.status, Header: http.Header{"Etag": {tc.etag}, "Last-Modified": {tc.lm}}, Body: io.NopCloser(strings.NewReader(tc.body)), Request: req}, nil
			})}
			svc := NewMarketDataService(nil, nil, nil, client, MarketNewsOptions{})
			feed := &newsFeedState{Name: "success-test", URL: "https://example.test/feed", ETag: `"old"`, LastModified: "Wed, 07 Oct 2026 12:00:00 GMT"}
			if _, unchanged, err := svc.fetchDirectFeed(context.Background(), feed); err != nil || unchanged != (tc.status == 304) {
				t.Fatalf("accepted response failed: unchanged=%v err=%v", unchanged, err)
			}
			if feed.ETag != tc.wantETag || feed.LastModified != tc.wantModified {
				t.Fatalf("validators %+v, want %s / %s", feed, tc.wantETag, tc.wantModified)
			}
		})
	}
}

func TestSyndicationFeedCharsetHandling(t *testing.T) {
	for _, tc := range []struct {
		name, body, want string
		wantError        bool
	}{
		{"Latin-1 RSS", "<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?><rss><channel><item><title>Oil caf\xe9 prices rise</title></item></channel></rss>", "Oil café prices rise", false},
		{"Latin-1 Atom", "<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?><feed><entry><title>Oil caf\xe9 prices rise</title></entry></feed>", "Oil café prices rise", false},
		{"Latin-1 alias", "<?xml version=\"1.0\" encoding=\"latin1\"?><rss><channel><item><title>caf\xe9</title></item></channel></rss>", "café", false},
		{"ASCII declaration", `<?xml version="1.0" encoding="US-ASCII"?><rss><channel><item><title>Oil prices rise</title></item></channel></rss>`, "Oil prices rise", false},
		{"UTF-8 unchanged", `<?xml version="1.0" encoding="UTF-8"?><rss><channel><item><title>Oil café prices rise</title></item></channel></rss>`, "Oil café prices rise", false},
		{"unsupported encoding", `<?xml version="1.0" encoding="not-real"?><rss><channel/></rss>`, "", true},
		{"invalid ASCII byte", "<?xml version=\"1.0\" encoding=\"US-ASCII\"?><rss><channel><item><title>caf\xe9</title></item></channel></rss>", "", true},
		{"malformed Latin-1 XML", `<?xml version="1.0" encoding="ISO-8859-1"?><rss><channel>`, "", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			items, err := parseSyndicationFeed([]byte(tc.body), "test")
			if tc.wantError {
				if err == nil {
					t.Fatal("invalid encoded feed accepted")
				}
				return
			}
			if err != nil || len(items) != 1 || items[0].Headline != tc.want {
				t.Fatalf("decoded items=%+v err=%v, want %q", items, err, tc.want)
			}
		})
	}
}
