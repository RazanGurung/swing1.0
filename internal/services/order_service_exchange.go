package services

import (
	"encoding/json"
	"math"
	"strings"

	"hyperliquid-go/internal/domain/models"
)

func extractAcceptedOid(result interface{}) int64 {
	root := resultToMap(result)
	if root == nil {
		return 0
	}
	if extractOrderError(result) != "" {
		return 0
	}
	for _, envelope := range []map[string]interface{}{root, orderResponseMap(root)} {
		if data, ok := envelope["data"].(map[string]interface{}); ok {
			if statuses, present := data["statuses"]; present {
				rows, ok := statuses.([]interface{})
				if !ok || len(rows) != 1 {
					return 0
				}
			}
		}
	}

	if oid := extractNestedOid(root); oid > 0 {
		return oid
	}

	if resp, ok := root["response"].(map[string]interface{}); ok {
		if oid := extractNestedOid(resp); oid > 0 {
			return oid
		}
		if data, ok := resp["data"].(map[string]interface{}); ok {
			if statuses, ok := data["statuses"].([]interface{}); ok && len(statuses) > 0 {
				if first, ok := statuses[0].(map[string]interface{}); ok {
					if oid := extractNestedOid(first); oid > 0 {
						return oid
					}
				}
			}
		}
	}

	if data, ok := root["data"].(map[string]interface{}); ok {
		if statuses, ok := data["statuses"].([]interface{}); ok && len(statuses) > 0 {
			if first, ok := statuses[0].(map[string]interface{}); ok {
				return extractNestedOid(first)
			}
		}
	}

	return 0
}

func resultToMap(raw interface{}) map[string]interface{} {
	if raw == nil {
		return nil
	}
	if m, ok := raw.(map[string]interface{}); ok {
		return m
	}
	body, err := json.Marshal(raw)
	if err != nil {
		return nil
	}
	var root map[string]interface{}
	if err := json.Unmarshal(body, &root); err != nil {
		return nil
	}
	return root
}

func extractNestedOid(data map[string]interface{}) int64 {
	switch value := data["oid"].(type) {
	case float64:
		if value > 0 && value <= 9007199254740991 && value == math.Trunc(value) {
			return int64(value)
		}
	case int64:
		if value > 0 {
			return value
		}
	case int:
		if value > 0 {
			return int64(value)
		}
	}

	if resting, ok := data["resting"].(map[string]interface{}); ok {
		return extractNestedOid(resting)
	}
	if filled, ok := data["filled"].(map[string]interface{}); ok {
		return extractNestedOid(filled)
	}
	if order, ok := data["order"].(map[string]interface{}); ok {
		return extractNestedOid(order)
	}
	return 0
}

func normalizeExchangeOrderResult(raw interface{}, latencyMs int64) models.CanonicalOrderResult {
	oid := extractAcceptedOid(raw)
	if oid <= 0 {
		errMsg := extractOrderError(raw)
		ambiguous := errMsg == ""
		if errMsg == "" {
			errMsg = "order not confirmed by exchange"
		}
		return models.CanonicalOrderResult{Error: errMsg, Ambiguous: ambiguous, LatencyMs: latencyMs}
	}
	return models.CanonicalOrderResult{
		Accepted:  true,
		Oid:       oid,
		Filled:    extractFilledFromResult(raw),
		LatencyMs: latencyMs,
	}
}

func normalizeExchangeBulkStatus(status interface{}, latencyMs int64) models.CanonicalOrderResult {
	m, ok := status.(map[string]interface{})
	if !ok || m == nil {
		return models.CanonicalOrderResult{Error: "empty status", Ambiguous: true, LatencyMs: latencyMs}
	}
	if errText, _ := m["error"].(string); errText != "" {
		return models.CanonicalOrderResult{Error: errText, LatencyMs: latencyMs}
	}
	oid := extractNestedOid(m)
	if oid <= 0 {
		return models.CanonicalOrderResult{Error: "order not accepted", Ambiguous: true, LatencyMs: latencyMs}
	}
	var filled interface{}
	if f, ok := m["filled"]; ok {
		filled = f
	}
	return models.CanonicalOrderResult{
		Accepted:  true,
		Oid:       oid,
		Filled:    filled,
		LatencyMs: latencyMs,
	}
}

func extractOrderError(raw interface{}) string {
	root := resultToMap(raw)
	if root == nil {
		return ""
	}
	if root["status"] == "err" {
		if message, ok := root["response"].(string); ok && strings.TrimSpace(message) != "" {
			return message
		}
		return "exchange rejected order"
	}
	if data, ok := root["data"].(map[string]interface{}); ok {
		if statuses, ok := data["statuses"].([]interface{}); ok && len(statuses) > 0 {
			if status, ok := statuses[0].(map[string]interface{}); ok {
				if message, ok := status["error"].(string); ok && message != "" {
					return message
				}
			}
		}
	}

	if errText, ok := root["error"].(string); ok && errText != "" {
		return errText
	}
	if resp, ok := root["response"].(map[string]interface{}); ok {
		if errText, ok := resp["error"].(string); ok && errText != "" {
			return errText
		}
		if data, ok := resp["data"].(map[string]interface{}); ok {
			if statuses, ok := data["statuses"].([]interface{}); ok && len(statuses) > 0 {
				if first, ok := statuses[0].(map[string]interface{}); ok {
					if errText, ok := first["error"].(string); ok && errText != "" {
						return errText
					}
				}
			}
		}
	}
	return ""
}

func extractFilledFromResult(raw interface{}) interface{} {
	root := resultToMap(raw)
	for _, envelope := range []map[string]interface{}{root, orderResponseMap(root)} {
		if filled, ok := envelope["filled"]; ok {
			return filled
		}
		if data, ok := envelope["data"].(map[string]interface{}); ok {
			if rows, ok := data["statuses"].([]interface{}); ok && len(rows) == 1 {
				if row, ok := rows[0].(map[string]interface{}); ok {
					return row["filled"]
				}
			}
		}
	}
	return nil
}

func orderResponseMap(root map[string]interface{}) map[string]interface{} {
	response, _ := root["response"].(map[string]interface{})
	return response
}
