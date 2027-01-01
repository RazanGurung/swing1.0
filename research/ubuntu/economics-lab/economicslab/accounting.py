"""Missed-value and avoided-loss accounting for rejected opportunities, plus unit-notional policy rows for matched comparison. Level-1 (candle) evidence only: values are per fixed unit notional at 1x,
net of the PREDICTED cost (candles carry no realised cost), and are labelled as such. Pure functions."""
UNIT_NOTIONAL_USD = 500.0


def unit_pnl(r_dir, cost, notional=UNIT_NOTIONAL_USD):
    return notional * (r_dir - cost)


def missed_value(rows):
    """`rows`: dict(r_dir, cost) for matured rejected opportunities. Missed value = what the rejected alternative would have earned when positive; avoided loss = what it would have lost when negative."""
    missed = avoided = 0.0
    n_pos = n_neg = 0
    for r in rows:
        if r.get("r_dir") is None or r.get("cost") is None:
            continue
        v = unit_pnl(r["r_dir"], r["cost"])
        if v > 0:
            missed += v
            n_pos += 1
        else:
            avoided += -v
            n_neg += 1
    n = n_pos + n_neg
    return dict(evidence_class="LEVEL_1_CANDLE", basis=f"fixed {UNIT_NOTIONAL_USD:.0f} USD notional at 1x, net of the predicted cost; not an execution result", rejected_matured=n,
                would_have_gained=n_pos, would_have_lost=n_neg, missed_value_usd=missed, avoided_loss_usd=avoided, net_value_of_abstaining_usd=avoided - missed,
                verdict=("NO_MATURED_REJECTIONS" if not n else "ABSTAINING_AVOIDED_NET_LOSS" if avoided > missed else "ABSTAINING_FORGONE_NET_GAIN"),
                caveat="a small sample of rejections cannot show that any threshold change would have helped; it is accounting, not a recommendation")


def policy_row(time, trade, r_dir, cost):
    """One matched-comparison row. A policy that does not trade earns exactly zero."""
    pnl = unit_pnl(r_dir, cost) if trade else 0.0
    return dict(time=time, pnl_usd=pnl, traded=bool(trade), notional_usd=UNIT_NOTIONAL_USD if trade else 0.0, margin_usd=UNIT_NOTIONAL_USD if trade else 0.0, liquidated=False)
