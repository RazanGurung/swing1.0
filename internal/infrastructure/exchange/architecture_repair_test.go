package exchange

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/ethereum/go-ethereum/crypto"
	"hyperliquid-go/internal/domain/models"
	"hyperliquid-go/internal/infrastructure/signing"
	"net/http"
	"os"
	"testing"
)

func TestWireIntegerZeros(t *testing.T) {
	for _, n := range []float64{10, 20, 100, 1000} {
		if got := formatWireSize(n, 0); got != fmt.Sprint(n) {
			t.Fatalf("%g became %s", n, got)
		}
	}
	if got := formatPerpWirePrice(100, 6); got != "100" {
		t.Fatal(got)
	}
	if got := trimNumericString("10.2000"); got != "10.2" {
		t.Fatal(got)
	}
}
func TestCancelUnresolvedAssetFailsBeforeSigning(t *testing.T) {
	adapter := NewHyperliquidAdapter()
	adapter.httpClient = &http.Client{Transport: roundTripFunc(func(req *http.Request) (*http.Response, error) {
		if req.URL.Path == "/exchange" {
			t.Fatal("signed incomplete batch")
		}
		return nil, fmt.Errorf("metadata unavailable")
	})}
	ids, err := adapter.BulkCancelOrders(context.Background(), goldenTestKey, []models.CancelEntry{{Coin: "BTC", Oid: 101}}, false)
	if err == nil || len(ids) != 0 {
		t.Fatalf("ids=%v err=%v", ids, err)
	}
}
func TestExportSigningParity(t *testing.T) {
	key, err := crypto.HexToECDSA(goldenTestKey)
	if err != nil {
		t.Fatal(err)
	}
	var cases []map[string]interface{}
	for _, fx := range goldenFixtures() {
		for _, variant := range []struct {
			name    string
			mainnet bool
			expiry  *int64
		}{
			{"mainnet", true, nil}, {"testnet", false, nil}, {"expiring", true, &goldenExpiresAfter},
		} {
			sig, err := signing.SignL1Action(key, fx.action, "", goldenNonce, variant.expiry, variant.mainnet)
			if err != nil {
				t.Fatal(err)
			}
			action, err := json.Marshal(fx.action)
			if err != nil {
				t.Fatal(err)
			}
			cases = append(cases, map[string]interface{}{"name": fx.name, "variant": variant.name, "action": json.RawMessage(action),
				"mainnet": variant.mainnet, "nonce": goldenNonce, "expiresAfter": variant.expiry, "signature": sig})
		}
	}
	path := os.Getenv("PEZ_AUDIT_SIGNING_OUT")
	if path == "" {
		t.Skip("Set PEZ_AUDIT_SIGNING_OUT for offline parity export")
	}
	body, err := json.MarshalIndent(cases, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, append(body, '\n'), 0600); err != nil {
		t.Fatal(err)
	}
	t.Logf("Exported %d offline signature cases with a public throwaway key", len(cases))
}
