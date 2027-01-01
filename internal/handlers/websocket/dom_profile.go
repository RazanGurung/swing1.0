package websocket

import (
	"errors"
	"log"
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
	"hyperliquid-go/internal/infrastructure/domprofile"
)

// SetDOMProfiles is installed before the market runtime starts. Persisted
// collector leases own trades only; browser book/candle refs remain independent.
func (m *WebSocketManager) SetDOMProfiles(store *domprofile.Store) {
	m.profiles = store
	m.profileLeases = map[string]bool{}
	if store == nil {
		return
	}
	m.MarketSubMu.Lock()
	defer m.MarketSubMu.Unlock()
	wanted := store.Desired()
	if err := store.SetDesired(wanted, time.Now().UnixMilli()); err != nil {
		log.Printf("DOM profile collection restore failed: %v", err)
		return
	}
	for _, coin := range wanted {
		if m.marketSubscriptionCountLocked() >= maxMarketSubscriptions {
			break
		}
		m.profileLeases[coin] = true
		m.incrementTradeRef(coin, func(string, map[string]interface{}) {})
	}
	// Ref admission and restored intent agree even if a future budget is lower.
	if len(m.profileLeases) != len(wanted) {
		_ = store.SetDesired(mapKeys(m.profileLeases), time.Now().UnixMilli())
	}
}

// Caller holds MarketSubMu and has validated the live socket/generation. Every
// new lease is already an admitted browser trade feed, costing zero extra
// unique subscriptions. A final browser disconnect does not release the lease.
func (m *WebSocketManager) syncProfileLeasesLocked(active string, requested []string, accepted map[string]bool, writeSub func(string, map[string]interface{})) string {
	if m.profiles == nil || requested == nil {
		return ""
	}
	desired := []string{}
	seen := map[string]bool{}
	for _, coin := range append([]string{active}, requested...) {
		if accepted[coin] && domprofile.ValidCoin(coin) && !seen[coin] && len(desired) < domprofile.MaxLeases {
			desired = append(desired, coin)
			seen[coin] = true
		}
	}
	if err := m.profiles.SetDesired(desired, time.Now().UnixMilli()); err != nil {
		return err.Error()
	}
	for coin := range m.profileLeases {
		if !seen[coin] {
			m.decrementTradeRef(coin, writeSub)
			delete(m.profileLeases, coin)
		}
	}
	for _, coin := range desired {
		if !m.profileLeases[coin] {
			m.incrementTradeRef(coin, writeSub)
			m.profileLeases[coin] = true
		}
	}
	return ""
}

func profileError(c *gin.Context, err error) {
	status := http.StatusServiceUnavailable
	if errors.Is(err, domprofile.ErrResetPolicy) {
		status = http.StatusBadRequest
	}
	if errors.Is(err, domprofile.ErrMissing) {
		status = http.StatusNotFound
	}
	if errors.Is(err, domprofile.ErrConflict) {
		status = http.StatusConflict
	}
	if errors.Is(err, domprofile.ErrCapacity) {
		status = http.StatusInsufficientStorage
	}
	c.JSON(status, gin.H{"error": err.Error()})
}

func (m *WebSocketManager) DOMProfileResetPolicyHandler(c *gin.Context) {
	if m.profiles == nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "DOM profile storage unavailable"})
		return
	}
	if c.Request.Method == http.MethodGet {
		c.JSON(http.StatusOK, m.profiles.ResetPolicy())
		return
	}
	var req struct {
		Mode     string `json:"mode"`
		Revision uint64 `json:"revision"`
	}
	if c.ShouldBindJSON(&req) != nil || req.Revision == 0 {
		c.JSON(http.StatusBadRequest, gin.H{"error": "reset mode and current revision required"})
		return
	}
	policy, err := m.profiles.SetResetPolicy(req.Mode, req.Revision, time.Now().UnixMilli())
	if err != nil {
		profileError(c, err)
		return
	}
	c.JSON(http.StatusOK, policy)
}
func (m *WebSocketManager) DOMProfileHandler(c *gin.Context) {
	if m.profiles == nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "DOM profile storage unavailable"})
		return
	}
	coin := c.Query("coin")
	if !domprofile.ValidCoin(coin) {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid coin"})
		return
	}
	revision, _ := strconv.ParseUint(c.Query("revision"), 10, 64)
	profile, err := m.profiles.SnapshotSince(coin, c.Query("profileId"), revision, time.Now().UnixMilli())
	if err != nil {
		profileError(c, err)
		return
	}
	c.JSON(http.StatusOK, profile)
}
func (m *WebSocketManager) DOMProfileResetHandler(c *gin.Context) {
	if m.profiles == nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "DOM profile storage unavailable"})
		return
	}
	var req struct {
		Coin string `json:"coin"`
		ID   string `json:"profileId"`
	}
	if c.ShouldBindJSON(&req) != nil || !domprofile.ValidCoin(req.Coin) || len(req.ID) > 120 || req.ID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "coin and current profileId required"})
		return
	}
	profile, err := m.profiles.Reset(req.Coin, req.ID, time.Now().UnixMilli())
	if err != nil {
		profileError(c, err)
		return
	}
	c.JSON(http.StatusOK, profile)
}
