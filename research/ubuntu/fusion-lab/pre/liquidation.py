"""Closed-form liquidation geometry matching Central's margin.evaluate threshold (isolated margin, linear contract).

Central's rule: equity = margin + funding + side*qty*(mark - entry) - entry*qty*fee; liquidation when equity < qty*mark*rate with rate = 0.5/maximum
(maximum = the venue's maximum leverage for the coin, read from the public mark feed). Solving for the mark at equity == maintenance gives
    threshold/entry = (side - 1/L + fee) / (side - rate)            (funding neglected at decision time)
This is the same expression margin.evaluate uses; a test runs Central's own function against it. It is an approximation of an exchange only
insofar as Central's own paper model is; exact exchange behaviour is not claimed."""
DEFAULT_MAX_VENUE_LEVERAGE = 40          # used only when the feed's maximum is unavailable; flagged as approximate


def maintenance_rate(max_venue_leverage=None):
    approx = not (isinstance(max_venue_leverage, (int, float)) and max_venue_leverage > 0)
    m = DEFAULT_MAX_VENUE_LEVERAGE if approx else float(max_venue_leverage)
    return 0.5 / m, approx


def liquidation_distance(side, leverage, fee, rate):
    """Adverse fractional price move from entry at which the position is liquidated (<= 0 means it would be liquidated immediately)."""
    if leverage < 1:
        return None
    ratio = (side - 1.0 / leverage + fee) / (side - rate)
    return 1.0 - ratio if side == 1 else ratio - 1.0


def liquidation_price(side, entry_px, leverage, fee, rate):
    return entry_px * (side - 1.0 / leverage + fee) / (side - rate)
