package services

import (
	"fmt"
	"math"
	"time"
)

// parsePreTradeBook accepts a recent ordered two-sided snapshot and counts
// only the first ten levels within 50 bps of mid. Remote liquidity cannot
// disguise the cost of crossing a thin touch.
func parsePreTradeBook(raw interface{}, coin string, now time.Time) (bid, ask, bidDepth, askDepth float64, err error) {
	invalid := func(reason string) (float64, float64, float64, float64, error) {
		return 0, 0, 0, 0, fmt.Errorf("invalid order book for %s: %s", coin, reason)
	}
	book, ok := raw.(map[string]interface{})
	if !ok {
		return invalid("missing snapshot")
	}
	if name, present := book["coin"]; present && name != coin {
		return invalid("wrong market")
	}
	stamp := parseFloat(book["time"])
	if stamp <= 0 || math.IsNaN(stamp) || math.IsInf(stamp, 0) || stamp < float64(now.UnixMilli()-15000) || stamp > float64(now.UnixMilli()+5000) {
		return invalid("missing or stale timestamp")
	}
	levels, ok := book["levels"].([]interface{})
	if !ok || len(levels) != 2 {
		return invalid("missing sides")
	}
	sides := [2][]interface{}{}
	for side := range sides {
		sides[side], ok = levels[side].([]interface{})
		if !ok || len(sides[side]) == 0 {
			return invalid("empty side")
		}
		previous := 0.0
		for i, rawLevel := range sides[side] {
			if i >= 10 {
				break
			}
			level, valid := rawLevel.(map[string]interface{})
			if !valid {
				return invalid("malformed level")
			}
			px, sz := parseFloat(level["px"]), parseFloat(level["sz"])
			notional := px * sz
			if px <= 0 || sz <= 0 || math.IsNaN(notional) || math.IsInf(notional, 0) {
				return invalid("invalid price or quantity")
			}
			if i > 0 && ((side == 0 && px >= previous) || (side == 1 && px <= previous)) {
				return invalid("unordered levels")
			}
			previous = px
			if i == 0 {
				if side == 0 {
					bid = px
				} else {
					ask = px
				}
			}
		}
	}
	if ask <= bid {
		return invalid("crossed quotes")
	}
	mid := bid/2 + ask/2
	for side, rows := range sides {
		for i, rawLevel := range rows {
			if i >= 10 {
				break
			}
			level := rawLevel.(map[string]interface{})
			px, sz := parseFloat(level["px"]), parseFloat(level["sz"])
			if side == 0 && px >= mid*0.995 {
				bidDepth += px * sz
			}
			if side == 1 && px <= mid*1.005 {
				askDepth += px * sz
			}
		}
	}
	if bidDepth <= 0 || askDepth <= 0 || math.IsNaN(bidDepth+askDepth) || math.IsInf(bidDepth+askDepth, 0) {
		return invalid("no usable depth within 50bps")
	}
	return
}
