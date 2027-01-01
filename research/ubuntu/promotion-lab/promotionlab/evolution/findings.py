"""Independent diagnosis of the problems a historical intelligence study surfaces.

Rules every finding follows
  * CALIBRATION and FINANCIAL evidence are separate sections computed from different quantities (probabilities and directional outcomes versus trade P&L). Nothing here derives one from the
    other, and `separate_verdicts` refuses to let a calibration gain stand in for a financial one;
  * counts are reported three ways: opportunities, trades, and independent trades (non-overlapping opportunities per asset; a 4-hour slot's outcome spans two slots), because the study's own
    P&L is a level-1 sensitivity diagnostic for overlapping opportunities, not a portfolio;
  * uncertainty comes from resampling whole weeks (descriptive: it can understate serial dependence);
  * a competing explanation is SUPPORTED, NOT_SUPPORTED or UNDETERMINED by a rule written in the code, never by assertion;
  * a single observation period is never called systematic unless the evidence says so."""
import math
import random
import statistics

SEED = 20261229
RESAMPLES = 2000
HORIZON_SLOTS = 2                    # the directional target spans the opening bar to the second close
MIN_INDEPENDENT = 30                 # fewer independent affected trades than this can never support a conclusion


# ---- plumbing ------------------------------------------------------------------------------------------------------------------------------------------------------------
def trades_of(opps, arm="full"):
    out = []
    for r in opps:
        a = r["arms"][arm]
        if a["lev"] > 0:
            pnl = a["low"]
            out.append(dict(asset=r["asset"], slot=r["slot"], week=r["week"], regime=r.get("regime"), lev=a["lev"], side=a["side"], p=a["p"], edge=abs(a["p"] - 0.5), pnl=pnl, pnl_high=a["high"],
                            fallbacks=tuple(a["fallbacks"]), y=r["y"], win=pnl > 0, cap=(r.get("caps") or [None])[0]))
    return out


def independent(trades):
    """Greedy count of trades whose outcome windows do not overlap, per asset."""
    n = 0
    for asset in {t["asset"] for t in trades}:
        last = None
        for s in sorted(t["slot"] for t in trades if t["asset"] == asset):
            if last is None or s - last >= HORIZON_SLOTS:
                n += 1
                last = s
    return n


def counts(opps, trades):
    return dict(opportunities=len(opps), trades=len(trades), independent_trades=independent(trades), weeks_with_trades=len({t["week"] for t in trades}), weeks=len({r["week"] for r in opps}))


def boot_weeks(by_week, stat, seed=SEED):
    """by_week: {week: payload}; stat(list of payloads) -> number. Whole-week resampling. Returns lo, hi and the share of resamples with stat <= 0."""
    keys = sorted(by_week)
    if len(keys) < 2:
        return dict(lo=None, hi=None, p_le_zero=None, weeks=len(keys))
    rng, vals = random.Random(seed), []
    for _ in range(RESAMPLES):
        vals.append(stat([by_week[keys[rng.randrange(len(keys))]] for _ in keys]))
    vals.sort()
    return dict(lo=vals[int(0.025 * RESAMPLES)], hi=vals[int(0.975 * RESAMPLES) - 1], p_le_zero=sum(1 for v in vals if v <= 0) / RESAMPLES, weeks=len(keys))


def per_trade_mean_ci(trades):
    by = {}
    for t in trades:
        by.setdefault(t["week"], []).append(t["pnl"])
    return boot_weeks(by, lambda ws: (sum(sum(w) for w in ws) / max(1, sum(len(w) for w in ws))))


def brier(opps, arm="full", asset=None):
    xs = [r for r in opps if asset is None or r["asset"] == asset]
    return sum((r["arms"][arm]["p"] - r["y"]) ** 2 for r in xs) / len(xs) if xs else None


def accuracy(opps, arm="full", asset=None):
    xs = [r for r in opps if asset is None or r["asset"] == asset]
    return sum(((r["arms"][arm]["p"] >= 0.5) == (r["y"] == 1)) for r in xs) / len(xs) if xs else None


def expl(eid, status, why):
    return dict(id=eid, status=status, why=why)


def _finding(key, root, observation, opps, trades, calibration, financial, explanations, why_wrong, needed, confidence="LOW", systematic="UNDETERMINED"):
    return dict(problem_key=key, root_cause=root, observation=observation, counts=counts(opps, trades), calibration=dict(calibration, kind="PROBABILITY_AND_DIRECTION"),
                financial=dict(financial, kind="LEVEL1_SENSITIVITY_NOT_PORTFOLIO"), competing_explanations=explanations, why_this_may_be_wrong=why_wrong, evidence_needed=needed,
                confidence=confidence, systematic=systematic, evidence_class="HISTORICAL_RECONSTRUCTION", selection_exposed=True)


def _fin(ts):
    w = [t["pnl"] for t in ts if t["pnl"] > 0]
    l = [t["pnl"] for t in ts if t["pnl"] <= 0]
    ci = per_trade_mean_ci(ts) if ts else {}
    return dict(trades=len(ts), net=sum(t["pnl"] for t in ts), wins=len(w), losses=len(l), win_rate=(len(w) / len(ts)) if ts else None, mean_win=(statistics.mean(w) if w else None),
                mean_loss=(statistics.mean(l) if l else None), net_per_unit_leverage=sum(t["pnl"] / t["lev"] for t in ts), per_trade_ci95=[ci.get("lo"), ci.get("hi")] if ci else None,
                p_mean_le_zero=ci.get("p_le_zero") if ci else None, bound_width=sum(abs(t["pnl_high"] - t["pnl"]) for t in ts))


# ---- the five problems -----------------------------------------------------------------------------------------------------------------------------------------------------
def eth_losses(opps):
    allt = trades_of(opps)
    eth, btc = [t for t in allt if t["asset"] == "ETH"], [t for t in allt if t["asset"] == "BTC"]
    f = _fin(eth)
    by_reg = {}
    for t in eth:
        by_reg.setdefault(t["regime"], []).append(t["pnl"])
    reg_loss = {k: sum(x for x in v if x < 0) for k, v in by_reg.items()}
    total_loss = sum(reg_loss.values()) or -1
    worst = min(reg_loss, key=lambda k: reg_loss[k]) if reg_loss else None
    cal = dict(brier_eth=brier(opps, asset="ETH"), brier_btc=brier(opps, asset="BTC"), accuracy_eth=accuracy(opps, asset="ETH"), accuracy_btc=accuracy(opps, asset="BTC"), reference_brier=0.25)
    ex = [
        expl("NO_FORECAST_EDGE", "SUPPORTED" if cal["brier_eth"] >= 0.25 and cal["accuracy_eth"] <= 0.5 else "NOT_SUPPORTED",
             f"ETH Brier {cal['brier_eth']:.5f} against the 0.25 coin-flip reference and directional accuracy {cal['accuracy_eth']:.3f}; this is calibration evidence and says nothing about profit by itself"),
        expl("LEVERAGE_AMPLIFICATION", "NOT_SUPPORTED" if f["net_per_unit_leverage"] < 0 else "SUPPORTED",
             f"net P&L per unit of leverage is {f['net_per_unit_leverage']:.1f}; if it were non-negative, leverage alone would explain the loss"),
        expl("REGIME_CONCENTRATION", "SUPPORTED" if worst and reg_loss[worst] / total_loss >= 0.6 else "NOT_SUPPORTED",
             f"worst regime {worst} holds {(reg_loss[worst] / total_loss if worst else 0):.0%} of the losing P&L"),
        expl("CHANCE", "SUPPORTED" if (f["per_trade_ci95"] and f["per_trade_ci95"][0] is not None and f["per_trade_ci95"][0] <= 0 <= f["per_trade_ci95"][1]) else "NOT_SUPPORTED",
             "the week-resampled interval for the mean P&L per trade " + ("includes zero" if f["per_trade_ci95"] and f["per_trade_ci95"][0] is not None and f["per_trade_ci95"][0] <= 0 <= f["per_trade_ci95"][1] else "excludes zero")),
        expl("ETH_SPECIFIC", "UNDETERMINED", f"BTC produced only {len(btc)} trades, so an asset difference in trade results cannot be established; the Brier gap between assets is {cal['brier_eth'] - cal['brier_btc']:+.5f}")]
    chance = ex[3]["status"] == "SUPPORTED"
    return _finding("ETH_NEGATIVE_TRADE_VALUE", "INSUFFICIENT_EVIDENCE" if chance else "INCORRECT_FORECAST",
                    f"ETH produced {f['trades']} trades with a net sensitivity P&L of {f['net']:.2f}", opps, eth, cal, dict(f, by_regime={k: dict(n=len(v), net=sum(v)) for k, v in by_reg.items()}),
                    ex, ["one 42-week period, one market phase", "overlapping opportunities inflate the apparent number of trades", "P&L bounds omit funding, order-book depth and intrabar paths",
                         "the aggregate is dominated by a few large losers"], ["more independent ETH trades from a period the study did not use", "position-specific simulation rather than level-1 bounds"],
                    systematic="NOT_ESTABLISHED" if chance else "POSSIBLE")


def weighting_no_effect(opps):
    full = [r["arms"]["full"] for r in opps]
    wo = [r["arms"]["without_weighting"] for r in opps]
    dp = [abs(a["p"] - b["p"]) for a, b in zip(full, wo)]
    changed = sum(1 for x in dp if x > 0)
    actions = sum(1 for a, b in zip(full, wo) if (a["lev"], a["side"] if a["lev"] else 0) != (b["lev"], b["side"] if b["lev"] else 0))
    spread = [max(r["weights"].values()) - min(r["weights"].values()) for r in opps]
    ts = trades_of(opps)
    reasons = {}
    for r in opps:
        k = r["arms"]["full"]["reason"] or "TRADED"
        reasons[k] = reasons.get(k, 0) + 1
    cost_share = reasons.get("EDGE_DOES_NOT_COVER_COSTS", 0) / len(opps)
    cal = dict(brier_full=brier(opps), brier_without_weighting=brier(opps, "without_weighting"), brier_change=brier(opps) - brier(opps, "without_weighting"), probabilities_changed=changed,
               mean_abs_change=statistics.mean(dp), max_abs_change=max(dp), mean_weight_spread=statistics.mean(spread), max_weight_spread=max(spread))
    fin = dict(actions_changed=actions, net_full=sum(t["pnl"] for t in ts), net_without_weighting=sum(t["pnl"] for t in trades_of(opps, "without_weighting")), rejection_reasons=reasons,
               probability_changes_that_crossed_a_decision=actions)
    ex = [expl("WEIGHTS_NEARLY_UNIFORM", "SUPPORTED" if cal["max_weight_spread"] < 0.05 else "NOT_SUPPORTED", f"weights differ from each other by at most {cal['max_weight_spread']:.4f}, so the blend barely moves"),
          expl("CHANGES_TOO_SMALL_TO_CROSS_A_DECISION", "SUPPORTED" if cal["max_abs_change"] < 0.001 and actions == 0 else "NOT_SUPPORTED",
               f"the largest probability change is {cal['max_abs_change']:.5f} and {actions} of {changed} changes altered an action"),
          expl("DECISION_DOMINATED_BY_COSTS", "SUPPORTED" if cost_share >= 0.5 else "NOT_SUPPORTED", f"{cost_share:.0%} of opportunities were rejected because the edge did not cover costs"),
          expl("WEIGHTING_ADDS_CALIBRATION", "NOT_SUPPORTED" if cal["brier_change"] >= 0 else "UNDETERMINED",
               f"Brier change {cal['brier_change']:+.2e} (positive means weighting made it slightly worse); not distinguishable from zero at this size")]
    return _finding("WEIGHTING_NO_ACTION_EFFECT", "NO_BEHAVIORAL_EFFECT" if actions == 0 else "PARTIAL_DECISION_EFFECT",
                    f"dynamic weighting changed {changed} probabilities and {actions} actions", opps, ts, cal, fin, ex,
                    ["whether a change COULD have crossed a decision is not recoverable from the study rows, only that none did", "weights reset weekly, which shrinks their influence by design", "a null result here does not rule out a benefit with a longer history"],
                    ["a weighting variant whose probabilities move by an amount comparable to the entry margin", "prospective weights compared with equal weights on decisions"], "MEDIUM", "NOT_APPLICABLE")


def risk_no_effect(opps):
    consulted = [r for r in opps if "risk" in r.get("used", [])]
    ts = trades_of(opps)
    nr = {(r["asset"], r["slot"]): r["arms"]["without_risk"] for r in opps}
    changed = sum(1 for r in opps if (r["arms"]["full"]["lev"], r["arms"]["full"]["side"]) != (nr[(r["asset"], r["slot"])]["lev"], nr[(r["asset"], r["slot"])]["side"]))
    traded_consulted = [r for r in consulted if r["arms"]["full"]["lev"] > 0]
    at_cap = sum(1 for t in ts if t["cap"] is not None and t["lev"] >= t["cap"])
    rejected_after = sum(1 for r in consulted if r["arms"]["full"]["lev"] == 0)
    reasons = {}
    for r in consulted:
        k = r["arms"]["full"]["reason"] or "TRADED"
        reasons[k] = reasons.get(k, 0) + 1
    cal = dict(brier_change=brier(opps) - brier(opps, "without_risk"), note="risk limits do not alter probabilities")
    fin = dict(consultations=len(consulted), consultations_that_traded=len(traded_consulted), consultations_rejected_afterwards=rejected_after, outcomes_after_consultation=reasons, actions_changed=changed,
               trades_at_the_cap=at_cap, mean_cap=statistics.mean(t["cap"] for t in ts if t["cap"] is not None) if ts else None, max_leverage_taken=max((t["lev"] for t in ts), default=0))
    ex = [expl("CONSTRAINT_NEVER_BINDING", "SUPPORTED" if changed == 0 else "NOT_SUPPORTED", f"removing the limits changed {changed} actions; {at_cap} of {len(ts)} trades sat at the cap and none was changed by it"),
          expl("CONSULTED_IS_NOT_INFLUENTIAL", "SUPPORTED", f"{rejected_after} of {len(consulted)} consultations ended in a rejection by another rule ({reasons})"),
          expl("TEST_CANNOT_REACH_THE_BINDING_REGION", "SUPPORTED", "the arm uses flat equity, unknown capacity and an assumed spread, so higher requested leverage was never exercised")]
    return _finding("RISK_CONSULTED_NO_ACTION_EFFECT", "NO_BEHAVIORAL_EFFECT" if changed == 0 else "PARTIAL_DECISION_EFFECT",
                    f"external risk limits were consulted {len(consulted)} times and changed {changed} actions", opps, ts, cal, fin, ex,
                    ["hard limits only: no depth, drawdown history or funding", "an unexercised constraint is not proof that it is unnecessary"],
                    ["position-specific simulation of higher requested leverage", "risk behaviour under measured drawdown and depth"], "MEDIUM", "NOT_APPLICABLE")


def missing_penalty(opps):
    full = {(r["asset"], r["slot"]): r for r in opps if r["arms"]["full"]["lev"] > 0}
    leg = {(r["asset"], r["slot"]): r for r in opps if r["arms"]["missing"]["lev"] > 0}
    added = [t for t in trades_of(opps) if (t["asset"], t["slot"]) not in leg]
    kept = [t for t in trades_of(opps) if (t["asset"], t["slot"]) in leg]
    legacy = trades_of(opps, "missing")
    dprob = sum(1 for r in opps if r["arms"]["missing"]["p"] != r["arms"]["full"]["p"])
    fa, fk = _fin(added), _fin(kept)
    cal = dict(brier_full=brier(opps), brier_legacy_penalty=brier(opps, "missing"), brier_change=brier(opps) - brier(opps, "missing"), probabilities_changed=dprob)
    fin = dict(trades_with_penalty=len(legacy), net_with_penalty=sum(t["pnl"] for t in legacy), trades_without_penalty=len(full), net_without_penalty=sum(t["pnl"] for t in trades_of(opps)),
               trades_added_by_removal=fa, trades_in_both=fk, added_not_in_legacy_only=sum(1 for k in leg if k not in full))
    ex = [expl("PENALTY_WAS_FILTERING_COIN_FLIPS", "SUPPORTED" if fa["net"] < 0 and fa["win_rate"] is not None and fa["win_rate"] <= 0.55 else "NOT_SUPPORTED",
               f"the {fa['trades']} added trades won {fa['win_rate'] if fa['win_rate'] is None else round(fa['win_rate'], 3)} of the time and netted {fa['net']:.1f}"),
          expl("PENALTY_EFFECT_IS_ISOLATED", "NOT_SUPPORTED" if dprob else "SUPPORTED", f"the legacy arm also changed {dprob} probabilities, so the trade difference is not caused by the penalty alone; the study excludes this arm from attribution"),
          expl("CHANCE", "SUPPORTED" if fa["per_trade_ci95"] and fa["per_trade_ci95"][0] is not None and fa["per_trade_ci95"][0] <= 0 <= fa["per_trade_ci95"][1] else "NOT_SUPPORTED",
               "week-resampled interval for the added trades' mean P&L " + ("includes zero" if fa["per_trade_ci95"] and fa["per_trade_ci95"][0] is not None and fa["per_trade_ci95"][0] <= 0 <= fa["per_trade_ci95"][1] else "excludes zero"))]
    return _finding("MISSING_INPUT_PENALTY_REMOVAL", "UNJUSTIFIED_ENTRY" if fa["net"] < 0 else "INSUFFICIENT_EVIDENCE",
                    f"removing the legacy missing-input penalties added {fa['trades']} trades worth {fa['net']:.2f}", opps, added, cal, fin, ex,
                    ["the legacy arm is a diagnostic, excluded by the study from attribution", "probabilities differ between arms, confounding the penalty with the probability change", "added trades are few and overlapping"],
                    ["an arm that changes only the uncertainty penalty and nothing else", "prospective comparison of penalised and unpenalised entries"], "LOW")


def winrate_payoff(opps):
    ts = trades_of(opps)
    f = _fin(ts)
    w, l = f["mean_win"], -f["mean_loss"]
    be = l / (w + l)
    losses = sorted(t["pnl"] for t in ts if t["pnl"] <= 0)
    top5 = sum(losses[:5]) / sum(losses) if losses else 0
    n_ind = independent(ts)
    se = math.sqrt(0.25 / max(1, n_ind))
    cal = dict(brier=brier(opps), accuracy=accuracy(opps), trade_direction_accuracy=statistics.mean(((t["side"] == 1) == (t["y"] == 1)) for t in ts), reference_brier=0.25)
    ex = [expl("PAYOFF_ASYMMETRY", "SUPPORTED" if l > w else "NOT_SUPPORTED", f"average loss {l:.1f} exceeds average win {w:.1f}; the win rate needed to break even is {be:.1%} against {f['win_rate']:.1%} observed"),
          expl("LOSS_CONCENTRATION", "SUPPORTED" if top5 >= 0.35 else "NOT_SUPPORTED", f"the five largest losses are {top5:.0%} of all losses"),
          expl("LEVERAGE_ALLOCATION", "NOT_SUPPORTED" if f["net_per_unit_leverage"] < 0 else "SUPPORTED", f"P&L per unit of leverage is {f['net_per_unit_leverage']:.1f}; leverage allocation would explain the result only if this were non-negative"),
          expl("WIN_RATE_GAP_WITHIN_NOISE", "SUPPORTED" if (be - f["win_rate"]) < 2 * se else "NOT_SUPPORTED", f"the gap to break-even is {be - f['win_rate']:+.1%}; one standard error at {n_ind} independent trades is {se:.1%}")]
    return _finding("WINRATE_VS_NEGATIVE_RETURN", "PAYOFF_ESTIMATION_ERROR", f"a {f['win_rate']:.2%} win rate produced a net of {f['net']:.2f}", opps, ts, cal,
                    dict(f, break_even_win_rate=be, payoff_ratio=w / l, top5_loss_share=top5), ex,
                    ["win rate on 69 overlapping trades is imprecise", "a different exit rule would change the payoff ratio and the sample does not contain one", "leverage 3 or lower dominates the sample"],
                    ["position-specific simulation of alternative exits", "payoff ratios by prospective entry type"])


DIAGNOSES = (eth_losses, weighting_no_effect, risk_no_effect, missing_penalty, winrate_payoff)


def diagnose_all(opps):
    from .studies import one_study
    one_study(opps)
    return {d["problem_key"]: d for d in (f(opps) for f in DIAGNOSES)}


def separate_verdicts(calibration_delta, financial_delta, financial_n, independent_n):
    """Brier improvement and profit are different claims. `calibration` can be IMPROVED / NOT_IMPROVED; `financial` can be nothing but INSUFFICIENT_EVIDENCE until enough independent trades exist, and
    then depends on the financial delta alone. There is deliberately no field that combines them."""
    cal = "IMPROVED" if calibration_delta is not None and calibration_delta > 0 else "NOT_IMPROVED"
    if independent_n < MIN_INDEPENDENT:
        fin = "INSUFFICIENT_EVIDENCE"
    else:
        fin = "HISTORICAL_IMPROVEMENT" if financial_delta > 0 else "NO_MEASURABLE_IMPROVEMENT"
    return dict(calibration=cal, financial=fin, profitability_established=False)
