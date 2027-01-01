package main

import "github.com/gin-gonic/gin"

// uncachedErrorWriter stops an error response under an immutable prefix from inheriting the one-year immutable Cache-Control the handler sets before the
// response is known. Without it a 404 for a chunk that a newer release removed could itself be cached by a browser and outlive the fix.
type uncachedErrorWriter struct{ gin.ResponseWriter }

func (w *uncachedErrorWriter) WriteHeader(code int) {
	if code >= 400 {
		w.Header().Set("Cache-Control", "no-store")
	}
	w.ResponseWriter.WriteHeader(code)
}
