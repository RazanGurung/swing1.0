package main

import (
	"bytes"
	"compress/gzip"
	"io"
	"net/http"
	"sync"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/middleware"
)

var candleGzipWriters = sync.Pool{New: func() any {
	w, _ := gzip.NewWriterLevel(io.Discard, gzip.BestSpeed)
	return w
}}

// Compress only public candle arrays; provenance and exact decimal payloads
// survive unchanged. Streaming sockets and private account responses are separate.
func writeCandleData(c *gin.Context, payload []byte) {
	middleware.AddVary(c.Writer.Header(), "Accept-Encoding")
	quality := encodingQualities(c.GetHeader("Accept-Encoding"))
	encoded, identity := quality("gzip"), quality("identity")
	if encoded <= 0 && identity <= 0 {
		c.Status(http.StatusNotAcceptable)
		return
	}
	if encoded > 0 && (identity <= 0 || encoded >= identity && len(payload) >= 1024) {
		var buffer bytes.Buffer
		w := candleGzipWriters.Get().(*gzip.Writer)
		w.Reset(&buffer)
		_, writeErr := w.Write(payload)
		closeErr := w.Close()
		w.Reset(io.Discard)
		candleGzipWriters.Put(w)
		if writeErr == nil && closeErr == nil {
			c.Header("Content-Encoding", "gzip")
			c.Data(http.StatusOK, "application/json", buffer.Bytes())
			return
		}
		if identity <= 0 {
			c.Status(http.StatusInternalServerError)
			return
		}
	}
	c.Data(http.StatusOK, "application/json", payload)
}
