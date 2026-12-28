"""Independent economic evaluation. Pure and deterministic (seeded).

Comparisons are made on MATCHED opportunities: both policies are scored on the same opportunity under the same decision-time constraints, and an abstention is a real outcome (zero P&L, zero capital). So
a policy that currently abstains from everything can still be evaluated and improved: no incumbent trades are needed. Evidence classes are never pooled; the verdict is capped by the weakest evidence.

Verdicts: INSUFFICIENT_EVIDENCE, NO_MEASURABLE_CHANGE, PRELIMINARY_IMPROVEMENT, VALIDATED_IMPROVEMENT, DETERIORATION, INCONCLUSIVE.
VALIDATED_IMPROVEMENT needs prospective evidence only, at least the frozen floor of matched opportunities AND prospective weeks, a multiplicity-adjusted interval above zero, an acceptable risk profile and
no leverage-inflation explanation. Historical and walk-forward results can reach PRELIMINARY_IMPROVEMENT at most and never create prospective weeks."""
import math
import random

from . import calibration as CAL
from . import economics_core as EC
from . import payoff as PAY


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def block_bootstrap_ci(diffs, times, block, rounds, seed, alpha=0.05):
    """Time-blocked bootstrap of the mean paired difference. Consecutive opportunities are resampled in blocks so serial dependence is respected. Deterministic for a given seed."""
    n = len(diffs)
    if n == 0:
        return None
    order = sorted(range(n), key=lambda i: times[i])
    d = [diffs[i] for i in order]
    block = max(1, min(block, n))
    starts = n - block + 1
    rnd = random.Random(seed)
    means = []
    for _ in range(rounds):
        out = []
        while len(out) < n:
            s = rnd.randrange(starts)
            out.extend(d[s:s + block])
        means.append(sum(out[:n]) / n)
    means.sort()
    lo, hi = means[int((alpha / 2) * (rounds - 1))], means[int((1 - alpha / 2) * (rounds - 1))]
    return dict(lower=lo, upper=hi, level=1 - alpha, blocks=math.ceil(n / block))


def max_drawdown(pnls):
    peak = cum = dd = 0.0
    for p in pnls:
        cum += p
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return dd


def expected_shortfall(pnls, q=0.05):
    if not pnls:
        return None
    s = sorted(pnls)
    k = max(1, int(math.ceil(q * len(s))))
    return -sum(s[:k]) / k


def profile(rows):
    """Economic profile of one policy over matched opportunities (time order)."""
    rows = sorted(rows, key=lambda r: r["time"])
    pnls = [r["pnl_usd"] for r in rows]
    traded = [r for r in rows if r.get("traded")]
    notional = sum(r.get("notional_usd", 0.0) for r in traded)
    margin = sum(r.get("margin_usd", 0.0) for r in traded)
    gains, losses = sum(p for p in pnls if p > 0), -sum(p for p in pnls if p < 0)
    return dict(n=len(rows), traded=len(traded), net_usd=sum(pnls), expectancy_per_opportunity=mean(pnls), expectancy_per_trade=(sum(r["pnl_usd"] for r in traded) / len(traded) if traded else None),
                pnl_per_notional=(sum(r["pnl_usd"] for r in traded) / notional if notional else None), return_on_margin=(sum(r["pnl_usd"] for r in traded) / margin if margin else None),
                profit_factor=(gains / losses if losses else None), max_drawdown_usd=max_drawdown(pnls), expected_shortfall_usd=expected_shortfall(pnls),
                liquidations=sum(1 for r in rows if r.get("liquidated")), capital_utilisation=(margin / (len(rows) or 1)), no_trade_frequency=1 - (len(traded) / (len(rows) or 1)))


def leverage_inflation(inc, chal):
    """The challenger 'earns more' only because it takes larger exposure: dollar P&L rose but P&L per unit of exposure did not, while drawdown or tail loss got worse. Such a gain is not an improvement."""
    if chal["net_usd"] <= inc["net_usd"]:
        return False
    per_ok = (chal["pnl_per_notional"] is not None and inc["pnl_per_notional"] is not None and chal["pnl_per_notional"] > inc["pnl_per_notional"] + 1e-12)
    inc_has_exposure = inc["pnl_per_notional"] is not None
    worse_risk = chal["max_drawdown_usd"] > inc["max_drawdown_usd"] + 1e-9 or (chal["expected_shortfall_usd"] or 0) > (inc["expected_shortfall_usd"] or 0) + 1e-9
    risk_adj_c = chal["net_usd"] / chal["max_drawdown_usd"] if chal["max_drawdown_usd"] else math.inf
    risk_adj_i = inc["net_usd"] / inc["max_drawdown_usd"] if inc["max_drawdown_usd"] else math.inf
    if not inc_has_exposure:
        return False                         # an abstaining incumbent: its gain from trading is a real, not a scaling, effect
    return (not per_ok) and worse_risk and risk_adj_c <= risk_adj_i


def compare(inc_rows, chal_rows, protocol, evidence_class, prospective_weeks=0.0, bias_verdict=None, comparisons=1, seed=None):
    """Matched comparison of two policies on the SAME opportunities. `*_rows` map opportunity id to a row dict(time, pnl_usd, traded, notional_usd, margin_usd, liquidated).
    `evidence_class` must be one class; the caller keeps classes separate. Returns the complete report and one verdict."""
    ev = protocol["evaluation"]
    ids = sorted(set(inc_rows) & set(chal_rows))
    pairs = [(inc_rows[i], chal_rows[i]) for i in ids]
    n = len(pairs)
    rep = dict(evidence_class=evidence_class, matched=n, prospective_weeks=prospective_weeks, comparisons=comparisons)
    if bias_verdict == "INCONCLUSIVE_DUE_TO_MISSING_EVIDENCE":
        return dict(rep, verdict="INCONCLUSIVE", reason="missing execution evidence could reverse the conclusion (selection bias)")
    if n < ev["min_matched_screen"]:
        return dict(rep, verdict="INSUFFICIENT_EVIDENCE", reason=f"{n} matched opportunities; at least {ev['min_matched_screen']} are needed to screen")
    pi, pc = profile([p[0] for p in pairs]), profile([p[1] for p in pairs])
    diffs = [c["pnl_usd"] - i["pnl_usd"] for i, c in pairs]
    times = [i["time"] for i, _ in pairs]
    alpha = 0.05 / max(1, comparisons)                                  # Bonferroni across the predeclared comparison family
    ci = block_bootstrap_ci(diffs, times, ev["block_bars"], protocol["bias"]["bootstrap_rounds"], seed or protocol["bias"]["seed"], alpha)
    rep.update(incumbent=pi, challenger=pc, mean_difference_usd=mean(diffs), interval=ci)
    inflated = ev.get("leverage_inflation_guard", True) and leverage_inflation(pi, pc)
    rep["leverage_inflation"] = inflated
    if ci["upper"] < 0:
        return dict(rep, verdict="DETERIORATION", reason="the challenger earns significantly less on matched opportunities")
    risk_ok = pc["max_drawdown_usd"] <= pi["max_drawdown_usd"] * 1.25 + 1e-9 and pc["liquidations"] <= pi["liquidations"]
    if ci["lower"] > 0 and not inflated and risk_ok:
        prospective = evidence_class == "PROSPECTIVE_SHADOW"
        if prospective and n >= ev["promotion_min_matched"] and prospective_weeks >= ev["promotion_min_weeks"]:
            return dict(rep, verdict="VALIDATED_IMPROVEMENT", reason="prospective, floor met, interval above zero after multiplicity adjustment, risk acceptable")
        if n >= ev["min_matched_preliminary"]:
            why = "historical or retrospective evidence can only be preliminary" if not prospective else f"prospective floor not met ({n} matched, {prospective_weeks:.1f} weeks; need {ev['promotion_min_matched']} and {ev['promotion_min_weeks']})"
            return dict(rep, verdict="PRELIMINARY_IMPROVEMENT", reason=why)
        return dict(rep, verdict="INSUFFICIENT_EVIDENCE", reason=f"{n} matched; preliminary conclusions need {ev['min_matched_preliminary']}")
    if inflated:
        return dict(rep, verdict="NO_MEASURABLE_CHANGE", reason="LEVERAGE_INFLATION: dollar P&L rose only through larger exposure while risk-adjusted performance did not improve")
    if ci["lower"] > 0 and not risk_ok:
        return dict(rep, verdict="NO_MEASURABLE_CHANGE", reason="P&L improved but drawdown or liquidations worsened beyond the allowed margin")
    return dict(rep, verdict="NO_MEASURABLE_CHANGE", reason="the interval includes zero")


# ---- walk-forward over Level-1 historical samples ------------------------------------------------------------------------------------------------
def params_from_models(cal_model, payoff_est):
    """Express fitted models as economics@1 parameters (the only thing Fusion can consume). Isotonic cannot be expressed and degrades to identity, recorded as such."""
    p = dict(EC.DEFAULTS)
    note = []
    if cal_model["method"] == "SHRUNK_LOGISTIC":
        p["calib_slope"] = min(max(cal_model["params"]["slope"], EC.BOUNDS["calib_slope"][0]), EC.BOUNDS["calib_slope"][1])
        p["calib_intercept"] = min(max(cal_model["params"]["intercept"], EC.BOUNDS["calib_intercept"][0]), EC.BOUNDS["calib_intercept"][1])
    elif cal_model["method"] == "ISOTONIC":
        note.append("ISOTONIC_NOT_EXPRESSIBLE_AS_ECONOMICS_PARAMETERS")
    if payoff_est and payoff_est.get("status") == "ESTIMATED":
        p["win_scale"] = min(max(payoff_est["win_scale"], EC.BOUNDS["win_scale"][0]), EC.BOUNDS["win_scale"][1])
        p["loss_scale"] = min(max(payoff_est["loss_scale"], EC.BOUNDS["loss_scale"][0]), EC.BOUNDS["loss_scale"][1])
    return p, note


def walk_forward(samples, protocol, bar_ms=14_400_000, move_per_sigma=0.8):
    """Chronological expanding-window evaluation with purge and embargo. A sample is dict(time, asset, regime, p_adj, side, sigma_8h, cost, r_dir) where r_dir is the realised return in the predicted
    direction (Level-1 candle evidence). For every test opportunity BOTH policies' expected values are compared with the realised net return in the predicted direction: this measures how well each
    estimates profitability on unseen data, and needs no executed trades. A policy 'would trade' when its EV is positive; its P&L is the realised net return when it trades and zero otherwise."""
    cal_p, pay_p = protocol["calibration"], protocol["payoff"]
    s = sorted(samples, key=lambda r: r["time"])
    n = len(s)
    folds = protocol["calibration"]["folds"]
    if n < max(folds * 10, protocol["evaluation"]["min_matched_screen"]):
        return dict(status="INSUFFICIENT_EVIDENCE", n=n, evidence_class="LEVEL_1_CANDLE", reason=f"{n} samples are too few for {folds} purged chronological folds")
    cut = [n * (i + 1) // (folds + 1) for i in range(folds + 1)]
    per_fold, inc_rows, chal_rows, ev_err_i, ev_err_c = [], {}, {}, [], []
    for f in range(folds):
        test = s[cut[f]:cut[f + 1]]
        train = [r for r in s[:cut[f]] if r["time"] <= test[0]["time"] - cal_p["embargo_bars"] * bar_ms]
        if len(train) < 20 or not test:
            continue
        cal = CAL.select([(r["time"], (r["p_adj"] if r["side"] == 1 else 1 - r["p_adj"]), 1 if r["r_dir"] > 0 else 0) for r in train], cal_p, bar_ms)
        obs = [dict(asset=r["asset"], regime=r.get("regime"), direction=r["side"], z=r["r_dir"] / (move_per_sigma * r["sigma_8h"])) for r in train if r["sigma_8h"]]
        est = PAY.estimate(obs, dict(asset=test[0]["asset"], regime=test[0].get("regime"), direction=1), pay_p)     # pooled-level scales; context-specific lookup is done per test sample below
        params, notes = params_from_models(cal["model"], est)
        fold_inc = fold_chal = 0
        for r in test:
            e_inc = EC.economics_ev_unit(r["p_adj"], r["side"], r["sigma_8h"], r["cost"], move_per_sigma, {})
            ctx = dict(asset=r["asset"], regime=r.get("regime"), direction=r["side"])
            pe = PAY.estimate(obs, ctx, pay_p)
            pr = dict(params)
            if pe.get("status") == "ESTIMATED":
                pr["win_scale"], pr["loss_scale"] = (min(max(pe["win_scale"], EC.BOUNDS["win_scale"][0]), EC.BOUNDS["win_scale"][1]), min(max(pe["loss_scale"], EC.BOUNDS["loss_scale"][0]), EC.BOUNDS["loss_scale"][1]))
            e_chal = EC.economics_ev_unit(r["p_adj"], r["side"], r["sigma_8h"], r["cost"], move_per_sigma, pr)
            realised = r["r_dir"] - r["cost"]
            oid = f"{r['asset']}@{r['time']}"
            for rows, e, tag in ((inc_rows, e_inc, "i"), (chal_rows, e_chal, "c")):
                trade = e["ev_unit"] > 0
                rows[oid] = dict(time=r["time"], pnl_usd=(realised if trade else 0.0), traded=trade, notional_usd=(1.0 if trade else 0.0), margin_usd=(1.0 if trade else 0.0), liquidated=False)
            ev_err_i.append((e_inc["ev_unit"] - realised) ** 2)
            ev_err_c.append((e_chal["ev_unit"] - realised) ** 2)
            fold_inc += e_inc["ev_unit"] > 0
            fold_chal += e_chal["ev_unit"] > 0
        per_fold.append(dict(fold=f, train=len(train), test=len(test), calibration=cal["status"], calibration_method=cal["model"]["method"], incumbent_trades=fold_inc, challenger_trades=fold_chal, notes=notes))
    if not per_fold:
        return dict(status="INSUFFICIENT_EVIDENCE", n=n, evidence_class="LEVEL_1_CANDLE", reason="no fold had enough purged training data")
    rep = compare(inc_rows, chal_rows, protocol, "HISTORICAL_RECONSTRUCTION")
    return dict(status="EVALUATED", evidence_class="LEVEL_1_CANDLE", n=n, folds=per_fold, ev_mse_incumbent=mean(ev_err_i), ev_mse_challenger=mean(ev_err_c), comparison=rep,
                note="Level-1 candle evidence estimates direction and magnitude only; it never supports a claim about execution, liquidation or prospective performance.")
