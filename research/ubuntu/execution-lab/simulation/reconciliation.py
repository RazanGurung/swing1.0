"""Independent reconciliation: replay a position Central actually took and compare every number with what Central recorded.

The replay uses Central's recorded entry and exit prices (the fills are Central's own evidence) and re-derives funding and liquidation from the public
paper feed through Central's own `margin.evaluate`. Any unexplained difference is a reconciliation incident; the expected result is never substituted
for a failed replay."""
import json

TOL_EXACT = 1e-8
TOL_ROUND = 1e-4


def _j(raw):
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None


def replay_central_order(order, market, fee=None):
    """`order` = dict(coin/asset, start, p, status, entry, exit, pnl) from Central's orders table. Returns dict(classification, recorded_pnl, replay_pnl, difference, detail)."""
    mech = market.mech
    fee = mech["fee"] if fee is None else fee
    entry, exit_ = _j(order.get("entry")), _j(order.get("exit"))
    asset = order.get("asset") or order.get("coin")
    out = dict(asset=asset, start=order.get("start"), recorded_pnl=order.get("pnl"), replay_pnl=None, difference=None, detail={})
    if order.get("status") != "closed" or not entry or not exit_ or order.get("pnl") is None:
        out["classification"] = "UNRESOLVED"
        out["detail"]["why"] = f"order status {order.get('status')!r} is not a completed trade"
        return out
    side = 1 if order["p"] > 0.5 else -1
    qty = entry.get("notional", 500) / entry["px"]
    at = exit_.get("at")
    settlement = exit_.get("settlement") if isinstance(exit_.get("settlement"), dict) else None
    if at is None:
        out["classification"] = "SOURCE_MISMATCH"
        out["detail"]["why"] = "recorded exit has no time"
        return out
    risk = mech["margin"].evaluate(market.feed, market.books, asset, entry, side, qty, at, fee)
    out["detail"]["coverage_gap"] = bool(risk.get("coverage_gap"))
    if risk.get("blocked"):
        out["classification"] = "MISSING_FUNDING" if "rate" in str(risk["blocked"]) else "INCOMPLETE_MARKET_PATH"
        out["detail"]["blocked"] = risk["blocked"]
        return out
    margin = entry.get("margin", 500)
    recorded_liq = str(exit_.get("reason", "")).endswith("liquidation") or "liquidation" in str(exit_.get("reason", ""))
    if "pnl" in risk:
        replay = risk["pnl"]
        out["detail"]["replay_liquidated"] = True
        if not recorded_liq:
            out.update(replay_pnl=replay, difference=replay - order["pnl"], classification="LIQUIDATION_AMBIGUITY")
            return out
    else:
        if recorded_liq:
            out.update(replay_pnl=None, classification="LIQUIDATION_AMBIGUITY")
            out["detail"]["why"] = "Central recorded a liquidation the public path does not reproduce"
            return out
        px = exit_["px"]
        replay = round(max(-margin, qty * (side * (px - entry["px"]) - fee * (px + entry["px"])) + risk["funding_usd"]), 8)
    diff = replay - order["pnl"]
    out.update(replay_pnl=replay, difference=diff)
    if settlement is not None and abs(settlement.get("funding_usd", risk["funding_usd"]) - risk["funding_usd"]) > TOL_ROUND:
        out["classification"] = "SOURCE_MISMATCH"
        out["detail"]["funding_recorded"] = settlement.get("funding_usd")
        out["detail"]["funding_replay"] = risk["funding_usd"]
    elif abs(diff) <= TOL_EXACT:
        out["classification"] = "EXACT_REPLAY"
    elif abs(diff) <= TOL_ROUND:
        out["classification"] = "WITHIN_ROUNDING_TOLERANCE"
    else:
        out["classification"] = "ACCOUNTING_MISMATCH"
    return out
