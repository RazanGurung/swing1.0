package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

type proxyResponseTransport func(*http.Request) (*http.Response, error)

func (fn proxyResponseTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	return fn(req)
}

type proxyFailedBody struct{ body string }

func (b *proxyFailedBody) Read(p []byte) (int, error) {
	n := copy(p, b.body)
	b.body = ""
	return n, io.ErrUnexpectedEOF
}
func (*proxyFailedBody) Close() error { return nil }

func TestProxyHLRejectsIncompleteResponsesWithoutCaching(t *testing.T) {
	gin.SetMode(gin.TestMode)
	oldClient := httpClient
	defer func() { httpClient = oldClient }()
	for _, tc := range []struct {
		name, body string
		readError  bool
		status     int
	}{
		{"truncated", `[{"name":"BTC"}`, false, http.StatusBadGateway},
		{"valid-json-with-read-error", `[]`, true, http.StatusBadGateway},
		{"valid", `[]`, false, http.StatusOK},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			httpClient = &http.Client{Transport: proxyResponseTransport(func(req *http.Request) (*http.Response, error) {
				calls++
				body := io.NopCloser(strings.NewReader(tc.body))
				if tc.readError {
					body = &proxyFailedBody{body: tc.body}
				}
				return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: body}, nil
			})}
			r := gin.New()
			r.POST("/api/hl", proxyHL)
			payload, err := json.Marshal(map[string]string{"type": "metaAndAssetCtxs", "dex": "response-test-" + tc.name})
			if err != nil {
				t.Fatal(err)
			}
			requestBody := string(payload)
			defer func() {
				proxyInfoCacheMu.Lock()
				delete(proxyInfoCache, requestBody)
				proxyInfoCacheMu.Unlock()
			}()
			for i := 0; i < 2; i++ {
				req := httptest.NewRequest(http.MethodPost, "/api/hl", bytes.NewBufferString(requestBody))
				req.Header.Set("Content-Type", "application/json")
				w := httptest.NewRecorder()
				r.ServeHTTP(w, req)
				if w.Code != tc.status {
					t.Fatalf("status=%d want %d: %s", w.Code, tc.status, w.Body.String())
				}
			}
			wantCalls := 2
			if tc.status == http.StatusOK {
				wantCalls = 1
			}
			if calls != wantCalls {
				t.Fatalf("upstream calls=%d want %d", calls, wantCalls)
			}
		})
	}
}
