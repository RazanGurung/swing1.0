"""Joint action economics: NO_TRADE, long/short, immediate or delayed entry, leverage 1..20, margin. Pure.

Leverage and margin change EXPOSURE, never the sign of expectation: expected net return per unit notional is independent of leverage, so a negative-expectation setup is negative at every leverage and a
higher leverage can only scale its loss. Size can still matter through position-dependent costs (`impact_per_usd`) and liquidation risk, which is why a smaller position can beat a larger one.
Deterministic pruning keeps the search small: hard 20x ceiling, available capital, exchange cap, liquidation feasibility and duplicate economic exposure are removed BEFORE scoring."""
import math

from . import economics_core as EC

MAX_LEVERAGE = 20
NO_TRADE = dict(action="NO_TRADE", side=0, entry="NONE", leverage=0, margin_usd=0.0)


def ev_unit(p_adj, side, sigma_8h, cost, move_per_sigma, params=None):
    return EC.economics_ev_unit(p_adj, side, sigma_8h, cost, move_per_sigma, params or {})


def liquidation_probability(z_quantiles, leverage, move_scale, maintenance=0.005):
    """Probability that the adverse terminal move reaches the liquidation distance, from empirical terminal z-values (a LOWER bound for the true probability: intrabar excursions are not in terminal
    returns). `z_quantiles` is a sorted list of observed directional z; `move_scale` = move_per_sigma*sigma_8h converts z to a return."""
    if not z_quantiles or leverage <= 0:
        return None
    dist = max(1.0 / leverage - maintenance, 1e-6)
    return sum(1 for z in z_quantiles if z * move_scale <= -dist) / len(z_quantiles)


def enumerate_actions(opp, capital_usd, leverages=range(1, MAX_LEVERAGE + 1), margins=(100.0, 250.0, 500.0), entries=("IMMEDIATE",), exchange_cap=MAX_LEVERAGE, exposure_open_usd=0.0, max_exposure_usd=None, risk_budget_frac=0.01):
    """Feasible candidates only. `opp` carries `p_adj`, `sigma_8h`, `cost`, `move_per_sigma` and optional `entry_options` {name: dict(cost_delta, p_fill)} from the execution engine."""
    out = [dict(NO_TRADE)]
    cap = min(MAX_LEVERAGE, exchange_cap)
    sides = [1, -1]
    seen = set()
    for side in sides:
        for entry in entries:
            for lev in leverages:
                if lev > cap or lev < 1:
                    continue
                for margin in margins:
                    if margin > capital_usd:
                        continue
                    notional = margin * lev
                    if max_exposure_usd is not None and exposure_open_usd + notional > max_exposure_usd:
                        continue
                    if notional * 1.645 * opp["sigma_8h"] > risk_budget_frac * capital_usd:        # the existing risk-budget rule: a 95% tail move may not cost more than a fraction of capital
                        continue
                    key = (side, entry, round(notional, 6), lev)         # identical exposure expressed twice is one candidate
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append(dict(action="TRADE", side=side, entry=entry, leverage=lev, margin_usd=margin))
    return out


def score(opp, a, params=None, risk_aversion=1.0, liq_penalty=1.0, zs=None, capital_usd=10_000.0):
    """Expected net USD, downside and a risk-adjusted utility for one candidate. NO_TRADE scores exactly zero by definition: its value is what it avoids, reported separately as regret.
    utility = ev_usd - 0.5*risk_aversion*variance_usd/capital - liq_penalty*p_liq*margin. The variance term is a standard mean-variance penalty; expected LOSS is not penalised again because it is
    already inside ev_usd. `downside_usd` (expected loss magnitude) is reported, not scored."""
    if a["action"] == "NO_TRADE":
        return dict(a, ev_usd=0.0, downside_usd=0.0, p_liq=0.0, utility=0.0, p_fill=1.0, uncertainty=None)
    notional = a["margin_usd"] * a["leverage"]
    eo = (opp.get("entry_options") or {}).get(a["entry"], dict(cost_delta=0.0, p_fill=1.0))
    cost = opp["cost"] + eo["cost_delta"] + opp.get("impact_per_usd", 0.0) * notional
    r = ev_unit(opp["p_adj"], a["side"], opp["sigma_8h"], cost, opp["move_per_sigma"], params)
    p_fill = eo["p_fill"]
    ev_usd = p_fill * notional * r["ev_unit"]
    scale = opp["move_per_sigma"] * opp["sigma_8h"]
    p_liq = liquidation_probability(zs, a["leverage"], scale) if zs else None
    liq_source = "EMPIRICAL_TERMINAL_LOWER_BOUND" if p_liq is not None else "NORMAL_APPROXIMATION"
    if p_liq is None:                                  # no empirical tail: a flagged parametric stand-in so leverage is never chosen with an unpriced liquidation risk
        dist = max(1.0 / a["leverage"] - 0.005, 1e-6)
        p_liq = 0.5 * (1 + math.erf(-dist / (opp["sigma_8h"] * math.sqrt(2))))
    pw = r["p_cal"]
    var_unit = pw * r["win_return"] ** 2 + (1 - pw) * r["loss_return"] ** 2 - r["gross"] ** 2
    var_usd = (notional ** 2) * max(var_unit, 0.0)
    downside = notional * r["loss_return"] * (1 - pw)
    penalty = 0.5 * risk_aversion * var_usd / capital_usd + liq_penalty * (p_liq or 0.0) * a["margin_usd"]
    return dict(a, ev_usd=ev_usd, ev_unit=r["ev_unit"], downside_usd=downside, p_liq=p_liq, p_fill=p_fill, p_win=pw, utility=ev_usd - penalty, p_liq_source=liq_source, uncertainty="p_liq is a lower bound" if liq_source.startswith("EMPIRICAL") else "p_liq is a normal approximation")


def best(opp, capital_usd, params=None, zs=None, **kw):
    cands = [score(opp, a, params, zs=zs, capital_usd=capital_usd) for a in enumerate_actions(opp, capital_usd, **{k: v for k, v in kw.items() if k in ("leverages", "margins", "entries", "exchange_cap", "exposure_open_usd", "max_exposure_usd")})]
    ranked = sorted(cands, key=lambda c: (-c["utility"], c["leverage"], c["margin_usd"]))
    return dict(best=ranked[0], considered=len(cands), top=ranked[:5], no_trade=next(c for c in cands if c["action"] == "NO_TRADE"), any_positive_ev=any(c["ev_usd"] > 0 for c in cands))
