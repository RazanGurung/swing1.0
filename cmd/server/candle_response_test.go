package main

import (
	"bytes"
	"compress/gzip"
	"io"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestCandleCompressionPreservesPayloadAndProof(t *testing.T) {
	payload := []byte("[" + strings.Repeat(`{"o":"0.000000000123456789","h":"2","l":"0.0000000001","c":"1","v":"123.4500","cvdDelta":-12.25},`, 1000) + "null]")
	for _, tt := range []struct {
		accept   string
		status   int
		encoding string
	}{
		{"gzip, br", 200, "gzip"}, {"gzip;q=0", 200, ""},
		{"gzip;q=0.5, identity;q=1", 200, ""}, {"GZIP;q=1, identity;q=0", 200, "gzip"},
		{"*;q=0", 406, ""}, {"gzip;q=bogus, identity;q=0", 406, ""}, {"", 200, ""},
	} {
		t.Run(tt.accept, func(t *testing.T) {
			w := httptest.NewRecorder()
			c, _ := gin.CreateTestContext(w)
			c.Request = httptest.NewRequest("POST", "/api/chart-candles", nil)
			c.Request.Header.Set("Accept-Encoding", tt.accept)
			c.Header("X-PEZ-Candle-Verified-Through", "1791439200000")
			c.Header("Vary", "Origin")
			writeCandleData(c, payload)
			c.Writer.WriteHeaderNow()
			if w.Code != tt.status || w.Header().Get("Content-Encoding") != tt.encoding {
				t.Fatalf("status=%d headers=%v", w.Code, w.Header())
			}
			vary := strings.Join(w.Header().Values("Vary"), ",")
			if w.Header().Get("X-PEZ-Candle-Verified-Through") != "1791439200000" || !strings.Contains(vary, "Origin") || !strings.Contains(vary, "Accept-Encoding") {
				t.Fatal(w.Header())
			}
			if tt.status != 200 {
				return
			}
			decoded := w.Body.Bytes()
			if tt.encoding == "gzip" {
				if len(decoded) >= len(payload)/2 {
					t.Fatalf("ineffective compression: %d/%d", len(decoded), len(payload))
				}
				reader, err := gzip.NewReader(bytes.NewReader(decoded))
				if err != nil {
					t.Fatal(err)
				}
				decoded, err = io.ReadAll(reader)
				if err != nil {
					t.Fatal(err)
				}
				reader.Close()
			}
			if !bytes.Equal(decoded, payload) {
				t.Fatal("candle bytes changed")
			}
		})
	}
}
