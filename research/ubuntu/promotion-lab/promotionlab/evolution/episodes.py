"""General failure-pattern discovery over a registered study's opportunity population: direction asymmetry, regime and direction structure, loss clusters and episode sensitivity, leverage
contribution, chronological no-stacking replay of independent opportunities, uncertainty groups, and (only where member evidence exists) consensus and effective independent information.

Nothing here knows a date, a week, an asset or a regime by name. Every pattern is found from the data and every explanation is given a status by a rule in the code. Quantities the primary rows cannot supply
(gross versus cost, the fixed 1x alternative, per-member probabilities) are reported as UNAVAILABLE with the reason; they are never scaled, estimated or defaulted to zero."""
import statistics

from . import findings as FD

DAY_SLOTS = 6
ENTRY_OFFSET_SLOTS = 2        # the study slot is the DECISION slot; entry is at the open two slots later (verified against the entry time of all 66 audited trades), so a trade belongs to its ENTRY day
UNAVAILABLE = "UNAVAILABLE"


def _hit(r, arm="full"):
    return (r["arms"][arm]["p"] >= 0.5) == (r["y"] == 1)


# ---- direction ---------------------------------------------------------------------------------------------------------------------------------------------------------------------
def direction_profile(opps, asset, arm="full"):
    """The whole opportunity population of one asset, rejected opportunities included. A directional pattern among trades only means something relative to what was not traded."""
    xs = [r for r in opps if r["asset"] == asset]
    out = dict(asset=asset, opportunities=len(xs), sides={})
    for name, sign in (("long_leaning", 1), ("short_leaning", -1)):
        g = [r for r in xs if (r["arms"][arm]["p"] >= 0.5) == (sign == 1)]
        tr = [r for r in g if r["arms"][arm]["lev"] > 0]
        reasons = {}
        for r in g:
            k = r["arms"][arm]["reason"] or "TRADED"
            reasons[k] = reasons.get(k, 0) + 1
        edge = [abs(r["arms"][arm]["p"] - 0.5) for r in g]
        out["sides"][name] = dict(n=len(g), trades=len(tr), pass_rate=len(tr) / len(g) if g else None, mean_edge=statistics.mean(edge) if edge else None, direction_hit_rate=(sum(_hit(r, arm) for r in g) / len(g)) if g else None,
                                  realised_up_rate=(sum(r["y"] for r in g) / len(g)) if g else None, mean_p_up=statistics.mean(r["arms"][arm]["p"] for r in g) if g else None, reasons=reasons)
    L, S = out["sides"]["long_leaning"], out["sides"]["short_leaning"]
    mean_p, up = statistics.mean(r["arms"][arm]["p"] for r in xs), statistics.mean(r["y"] for r in xs)
    out.update(mean_p_up=mean_p, realised_up_rate=up, forecast_bias=mean_p - up)
    tr_l, tr_s = L["trades"], S["trades"]
    ex = []
    asym = L["pass_rate"] is not None and S["pass_rate"] is not None and (L["pass_rate"] > 3 * S["pass_rate"] or S["pass_rate"] > 3 * L["pass_rate"])
    ex.append(FD.expl("SELECTION_ASYMMETRY", "SUPPORTED" if asym else "NOT_SUPPORTED", f"pass rate {L['pass_rate']:.3f} for long-leaning versus {S['pass_rate']:.3f} for short-leaning opportunities"))
    ex.append(FD.expl("MEAN_FORECAST_BIAS", "SUPPORTED" if abs(out["forecast_bias"]) >= 0.01 else "NOT_SUPPORTED", f"mean forecast {mean_p:.4f} against realised up rate {up:.4f} (difference {out['forecast_bias']:+.4f}) over all {len(xs)} opportunities"))
    sel_gap = (L["direction_hit_rate"] or 0) - 0.5
    ex.append(FD.expl("DIRECTIONAL_SKILL_IN_SELECTED_SIDE", "NOT_SUPPORTED" if (L["direction_hit_rate"] or 0) <= 0.5 else "UNDETERMINED", f"long-leaning direction hit rate {L['direction_hit_rate']:.3f} ({sel_gap:+.3f} against a coin)"))
    ex.append(FD.expl("GENUINE_BULLISH_MARKET", "SUPPORTED" if up >= 0.55 else "NOT_SUPPORTED", f"realised up rate over the whole period was {up:.3f}"))
    out["competing_explanations"] = ex
    out["only_one_side_traded"] = (tr_l == 0) != (tr_s == 0)
    out["note"] = "an absence of one side among trades is not by itself evidence of model bias; compare pass rates, edges and realised hit rates above"
    return out


def regime_profile(trades):
    by, trend = {}, {}
    for t in trades:
        g = by.setdefault(t["regime"], dict(trades=0, wins=0, net=0.0))
        g["trades"] += 1
        g["wins"] += t["win"]
        g["net"] += t["pnl"]
        key = str(t["regime"]).rsplit("_", 1)[0] if t["regime"] else "unknown"       # '<trend>_<volatility>' labels aggregate to their trend part; an unknown regime stays unknown
        h = trend.setdefault(key, dict(trades=0, wins=0, net=0.0))
        h["trades"] += 1
        h["wins"] += t["win"]
        h["net"] += t["pnl"]
    return dict(by_regime=by, by_trend=trend)


# ---- episodes ----------------------------------------------------------------------------------------------------------------------------------------------------------------------
def loss_episodes(trades, unit="week", concentration=0.5):
    """Partition trades into time units, find where the loss sits, and test whether the whole result depends on one episode (leave-one-episode-out)."""
    key = (lambda t: t["week"]) if unit == "week" else (lambda t: (t["slot"] + ENTRY_OFFSET_SLOTS) // DAY_SLOTS)
    parts = {}
    for t in trades:
        parts.setdefault(key(t), []).append(t)
    total = sum(t["pnl"] for t in trades)
    rows = sorted(({"unit": k, "trades": len(v), "wins": sum(t["win"] for t in v), "net": sum(t["pnl"] for t in v), "same_direction_share": max(sum(1 for t in v if t["side"] == s) for s in (1, -1)) / len(v),
                    "min_gap_slots": (min((b["slot"] - a["slot"] for a, b in zip(sorted(v, key=lambda t: t["slot"]), sorted(v, key=lambda t: t["slot"])[1:])), default=None))} for k, v in parts.items()), key=lambda r: r["net"])
    neg = sum(r["net"] for r in rows if r["net"] < 0)
    gross_losing = sum(t["pnl"] for t in trades if t["pnl"] < 0)
    worst = rows[0] if rows else None
    loo = {r["unit"]: total - r["net"] for r in rows[:5]}
    share = (worst["net"] / neg) if worst and neg else 0
    flips = bool(worst) and total < 0 <= total - worst["net"]
    denominators = dict(
        sum_of_net_results_of_losing_units=neg, losing_units=sum(1 for r in rows if r["net"] < 0), units=len(rows),
        gross_losing_trades=gross_losing, worst_unit_gross_losing_trades=sum(t["pnl"] for t in (parts[worst["unit"]] if worst else []) if t["pnl"] < 0),
        aggregate_net=total)
    shares = {}
    if worst:
        shares = dict(
            worst_unit_net_over_net_of_losing_units=(worst["net"] / neg) if neg else None,
            worst_unit_net_over_gross_losing_trades=(worst["net"] / gross_losing) if gross_losing else None,
            worst_unit_gross_losing_over_gross_losing_trades=(denominators["worst_unit_gross_losing_trades"] / gross_losing) if gross_losing else None,
            worst_unit_net_over_aggregate_net=(worst["net"] / total) if total else None)
    return dict(unit=unit, episodes=len(rows), total=total, worst=worst, worst_share_of_losses=share, denominators=denominators, shares=shares,
                share_definition="worst_share_of_losses = net result of the worst unit / sum of the net results of all units that lost money; the other shares use the denominators listed beside them", net_without_worst=(total - worst["net"]) if worst else None, leave_one_out_top5=loo,
                result_depends_on_one_episode=bool(worst) and (share >= concentration or flips), sign_flips_without_worst=flips,
                other_units=dict(trades=len(trades) - (worst["trades"] if worst else 0), wins=sum(t["win"] for t in trades) - (worst["wins"] if worst else 0), net=(total - worst["net"]) if worst else None), ranked=rows[:5])


def concentration_within(trades, unit_key, unit_value, sub="day"):
    xs = [t for t in trades if t[unit_key] == unit_value]
    by = {}
    for t in xs:
        by.setdefault((t["slot"] + ENTRY_OFFSET_SLOTS) // DAY_SLOTS, []).append(t)
    days = sorted(({"day_index": k, "trades": len(v), "net": sum(t["pnl"] for t in v), "leverage": [t["lev"] for t in sorted(v, key=lambda t: t["slot"])]} for k, v in by.items()), key=lambda r: r["net"])
    return dict(trades=len(xs), wins=sum(t["win"] for t in xs), net=sum(t["pnl"] for t in xs), worst_day=days[0] if days else None, all_one_direction=len({t["side"] for t in xs}) == 1)


# ---- leverage ----------------------------------------------------------------------------------------------------------------------------------------------------------------------
def leverage_profile(trades, fixed_1x=None):
    """By leverage as taken. The fixed-1x alternative is accepted ONLY as externally computed position-specific results keyed by (asset, slot); it is never derived by dividing leveraged P&L."""
    by = {}
    for t in trades:
        g = by.setdefault(t["lev"], dict(trades=0, wins=0, net=0.0))
        g["trades"] += 1
        g["wins"] += t["win"]
        g["net"] += t["pnl"]
    out = dict(by_leverage=dict(sorted(by.items())), net_per_unit_leverage=sum(t["pnl"] / t["lev"] for t in trades),
               note="a profitable bucket of a few trades is not evidence that the leverage level is better")
    if fixed_1x is None:
        out["fixed_1x"] = dict(status=UNAVAILABLE, reason="position-specific 1x results are not part of the primary rows and leveraged P&L is not scaled")
    else:
        miss = [t for t in trades if (t["asset"], t["slot"]) not in fixed_1x]
        out["fixed_1x"] = dict(status=UNAVAILABLE if miss else "SUPPLIED_EXTERNALLY", missing=len(miss), net=sum(fixed_1x[(t["asset"], t["slot"])] for t in trades if (t["asset"], t["slot"]) in fixed_1x),
                               leverage_effect=(out and sum(t["pnl"] for t in trades) - sum(fixed_1x[(t["asset"], t["slot"])] for t in trades if (t["asset"], t["slot"]) in fixed_1x)) if not miss else None)
    return out


# ---- chronological portfolio-style replay of independent opportunities ---------------------------------------------------------------------------------------------------------------
def no_stacking_replay(trades, horizon=FD.HORIZON_SLOTS):
    """Accept the earliest opportunity and reject any that starts before the previous accepted one has settled, per asset: the behaviour of Fusion's existing one-position-per-asset rule.
    This reproduces a restriction that already exists; it does not replace it, and it is still not a continuous account (equity and margin are not tracked)."""
    kept, last = [], {}
    for t in sorted(trades, key=lambda t: (t["slot"], t["asset"])):
        if t["asset"] not in last or t["slot"] - last[t["asset"]] >= horizon:
            kept.append(t)
            last[t["asset"]] = t["slot"]
    return dict(independent=dict(trades=len(trades), net=sum(t["pnl"] for t in trades)), no_stacking=dict(trades=len(kept), net=sum(t["pnl"] for t in kept)),
                label="INDEPENDENT_OPPORTUNITY_SCENARIO_NOT_A_CONTINUOUS_PORTFOLIO")


# ---- uncertainty groups --------------------------------------------------------------------------------------------------------------------------------------------------------------
def uncertainty_groups(opps, asset=None, full="full", legacy="missing"):
    lk = {(r["asset"], r["slot"]): r for r in opps}
    tr = [t for t in FD.trades_of(opps, full) if asset in (None, t["asset"])]
    both, new = [], []
    for t in tr:
        (both if lk[(t["asset"], t["slot"])]["arms"][legacy]["lev"] > 0 else new).append(t)
    reasons = {}
    for t in new:
        k = lk[(t["asset"], t["slot"])]["arms"][legacy]["reason"] or "TRADED"
        reasons[k] = reasons.get(k, 0) + 1
    f = lambda xs: dict(trades=len(xs), wins=sum(t["win"] for t in xs), net=sum(t["pnl"] for t in xs), independent=FD.independent(xs))
    return dict(also_accepted_under_legacy=f(both), newly_accepted=f(new), legacy_rejection_reasons_of_newly_accepted=reasons,
                note="the legacy arm also changed probabilities, so this is a description of who was admitted, not proof that the penalty caused the difference")


# ---- evidence only an external audit supplies ------------------------------------------------------------------------------------------------------------------------------------
class AuditCsv:
    """The reconciliation fixture. Secondary evidence: it can verify and enrich a diagnosis, never replace the primary rows and never feed learning."""
    evidence_class = "AUDIT_FIXTURE_NOT_PRIMARY"
    MEMBERS = ("activity", "combined", "levels", "price", "structure", "volume_reference")

    def __init__(self, path):
        import csv
        with open(path, newline="", encoding="utf-8") as f:
            self.rows = list(csv.DictReader(f))
        self.by = {("ETH", int(r["Slot"])): r for r in self.rows}

    def net(self):
        return {k: float(r["Net USD"]) for k, r in self.by.items()}

    def fixed_1x(self):
        return {k: float(r["At 1x USD"]) for k, r in self.by.items()}

    def costs(self):
        g = sum(float(r["Gross USD"]) for r in self.rows)
        c = sum(float(r["Fees and slippage USD"]) for r in self.rows)
        n = sum(float(r["Net USD"]) for r in self.rows)
        return dict(status="SUPPLIED_BY_AUDIT_FIXTURE", gross=g, cost=c, net=n, consistent=abs(g - c - n) < 1e-6, gross_negative_before_costs=g < 0)

    def members(self):
        return [{m: float(r[m]) for m in self.MEMBERS} for r in sorted(self.rows, key=lambda r: int(r["Slot"]))], [int(r["Week"]) for r in sorted(self.rows, key=lambda r: int(r["Slot"]))]


def _corr(x, z):
    sx, sz = statistics.pstdev(x), statistics.pstdev(z)
    if not sx or not sz:
        return None
    mx, mz = statistics.mean(x), statistics.mean(z)
    return sum((p - mx) * (q - mz) for p, q in zip(x, z)) / len(x) / (sx * sz)


def _kish(rbar, m):
    return (m / (1 + (m - 1) * max(0.0, rbar))) if (m and rbar is not None) else None


def consensus(member_rows, weeks=None, outcomes=None, population="SELECTED_TRADES_ONLY"):
    """Do agreeing members add independent information? Two different correlations are reported and never merged:
      * PREDICTION correlation: do the members' probabilities move together across the sampled opportunities?
      * ERROR correlation: do their errors move together beyond what the shared outcome forces? The naive error (p - y) is dominated by y itself, which every member shares, so near-constant forecasts
        look perfectly 'correlated in error'. The measure reported as the error correlation is therefore taken WITHIN each outcome group (y = 0 and y = 1 pooled), which removes the shared outcome.
    Effective independent members use the Kish design effect m / (1 + (m-1) * mean pairwise correlation) and describe ONLY the population named in `population`: a sample of selected trades is
    range-restricted (chosen because the probabilities were high), which attenuates correlations, so it must not be read as a statement about all opportunities."""
    ms = sorted(member_rows[0])
    n = len(member_rows)
    mean = {m: statistics.mean(r[m] for r in member_rows) for m in ms}
    distinct = {m: len({round(r[m], 9) for r in member_rows}) for m in ms}
    agree = sum(1 for r in member_rows if all(r[m] > 0.5 for m in ms) or all(r[m] < 0.5 for m in ms)) / n
    varying = [m for m in ms if distinct[m] > 1]
    pairs = [(a, b) for i, a in enumerate(varying) for b in varying[i + 1:]]
    pc = [c for c in (_corr([r[a] for r in member_rows], [r[b] for r in member_rows]) for a, b in pairs) if c is not None]
    rbar = statistics.mean(pc) if pc else None
    out = dict(population=population, sampled_opportunities=n, mean_member_probability=mean, all_members_same_side_share=agree, distinct_values=distinct,
               members_with_no_variation=[m for m in ms if distinct[m] <= 1], members_varying=len(varying), nominal_members=len(ms),
               prediction_correlation=dict(mean_pairwise=rbar, effective_independent_members=_kish(rbar, len(varying))),
               reading="agreement among members that share inputs or produce few distinct values is weaker evidence than the member count suggests; this is a measurement, not a verdict on any model",
               population_limit="correlations describe the sampled opportunities only; whether they hold across all opportunities needs the members' probabilities for every opportunity, which the primary rows do not contain")
    out["mean_pairwise_correlation"], out["effective_independent_members"] = rbar, out["prediction_correlation"]["effective_independent_members"]
    if outcomes is not None and len(outcomes) == n:
        naive = [c for c in (_corr([r[a] - y for r, y in zip(member_rows, outcomes)], [r[b] - y for r, y in zip(member_rows, outcomes)]) for a, b in pairs) if c is not None]
        within = {}
        for y in set(outcomes):
            idx = [i for i, v in enumerate(outcomes) if v == y]
            if len(idx) >= 5:
                within[y] = [c for c in (_corr([member_rows[i][a] for i in idx], [member_rows[i][b] for i in idx]) for a, b in pairs) if c is not None]
        pooled = [statistics.mean(v[k] for v in within.values()) for k in range(len(pairs)) if all(len(v) > k for v in within.values())] if within else []
        wbar = statistics.mean(pooled) if pooled else None
        out["error_correlation"] = dict(naive_mean_pairwise=statistics.mean(naive) if naive else None, naive_note="dominated by the shared outcome; not evidence of correlated model error",
                                        within_outcome_mean_pairwise=wbar, effective_independent_members=_kish(wbar, len(varying)), outcome_groups={str(k): sum(1 for v in outcomes if v == k) for k in set(outcomes)})
    else:
        out["error_correlation"] = dict(status=UNAVAILABLE, reason="outcomes were not supplied")
    if weeks:
        wk = {}
        for r, w in zip(member_rows, weeks):
            wk.setdefault(w, []).append(r)
        out["distinct_values_by_week"] = {w: {m: len({round(r[m], 9) for r in rs}) for m in ms} for w, rs in sorted(wk.items(), key=lambda kv: -len(kv[1]))[:3]}
    return out
