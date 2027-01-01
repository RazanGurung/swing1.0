package services

import "hyperliquid-go/internal/ports/cache"

// Zero size decimals is valid metadata, distinct from an absent map entry.
func cachedSizeDecimals(metadata cache.CoinMetadataCache, coin string, fallback int) int {
	if metadata == nil {
		return fallback
	}
	decimals := metadata.GetDecimals(coin)
	if decimals < 0 {
		return fallback
	}
	if membership, ok := metadata.(interface{ Has(string) bool }); ok {
		if membership.Has(coin) {
			return decimals
		}
		return fallback
	}
	if decimals > 0 || metadata.GetMaxLeverage(coin) > 0 {
		return decimals
	}
	return fallback
}
