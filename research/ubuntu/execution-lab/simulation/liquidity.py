"""Execution against observed order-book depth. Nothing is invented: when depth is missing the result says so and callers fall back to Central's own
top-of-book rule (marked as such) or report insufficient execution evidence."""
import json
import zlib


def decode_depth(blob):
    """Archived books store raw-deflate JSON [bids, asks]; each level has 'px' and 'sz'. Returns (bids, asks) as (price, size) tuples, best first, or None."""
    try:
        sides = json.loads(zlib.decompress(blob, -15))
        bids = sorted(((float(l["px"]), float(l["sz"])) for l in sides[0]), key=lambda x: -x[0])
        asks = sorted(((float(l["px"]), float(l["sz"])) for l in sides[1]), key=lambda x: x[0])
    except Exception:
        return None
    return bids, asks


def walk(levels, qty):
    """Consume `qty` from best-first levels. Returns (filled_qty, volume_weighted_price); (0, None) if nothing is available."""
    remaining, cost, got = qty, 0.0, 0.0
    for px, sz in levels:
        take = min(remaining, sz)
        if take <= 0:
            continue
        cost += take * px
        got += take
        remaining -= take
        if remaining <= 1e-12:
            break
    return (got, cost / got) if got > 0 else (0.0, None)


def take(book, taking_side, qty, slippage, min_fraction=0.5):
    """Execute `qty` against decoded depth `book` = (bids, asks). taking_side +1 buys (lifts asks), -1 sells (hits bids).
    Slippage is applied exactly as Central applies it to its quotes (on top of the walked price). Fills below min_fraction of the request are refused.
    Returns dict(qty, px, partial, basis) or None."""
    bids, asks = book
    levels = asks if taking_side == 1 else bids
    got, px = walk(levels, qty)
    if got <= 0 or got < min_fraction * qty:
        return None
    px = px * (1 + slippage) if taking_side == 1 else px * (1 - slippage)
    return dict(qty=got, px=px, partial=got < qty * (1 - 1e-9), basis="BOOK_DEPTH")
