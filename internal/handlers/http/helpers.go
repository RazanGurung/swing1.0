package http

import (
	"context"
	"errors"
	"net/http"
	"strings"

	domainerrors "hyperliquid-go/internal/domain/errors"

	"github.com/gin-gonic/gin"
)

// bindJSON binds the request body into req. On error, it writes a 400
// response in the standard {"error": msg} shape and returns false.
func bindJSON(c *gin.Context, req any) bool {
	if err := c.ShouldBindJSON(req); err != nil {
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			c.JSON(http.StatusRequestEntityTooLarge, gin.H{"error": "request body too large"})
			return false
		}
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return false
	}
	return true
}

// respondError writes a JSON error response in the standard {"error": msg} shape.
func respondError(c *gin.Context, status int, err error) {
	c.JSON(status, gin.H{"error": err.Error()})
}

func classifyServiceErrorStatus(err error) int {
	if err == nil {
		return http.StatusOK
	}
	if errors.Is(err, domainerrors.ErrRateLimitExceeded) {
		return http.StatusTooManyRequests
	}
	if errors.Is(err, domainerrors.ErrInvalidCoin) ||
		errors.Is(err, domainerrors.ErrInvalidSize) ||
		errors.Is(err, domainerrors.ErrInvalidPrivateKey) ||
		errors.Is(err, domainerrors.ErrInvalidPrivateKeyFormat) ||
		strings.Contains(err.Error(), "TWAP duration must be") {
		return http.StatusBadRequest
	}
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
		return http.StatusGatewayTimeout
	}
	return http.StatusInternalServerError
}

func respondServiceError(c *gin.Context, err error) {
	respondError(c, classifyServiceErrorStatus(err), err)
}

// respondStatusOK writes the standard {"status": "ok"} 200 response.
func respondStatusOK(c *gin.Context) {
	c.JSON(http.StatusOK, gin.H{"status": "ok"})
}
