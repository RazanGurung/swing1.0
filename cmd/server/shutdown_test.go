package main

import (
	"context"
	"errors"
	"reflect"
	"testing"
)

func TestServerDrainKeepsApplicationAliveUntilBotAndHTTPStop(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var steps []string
	checkAlive := func(step string) {
		t.Helper()
		if ctx.Err() != nil {
			t.Fatalf("app canceled before %s", step)
		}
		steps = append(steps, step)
	}
	drain := serverDrain{
		stopBot:          func(context.Context) { checkAlive("bot") },
		stopHTTP:         func(context.Context) error { checkAlive("http"); return errors.New("drain timeout") },
		cancelApp:        cancel,
		stopMarket:       func() { steps = append(steps, "market") },
		stopUser:         func() { steps = append(steps, "user") },
		stopLiquidations: func() { steps = append(steps, "liquidations") },
		saveSnapshot: func() error {
			if ctx.Err() == nil {
				t.Fatal("snapshot saved before app shutdown")
			}
			steps = append(steps, "snapshot")
			return nil
		},
	}
	drain.run()
	if want := []string{"bot", "http", "market", "user", "liquidations", "snapshot"}; !reflect.DeepEqual(steps, want) {
		t.Fatalf("shutdown steps = %v, want %v", steps, want)
	}
}

func TestServerDrainHandlesStartupBeforeFeedsAndSnapshot(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	serverDrain{
		stopBot:   func(context.Context) {},
		stopHTTP:  func(context.Context) error { return nil },
		cancelApp: cancel,
	}.run()
	if ctx.Err() == nil {
		t.Fatal("incomplete startup did not cancel app")
	}
}
