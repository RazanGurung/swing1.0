package exchange

import (
	"context"
	"errors"
	"io"
	"net/http"
	"testing"
)

type incompleteInfoBody struct{ sent bool }

func (b *incompleteInfoBody) Read(p []byte) (int, error) {
	if b.sent {
		return 0, io.EOF
	}
	b.sent = true
	return copy(p, `[]`), io.ErrUnexpectedEOF
}
func (*incompleteInfoBody) Close() error { return nil }

func TestInfoReadFailureCannotBecomeSuccessfulResponse(t *testing.T) {
	oldDelays := infoRetryDelays
	infoRetryDelays = nil
	defer func() { infoRetryDelays = oldDelays }()
	adapter := NewHyperliquidAdapter()
	adapter.httpClient = &http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: &incompleteInfoBody{}}, nil
	})}
	body, err := adapter.postInfoWithRetry(context.Background(), "https://example.test", map[string]interface{}{"type": "frontendOpenOrders"})
	if !errors.Is(err, io.ErrUnexpectedEOF) || body != nil {
		t.Fatalf("body=%q err=%v, want a failed read", body, err)
	}
}
