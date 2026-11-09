package http

import (
	"net/http"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/services"
)

type BotHandler struct {
	botService *services.BotService
}

func NewBotHandler(botService *services.BotService) *BotHandler {
	return &BotHandler{botService: botService}
}

func (h *BotHandler) Start(c *gin.Context) {
	var req models.BotStartRequest
	if !bindJSON(c, &req) {
		return
	}

	identity, ok := captureSigningSession(c)
	if !ok {
		return
	}
	status, err := h.botService.Start(c.Request.Context(), identity.PrivateKey, req)
	if err != nil {
		respondError(c, http.StatusBadRequest, err)
		return
	}

	c.JSON(http.StatusOK, status)
}

func (h *BotHandler) Stop(c *gin.Context) {
	identity, ok := captureSigningSession(c)
	if !ok {
		return
	}
	h.botService.Stop(c.Request.Context(), identity.PrivateKey)
	status := h.botService.Status()
	if status.Stopping {
		c.JSON(http.StatusAccepted, status)
		return
	}
	c.JSON(http.StatusOK, status)
}

func (h *BotHandler) Status(c *gin.Context) {
	c.JSON(http.StatusOK, h.botService.Status())
}
