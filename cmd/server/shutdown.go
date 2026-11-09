package main

import (
	"context"
	"log"
	"time"
)

// Optional steps are registered only after their resource has started. In
// particular, an unstarted WebSocket loop cannot acknowledge a stop request.
type serverDrain struct {
	stopBot          func(context.Context)
	stopHTTP         func(context.Context) error
	cancelApp        context.CancelFunc
	stopMarket       func()
	stopUser         func()
	stopLiquidations func()
	saveSnapshot     func() error
}

func (s serverDrain) run() {
	startupReady.Store(false)
	log.Println("Shutting down server...")
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	// Bot cleanup needs the application context; cancel it only after draining.
	s.stopBot(ctx)
	if err := s.stopHTTP(ctx); err != nil {
		log.Printf("Shutdown error: %v", err)
	}
	s.cancelApp()
	for _, stop := range []func(){s.stopMarket, s.stopUser, s.stopLiquidations} {
		if stop != nil {
			stop()
		}
	}
	// Save only after restore has completed and feeds have stopped.
	if s.saveSnapshot != nil {
		if err := s.saveSnapshot(); err != nil {
			log.Printf("candle snapshot save failed: %v", err)
		}
	}
	log.Println("✓ Server shutdown complete")
}
