package middleware

import (
	_ "embed"
	"encoding/json"
)

//go:embed api-route-policy.json
var apiRoutePolicyJSON []byte

type APIOperation struct {
	Method         string `json:"method"`
	Route          string `json:"route"`
	AuditIntercept bool   `json:"auditIntercept"`
}

// APIOperations is the common method-aware token and browser audit inventory.
func APIOperations() []APIOperation {
	var operations []APIOperation
	if err := json.Unmarshal(apiRoutePolicyJSON, &operations); err != nil {
		panic(err)
	}
	return operations
}
func ProtectedAPIRoutes() RoutePolicy {
	policy := make(RoutePolicy)
	for _, operation := range APIOperations() {
		policy[RouteMethod{Method: operation.Method, Route: operation.Route}] = struct{}{}
	}
	return policy
}
