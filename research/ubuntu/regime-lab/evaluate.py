"""Independent evaluation of regime recognition against PREDECLARED targets built from later market behaviour.

Market regimes have no observable ground truth, so a classifier is never scored against labels produced by its own rules. Two targets are fixed in the protocol:
  * volatility discrimination: QLIKE of a variance forecast that depends only on the volatility class (class mean of already-MATURED realized variance),
  * directional edge: sign(regime) x forward return, scaled by the trailing volatility.
Both use bars strictly after the classified bar; a forward value only becomes usable when its last bar had been observed (outcome_available_ms). Paired comparisons
use identical bars. Evidence classes (PROSPECTIVE / HISTORICAL_RECONSTRUCTION) are always evaluated separately."""
import math

import stats
from transitions import calibration

B = 14_400_000


def forward_rows(bars, rows, fwd):
    """Per classified bar: forward log return, forward realized variance (sum of squared next `fwd` returns) and the time the outcome became known.
    bars/rows are aligned lists of ONE asset (rows[i] classifies bars[i])."""
    out = []
    n = len(bars)
    for i in range(n - fwd):
        if bars[i + fwd]["open_ms"] - bars[i]["open_ms"] != fwd * B:
            continue
        if any(bars[i + k]["open_ms"] - bars[i + k - 1]["open_ms"] != B for k in range(1, fwd + 1)):
            continue
        rets = [math.log(bars[i + k]["close"] / bars[i + k - 1]["close"]) for k in range(1, fwd + 1)]
        r = rows[i]
        out.append(dict(i=i, open_ms=bars[i]["open_ms"], regime=r["confirmed_regime"], raw=r["raw_regime"], direction=r.get("direction"), volatility=r.get("volatility"),
                        vol=r.get("vol"), fwd_return=sum(rets), fwd_rv=sum(x * x for x in rets), available_ms=r["classification_available_ms"],
                        outcome_ms=max(rows[i + fwd]["source_observed_ms"], rows[i + fwd]["classification_available_ms"]), provenance=r.get("provenance", "HISTORICAL_RECONSTRUCTION")))
    return out


def vol_class(row):
    """The class the volatility forecast conditions on: the CONFIRMED regime's volatility level."""
    reg = row["regime"]
    return None if reg == "unknown" else reg.split("_")[1]


def qlike_series(frows, min_class_n=10):
    """Causal variance forecasts by volatility class and the per-bar QLIKE. Only outcomes already known at the bar's availability enter the class means."""
    import heapq
    pending, agg, tot_n, tot_s, out = [], {}, 0, 0.0, {}
    for k, r in enumerate(frows):
        while pending and pending[0][0] <= r["available_ms"]:
            _, j = heapq.heappop(pending)
            c = vol_class(frows[j])
            if c is not None:
                a = agg.setdefault(c, [0, 0.0])
                a[0] += 1
                a[1] += frows[j]["fwd_rv"]
            tot_n += 1
            tot_s += frows[j]["fwd_rv"]
        heapq.heappush(pending, (r["outcome_ms"], k))
        c = vol_class(r)
        if c is None:
            continue
        a = agg.get(c)
        h = (a[1] / a[0]) if a and a[0] >= min_class_n else None
        base = (tot_s / tot_n) if tot_n >= min_class_n else None
        if h and h > 0 and base and base > 0 and r["fwd_rv"] > 0:
            out[r["open_ms"]] = dict(qlike=math.log(h) + r["fwd_rv"] / h, qlike_base=math.log(base) + r["fwd_rv"] / base)
    return out


def edge_series(frows, fwd):
    out = {}
    for r in frows:
        d = r["direction"] if r["regime"] != "unknown" else None
        reg = r["regime"]
        sg = 1 if reg.startswith("bullish") else -1 if reg.startswith("bearish") else 0
        if reg == "unknown" or not r["vol"]:
            continue
        out[r["open_ms"]] = dict(edge=max(-5.0, min(5.0, sg * r["fwd_return"] / (r["vol"] * math.sqrt(fwd)))), directional=sg != 0,
                                 hit=(None if sg == 0 else int(sg * r["fwd_return"] > 0)))
    return out


def switch_rate(rows):
    known = [r for r in rows if r["confirmed_regime"] != "unknown"]
    if len(known) < 2:
        return None
    ch = sum(1 for a, b in zip(rows, rows[1:]) if a["confirmed_regime"] != b["confirmed_regime"] and "unknown" not in (a["confirmed_regime"], b["confirmed_regime"]))
    return 100.0 * ch / len(known)


def ci(values, proto, seed):
    e = proto["evaluation"]
    return stats.block_bootstrap_mean(values, e["block_bars"], e["bootstrap_resamples"], e["confidence"], seed)


def recognition_report(asset, bars, rows, proto, provenance=None, transitions_list=None, forecast_pairs=None, seed=""):
    """Everything measurable about regime recognition quality for one asset/algorithm/evidence class."""
    e = proto["evaluation"]
    fwd = e["forward_bars"]
    fr = [r for r in forward_rows(bars, rows, fwd) if provenance is None or r["provenance"] == provenance]
    n_known = sum(1 for r in rows if r["confirmed_regime"] != "unknown" and (provenance is None or r.get("provenance") == provenance))
    out = dict(asset=asset, provenance=provenance or "ALL", classified_bars=n_known, total_bars=len([r for r in rows if provenance is None or r.get("provenance") == provenance]),
               abstention_rate=None, switch_rate_per_100_bars=switch_rate([r for r in rows if provenance is None or r.get("provenance") == provenance]))
    tot = out["total_bars"]
    out["abstention_rate"] = None if not tot else 1 - n_known / tot
    q = qlike_series(fr)
    pairs = [v for v in q.values()]
    if len(pairs) >= e["min_observations"]:
        gain = [v["qlike_base"] - v["qlike"] for v in pairs]            # positive = the class-conditional variance forecast beats the unconditional one
        out["volatility_discrimination"] = dict(n=len(gain), qlike_gain_mean=stats.mean(gain), interval=ci(gain, proto, seed + ":q"), baseline="causal unconditional variance")
    else:
        out["volatility_discrimination"] = dict(n=len(pairs), status="INSUFFICIENT_EVIDENCE", qlike_gain_mean=None, interval=None)
    ed = edge_series(fr, fwd)
    ev = [v["edge"] for v in ed.values()]
    if len(ev) >= e["min_observations"]:
        hits = [v["hit"] for v in ed.values() if v["hit"] is not None]
        out["directional_edge"] = dict(n=len(ev), mean_edge=stats.mean(ev), interval=ci(ev, proto, seed + ":e"), directional_share=stats.mean(1 if v["directional"] else 0 for v in ed.values()),
                                       hit_rate=stats.mean(hits) if hits else None, hit_n=len(hits))
    else:
        out["directional_edge"] = dict(n=len(ev), status="INSUFFICIENT_EVIDENCE", mean_edge=None, interval=None)
    hv = [r["fwd_rv"] for r in fr if r["regime"].endswith("_high")]
    lv = [r["fwd_rv"] for r in fr if r["regime"].endswith("_low")]
    out["realized_variance_by_class"] = dict(high=stats.mean(hv) if hv else None, low=stats.mean(lv) if lv else None, n_high=len(hv), n_low=len(lv),
                                             ratio_high_to_low=(stats.mean(hv) / stats.mean(lv)) if hv and lv and stats.mean(lv) > 0 else None)
    if transitions_list is not None:
        res = [t for t in transitions_list if t["reverted"] is not None]
        out["transitions"] = dict(n=len(transitions_list), resolved=len(res), false_rate=(sum(t["reverted"] for t in res) / len(res)) if res else None,
                                  mean_detection_delay_bars=stats.mean(t["delay_bars"] for t in transitions_list) if transitions_list else None)
    if forecast_pairs is not None:
        out["transition_forecasts"] = calibration(forecast_pairs)
    return out


def keyed_series(frows_by_asset, fwd):
    """Per-asset causal series merged under (open_ms, asset) keys, so BTC and ETH never overwrite each other."""
    q, e = {}, {}
    for asset, fr in frows_by_asset.items():
        for t, v in qlike_series(fr).items():
            q[(t, asset)] = v
        for t, v in edge_series(fr, fwd).items():
            e[(t, asset)] = v
    return q, e


def paired_compare(inc_by_asset, ch_by_asset, proto, fwd, seed):
    """Challenger minus incumbent on IDENTICAL bars. Negative qlike_delta and positive edge_delta mean the challenger is better."""
    e = proto["evaluation"]
    qi, ei = keyed_series(inc_by_asset, fwd)
    qc, ec = keyed_series(ch_by_asset, fwd)
    kq = sorted(set(qi) & set(qc))
    ke = sorted(set(ei) & set(ec))
    dq = [qc[t]["qlike"] - qi[t]["qlike"] for t in kq]
    de = [ec[t]["edge"] - ei[t]["edge"] for t in ke]
    res = dict(matched_qlike=len(dq), matched_edge=len(de), qlike_delta=stats.mean(dq) if dq else None, edge_delta=stats.mean(de) if de else None,
               qlike_interval=ci(dq, proto, seed + ":dq") if len(dq) >= e["min_observations"] else None,
               edge_interval=ci(de, proto, seed + ":de") if len(de) >= e["min_observations"] else None)
    res["p_qlike"] = stats.bootstrap_p_le_zero([-x for x in dq], e["block_bars"], e["bootstrap_resamples"], seed + ":pq") if len(dq) >= e["min_observations"] else None
    res["p_edge"] = stats.bootstrap_p_le_zero(de, e["block_bars"], e["bootstrap_resamples"], seed + ":pe") if len(de) >= e["min_observations"] else None
    res["_keys"] = (kq, ke)
    return res, (qi, ei, qc, ec)


def challenger_verdict(cmp, switch_ratio, coverage_ratio, proto):
    """Backtest-stage rule (predeclared): at least one predeclared target improves by its threshold with an interval on the right side of zero, and no guardrail breaks."""
    imp = proto["evaluation"]["improvement"]
    if cmp["qlike_delta"] is None and cmp["edge_delta"] is None:
        return "INSUFFICIENT_EVIDENCE", "no matched observations"
    if switch_ratio is not None and switch_ratio > imp["max_switch_ratio"]:
        return "REJECTED", f"switches regimes {switch_ratio:.2f}x as often as the incumbent (limit {imp['max_switch_ratio']})"
    if coverage_ratio is not None and coverage_ratio < imp["min_coverage_ratio"]:
        return "REJECTED", f"classifies only {coverage_ratio:.0%} of the incumbent's bars (minimum {imp['min_coverage_ratio']:.0%})"
    good_q = cmp["qlike_delta"] is not None and cmp["qlike_delta"] <= imp["qlike_delta"] and cmp["qlike_interval"] and cmp["qlike_interval"][1] < 0
    good_e = cmp["edge_delta"] is not None and cmp["edge_delta"] >= imp["edge_delta"] and cmp["edge_interval"] and cmp["edge_interval"][0] > 0
    bad_q = cmp["qlike_interval"] and cmp["qlike_interval"][0] > 0
    bad_e = cmp["edge_interval"] and cmp["edge_interval"][1] < 0
    if (good_q or good_e) and not (bad_q or bad_e):
        return "IMPROVED", "a predeclared target improved beyond its threshold with an interval excluding zero"
    if bad_q or bad_e:
        return "REJECTED", "a predeclared target is significantly worse"
    return "NO_MEASURABLE_IMPROVEMENT", "no predeclared target moved beyond its threshold with an interval excluding zero"


def engine_status(report_pro, report_early, report_late, prospective_weeks, proto):
    """The engine's honest conclusion about its own recognition quality (see protocol status_rules). Returns (status, reason)."""
    e = proto["evaluation"]
    n = min(report_pro["volatility_discrimination"]["n"], report_pro["directional_edge"]["n"]) if report_pro else 0
    if n < e["min_observations"]:
        return "INSUFFICIENT_EVIDENCE", f"{n} prospective classifications with matured outcomes; {e['min_observations']} are required"
    def side(rep):
        v, d = rep["volatility_discrimination"], rep["directional_edge"]
        return v.get("qlike_gain_mean"), d.get("mean_edge")
    if report_early and report_late:
        (qe, ee), (ql, el) = side(report_early), side(report_late)
        if None not in (qe, ee, ql, el):
            if ql > qe and el > ee and ql - qe > 0 and el - ee > 0 and prospective_weeks < e["prospective_weeks_for_validation"]:
                return "IMPROVING", "the recent prospective window beats the earlier window on both predeclared targets (validation period not complete)"
            if ql < qe and el < ee:
                return "DETERIORATING", "the recent prospective window is worse than the earlier window on both predeclared targets"
    if prospective_weeks < e["prospective_weeks_for_validation"]:
        return "COLLECTING_EVIDENCE", f"{prospective_weeks:.1f} of {e['prospective_weeks_for_validation']} required prospective weeks"
    vi, di = report_pro["volatility_discrimination"].get("interval"), report_pro["directional_edge"].get("interval")
    if vi is None or di is None:
        return "INCONCLUSIVE", "intervals could not be estimated"
    if vi[0] > 0 and di[0] > 0:
        return "INCONCLUSIVE", "both targets show skill over their baselines, but the engine has not been compared with an earlier version on matched bars; improvement is not established"
    return "NO_MEASURABLE_IMPROVEMENT", "intervals include no skill above the baseline after the required prospective period"
