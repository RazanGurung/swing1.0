package http

import (
	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/signingsession"
	"net/http"
)

func captureSigningSession(c *gin.Context) (signingsession.Identity, bool) {
	identity, err := signingsession.Capture(c.GetHeader("X-PEZ-Session"), c.GetHeader("X-PEZ-Account"))
	if err != nil {
		c.AbortWithStatusJSON(http.StatusConflict, gin.H{"error": err.Error()})
		return signingsession.Identity{}, false
	}
	c.Request = c.Request.WithContext(signingsession.WithIdentity(c.Request.Context(), identity))
	return identity, true
}
