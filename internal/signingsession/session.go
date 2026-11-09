// Package signingsession captures the managed signer and its funded owner as
// one immutable execution identity. Browser tokens are invalidated on every
// activation, including selecting the same account again.
package signingsession

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"strings"
	"sync"
)

type Identity struct {
	PrivateKey string
	Account    string
	ID         string
}

var state struct {
	sync.RWMutex
	identity Identity
}

func Activate(privateKey, account string) (Identity, error) {
	var token [16]byte
	if _, err := rand.Read(token[:]); err != nil {
		return Identity{}, err
	}
	identity := Identity{PrivateKey: privateKey, Account: strings.ToLower(strings.TrimSpace(account)), ID: hex.EncodeToString(token[:])}
	if identity.PrivateKey == "" || identity.Account == "" {
		return Identity{}, fmt.Errorf("signer and funded account are required")
	}
	state.Lock()
	state.identity = identity
	state.Unlock()
	return identity, nil
}

func Clear() {
	state.Lock()
	state.identity = Identity{}
	state.Unlock()
}

func Current() Identity {
	state.RLock()
	defer state.RUnlock()
	return state.identity
}

func Capture(id, account string) (Identity, error) {
	state.RLock()
	defer state.RUnlock()
	identity := state.identity
	if id == "" || identity.ID == "" || identity.ID != id || !strings.EqualFold(strings.TrimSpace(account), identity.Account) {
		return Identity{}, fmt.Errorf("signing session changed; reconnect the account before submitting")
	}
	return identity, nil
}

type contextKey struct{}

func WithIdentity(ctx context.Context, identity Identity) context.Context {
	return context.WithValue(ctx, contextKey{}, identity)
}

func FromContext(ctx context.Context) (Identity, bool) {
	identity, ok := ctx.Value(contextKey{}).(Identity)
	return identity, ok
}
