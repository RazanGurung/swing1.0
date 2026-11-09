package services

import (
	"context"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"strings"
	"time"

	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/keycache"
	"hyperliquid-go/internal/signingsession"
)

const maxPendingProtection = 128
const maxPendingEvents = 512

func pendingProtectionID(cloid string) int64 {
	sum := sha256.Sum256([]byte(cloid))
	return -int64(binary.BigEndian.Uint64(sum[:8])&0x7ffffffffffffffe) - 1
}

func protectionIntent(req models.OrderRequest) protectionRequest {
	return protectionRequest{PrivateKey: req.PrivateKey, Coin: req.Coin, IsEntryBuy: req.IsBuy,
		TpPct: req.TpPct, SlPct: req.SlPct, Mainnet: req.Mainnet, Testnet: req.Testnet,
		CreatedAt: time.Now(), EntryCloid: req.Cloid}
}

// beginProtection durably records intent before any entry network dispatch.
func (s *OrderService) beginProtection(account string, req models.OrderRequest) error {
	if req.TpPct <= 0 && req.SlPct <= 0 {
		return nil
	}
	key := normalizeRuntimeAccount(account)
	s.protectMu.Lock()
	defer s.protectMu.Unlock()
	if s.protectionByID[key] == nil {
		s.protectionByID[key] = make(map[int64]protectionRequest)
	}
	count := 0
	for oid, entry := range s.protectionByID[key] {
		if entry.EntryCloid == req.Cloid {
			return fmt.Errorf("protected entry already submitted; reconcile its client order ID")
		}
		if oid < 0 {
			count++
		}
	}
	if count >= maxPendingProtection {
		return fmt.Errorf("pending protection reconciliation capacity reached")
	}
	oid := pendingProtectionID(req.Cloid)
	if _, exists := s.protectionByID[key][oid]; exists {
		return fmt.Errorf("pending protection identity collision")
	}
	entry := protectionIntent(req)
	entry.Dispatching = true
	s.protectionByID[key][oid] = entry
	if err := s.savePendingProtectionLocked(); err != nil {
		delete(s.protectionByID[key], oid)
		return fmt.Errorf("entry dispatch blocked by protection persistence failure: %w", err)
	}
	return nil
}

func (s *OrderService) finishProtectionDispatch(account string, req models.OrderRequest, ambiguous bool) {
	key := normalizeRuntimeAccount(account)
	s.protectMu.Lock()
	defer s.protectMu.Unlock()
	oid := pendingProtectionID(req.Cloid)
	if entry, ok := s.protectionByID[key][oid]; ok {
		if ambiguous {
			entry.Dispatching = false
			s.protectionByID[key][oid] = entry
		} else {
			delete(s.protectionByID[key], oid)
		}
		s.savePendingProtectionLocked()
	}
}

// Unmatched fills are retained only while this account has a matching pending
// entry. The bounded buffer is durable; overflow requests a REST fill backfill.
func (s *OrderService) bufferPendingEventLocked(account string, event map[string]interface{}, fill bool) bool {
	changed := false
	coin := stringValue(event["coin"])
	if order, ok := event["order"].(map[string]interface{}); ok {
		coin = stringValue(order["coin"])
	}
	for oid, entry := range s.protectionByID[account] {
		if oid >= 0 || (coin != "" && entry.Coin != coin) {
			continue
		}
		if fill {
			duplicate := false
			for _, existing := range entry.PendingFills {
				if fillDedupeKey(existing) == fillDedupeKey(event) && extractRuntimeNestedOid(existing) == extractRuntimeNestedOid(event) {
					duplicate = true
					break
				}
			}
			if duplicate {
				continue
			}
			if len(entry.PendingFills) < maxPendingEvents {
				entry.PendingFills = append(entry.PendingFills, event)
			} else {
				entry.RecoverFills = true
			}
		} else {
			if len(entry.PendingUpdates) < maxPendingEvents {
				entry.PendingUpdates = append(entry.PendingUpdates, event)
			} else {
				entry.RecoverFills = true
			}
		}
		s.protectionByID[account][oid] = entry
		changed = true
	}
	return changed
}

func matchingProtectionEvents(events []map[string]interface{}, oid int64) []interface{} {
	var matches []interface{}
	for _, event := range events {
		if extractRuntimeNestedOid(event) == oid {
			matches = append(matches, event)
		}
	}
	return matches
}

// Reconciliation by client ID covers lost acknowledgements and process restart.
// An unknown order does not prove rejection and never authorizes replay.
func (s *OrderService) reconcilePendingProtection(ctx context.Context) {
	querier, ok := s.exchange.(interface {
		GetOrderStatus(context.Context, string, string) (map[string]interface{}, error)
	})
	if !ok {
		return
	}
	type work struct {
		account string
		entry   protectionRequest
	}
	var pending []work
	s.protectMu.Lock()
	for account, entries := range s.protectionByID {
		for oid, entry := range entries {
			if oid < 0 && !entry.Dispatching {
				pending = append(pending, work{account, entry})
			}
		}
	}
	s.protectMu.Unlock()
	for _, item := range pending {
		result, err := querier.GetOrderStatus(ctx, item.account, item.entry.EntryCloid)
		if err != nil || result["status"] != "order" {
			continue
		}
		update, _ := result["order"].(map[string]interface{})
		oid := extractRuntimeNestedOid(update)
		if oid <= 0 {
			continue
		}
		req := models.OrderRequest{PrivateKey: item.entry.PrivateKey, Coin: item.entry.Coin, IsBuy: item.entry.IsEntryBuy, TpPct: item.entry.TpPct, SlPct: item.entry.SlPct, Mainnet: item.entry.Mainnet, Testnet: item.entry.Testnet, Cloid: item.entry.EntryCloid}
		s.maybeRegisterProtection(ctx, item.account, req, map[string]interface{}{"resting": map[string]interface{}{"oid": oid}})
		s.ProcessOrderUpdates(item.account, []interface{}{update})
		s.protectMu.Lock()
		if entry, exists := s.protectionByID[item.account][oid]; exists {
			entry.RecoverFills = true
			s.protectionByID[item.account][oid] = entry
			s.savePendingProtectionLocked()
		}
		s.protectMu.Unlock()
	}
}

type protectionWork struct {
	account string
	oid     int64
	tid     string
}

func (s *OrderService) startProtectionWorkers() {
	s.protectionWorkersOnce.Do(func() {
		for i := 0; i < 2; i++ {
			go func() {
				ctx := s.backgroundContext()
				for {
					select {
					case <-ctx.Done():
						return
					case work := <-s.protectionQueue:
						s.protectMu.Lock()
						entry, ok := s.protectionByID[work.account][s.resolveProtectionOidLocked(work.account, work.oid)]
						s.protectMu.Unlock()
						if !ok {
							continue
						}
						req := s.protectionSigningRequest(work.account, entry)
						s.applyAttachAttempt(ctx, work.account, work.oid, work.tid, req)
					}
				}
			}()
		}
	})
}

func (s *OrderService) enqueueProtection(account string, oid int64, tid string) {
	s.startProtectionWorkers()
	select {
	case s.protectionQueue <- protectionWork{account, oid, tid}:
	default: /* persisted work remains eligible for the retry sweep */
	}
}

func (s *OrderService) protectionSigningRequest(account string, entry protectionRequest) models.OrderRequest {
	key := entry.PrivateKey
	if key == "" {
		identity := signingsession.Current()
		if strings.EqualFold(identity.Account, account) {
			key = identity.PrivateKey
		}
		if identity.ID == "" {
			candidate := keycache.GetWithFallback()
			if candidate != "" {
				if owner, err := s.resolveTradingAccount(candidate); err == nil && strings.EqualFold(owner, account) {
					key = candidate
				}
			}
		}
	}
	return models.OrderRequest{PrivateKey: key, Coin: entry.Coin, IsBuy: entry.IsEntryBuy,
		TpPct: entry.TpPct, SlPct: entry.SlPct, Mainnet: entry.Mainnet, Testnet: entry.Testnet}
}

// Fill history is paginated. Retain the recovery flag and cursor if one sweep
// reaches its page budget; the next sweep resumes instead of dropping the tail.
func (s *OrderService) backfillProtectionFills(ctx context.Context) {
	type work struct {
		account string
		oid     int64
		since   int64
	}
	var pending []work
	s.protectMu.Lock()
	for account, entries := range s.protectionByID {
		for oid, entry := range entries {
			if oid > 0 && entry.RecoverFills {
				since := entry.BackfillFrom
				if since == 0 {
					since = entry.CreatedAt.Add(-time.Minute).UnixMilli()
				}
				pending = append(pending, work{account, oid, since})
			}
		}
	}
	s.protectMu.Unlock()
	for _, item := range pending {
		since := item.since
		for page := 0; page < 8; page++ {
			fills, err := s.exchange.GetFills(ctx, item.account, since)
			if err != nil {
				break
			}
			s.EnqueueUserFills(item.account, fills)
			lastTime := since
			for _, raw := range fills {
				if fill, ok := raw.(map[string]interface{}); ok {
					stamp := int64(parseRuntimeFloat(fill["time"]))
					if stamp > lastTime {
						lastTime = stamp
					}
				}
			}
			complete := len(fills) < 500
			s.protectMu.Lock()
			if entry, ok := s.protectionByID[item.account][item.oid]; ok {
				entry.RecoverFills = !complete
				entry.BackfillFrom = lastTime
				s.protectionByID[item.account][item.oid] = entry
				s.savePendingProtectionLocked()
			}
			s.protectMu.Unlock()
			if complete || lastTime <= since {
				break
			}
			// Inclusive timestamp pagination plus trade-ID dedupe preserves boundary fills.
			since = lastTime
		}
	}
}
