"""Autonomous self-improvement: mistake identification, persistent memory and bounded challenger research.

Lifecycle of a challenger: BACKTEST -> WALK_FORWARD -> PROSPECTIVE_SHADOW -> REVIEW -> VALIDATED | REJECTED.
Nothing here can reach Central, a paper portfolio or an order. A VALIDATED challenger is only RECORDED as awaiting publication approval: the externally published
incumbent stays unchanged until a person approves a promotion."""
import hashlib
import itertools
import json
import math

import evaluate as E
import stats
from classify import Params, classify_series
from transitions import transitions as find_transitions

PROPOSALS = {
    "FALSE_TRANSITION": dict(change="confirm_bars", direction=+1, why="confirmed changes that revert within a few bars: require more confirming bars"),
    "EXCESSIVE_SWITCHING": dict(change="confirm_bars", direction=+1, why="too many confirmed changes in a short window: widen the hysteresis"),
    "LATE_SHOCK_DETECTION": dict(change="trend_window", direction=-1, why="a shock was not reflected in volatility class for several bars: use a shorter window"),
    "DIRECTION_CONTRADICTED": dict(change="trend_z_threshold", direction=+1, why="confirmed direction contradicted by later returns: require a stronger trend"),
}


def mistake_id(alg, asset, open_ms, kind):
    return hashlib.sha256(f"{alg}|{asset}|{open_ms}|{kind}".encode()).hexdigest()[:20]


def find_mistakes(asset, bars, rows, algorithm_id, proto, now_ms):
    """Mistakes judged ONLY against later market behaviour, each recorded with the information that existed when the label was published."""
    L = proto["learning"]
    fwd = L["mistake_forward_bars"]
    out = []
    trs = find_transitions(rows, proto["transitions"]["false_transition_within_bars"])
    for t in trs:
        if t["reverted"] == 1 and "unknown" not in (t["from_regime"], t["to_regime"]):
            r = rows[t["i"]]
            out.append(dict(kind="FALSE_TRANSITION", open_ms=r["open_ms"], regime=t["to_regime"], confidence=r["confidence"], cutoff=r["classification_available_ms"],
                            subsequent=dict(reverted_to=t["from_regime"], resolved_open_ms=t["resolved_open_ms"]), impact=dict(bars_in_wrong_regime=(t["resolved_open_ms"] - r["open_ms"]) // 14_400_000),
                            flags=[t["to_regime"].split("_")[0]], provenance=r.get("provenance")))
    for i in range(len(rows) - fwd):
        r = rows[i]
        reg = r["confirmed_regime"]
        sec = r.get("secondary") or {}
        if bars[i + fwd]["open_ms"] - bars[i]["open_ms"] != fwd * 14_400_000:
            continue
        if reg.startswith(("bullish", "bearish")) and r.get("vol"):
            ret = math.log(bars[i + fwd]["close"] / bars[i]["close"])
            sg = 1 if reg.startswith("bullish") else -1
            scale = r["vol"] * math.sqrt(fwd)
            if sg * ret < -L["mistake_sigma"] * scale:
                flags = [reg.split("_")[0]] + (["exhaustion"] if sec.get("momentum_exhaustion") else []) + (["tf_conflict"] if sec.get("timeframe_conflict") else [])
                out.append(dict(kind="DIRECTION_CONTRADICTED", open_ms=r["open_ms"], regime=reg, confidence=r["confidence"], cutoff=r["classification_available_ms"],
                                subsequent=dict(forward_return=ret, in_vol_units=ret / scale, bars=fwd), impact=dict(edge=sg * ret / scale), flags=flags, provenance=r.get("provenance")))
        if sec.get("abnormal_move"):
            nxt = rows[i:i + 4]
            if all(x["confirmed_regime"].endswith(("_low", "_normal")) for x in nxt if x["confirmed_regime"] != "unknown") and len(nxt) == 4:
                out.append(dict(kind="LATE_SHOCK_DETECTION", open_ms=r["open_ms"], regime=reg, confidence=r["confidence"], cutoff=r["classification_available_ms"],
                                subsequent=dict(still_not_high_for_bars=4), impact=dict(), flags=[reg.split("_")[-1]], provenance=r.get("provenance")))
    for i in range(24, len(rows)):
        window = rows[i - 24:i + 1]
        ch = sum(1 for a, b in zip(window, window[1:]) if a["confirmed_regime"] != b["confirmed_regime"])
        if ch >= 4 and (i % 24 == 0):
            out.append(dict(kind="EXCESSIVE_SWITCHING", open_ms=rows[i]["open_ms"], regime=rows[i]["confirmed_regime"], confidence=rows[i]["confidence"], cutoff=rows[i]["classification_available_ms"],
                            subsequent=dict(changes_in_24_bars=ch), impact=dict(changes=ch), flags=[], provenance=rows[i].get("provenance")))
    for m in out:
        m["signature"] = "|".join([m["kind"], asset, m["regime"].split("_")[0] if m["kind"] != "EXCESSIVE_SWITCHING" else "any"] + sorted(m["flags"]))
        m["mistake_id"] = mistake_id(algorithm_id, asset, m["open_ms"], m["kind"])
    return out


def record_mistakes(db, algorithm_id, asset, mistakes, now_ms):
    new = 0
    for m in mistakes:
        cur = db.execute("INSERT OR IGNORE INTO regime_mistakes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (m["mistake_id"], algorithm_id, asset, m["open_ms"], m["kind"], m["signature"], m["regime"], m["confidence"], m["cutoff"],
                          json.dumps(m["subsequent"], sort_keys=True), json.dumps(m["impact"], sort_keys=True), now_ms, m["provenance"] or "HISTORICAL_RECONSTRUCTION"))
        if cur.rowcount:
            new += 1
            db.execute("INSERT OR IGNORE INTO regime_mistake_dispositions VALUES(?,?,?,?,?)", (m["mistake_id"], now_ms, "OPEN", None, None))
            db.execute("INSERT INTO regime_learning_memory(signature,kind,asset,count,first_ms,last_ms,detail,proposed_correction,disposition) VALUES(?,?,?,?,?,?,?,?,?) "
                       "ON CONFLICT(signature) DO UPDATE SET count=count+1, last_ms=excluded.last_ms",
                       (m["signature"], m["kind"], asset, 1, m["open_ms"], m["open_ms"], json.dumps(dict(flags=m["flags"])),
                        json.dumps(PROPOSALS.get(m["kind"])), "OPEN"))
    return new


def config_hash(params):
    return hashlib.sha256(json.dumps(params.as_dict(), sort_keys=True).encode()).hexdigest()[:20]


def candidates(db, incumbent, proto, recurring_kinds, limit):
    """Bounded, memory-aware proposals: grid points not tried before, ordered so that corrections proposed for RECURRING mistakes come first."""
    g = proto["learning"]["grid"]
    tried = {r[0] for r in db.execute("SELECT config_hash FROM regime_algorithms")} | {r[0] for r in db.execute("SELECT config_hash FROM regime_experiments")}
    active = db.execute("SELECT COUNT(*) FROM regime_challengers WHERE stage NOT IN ('REJECTED','VALIDATED')").fetchone()[0]
    room = max(0, min(limit, proto["learning"]["max_active_challengers"] - active))
    if not room:
        return []
    pool = []
    for tz, tw, cb, vq in itertools.product(g["trend_z_threshold"], g["trend_window"], g["confirm_bars"], g["vol_quantiles"]):
        p = Params(**{**incumbent.as_dict(), "trend_z_threshold": tz, "trend_window": tw, "confirm_bars": cb, "vol_low_quantile": vq[0], "vol_high_quantile": vq[1]})
        if config_hash(p) in tried or p == incumbent:
            continue
        changed = [k for k in ("trend_z_threshold", "trend_window", "confirm_bars", "vol_low_quantile") if getattr(p, k) != getattr(incumbent, k)]
        score = 0
        for kind in recurring_kinds:
            prop = PROPOSALS.get(kind)
            if prop and prop["change"] in changed:
                cur, new = getattr(incumbent, prop["change"]), getattr(p, prop["change"])
                if (new - cur) * prop["direction"] > 0:
                    score += 2
        pool.append((-score, len(changed), config_hash(p), p, [k for k in recurring_kinds if PROPOSALS.get(k, {}).get("change") in changed]))
    pool.sort(key=lambda x: x[:3])
    return [(p, why) for _, _, _, p, why in pool[:room]]


def split_thirds(keys):
    n = len(keys)
    return [keys[:n // 3], keys[n // 3:2 * n // 3], keys[2 * n // 3:]]


def evaluate_candidate(bars_by_asset, incumbent, cand, proto, now_ms):
    """Backtest + walk-forward of one challenger against the incumbent on identical bars (historical reconstruction evidence only)."""
    e = proto["evaluation"]
    fwd = e["forward_bars"]
    seed = f"{incumbent.algorithm_id()}>{cand.algorithm_id()}"
    inc_f, ch_f, per_asset, sw_i, sw_c, cov_i, cov_c = {}, {}, {}, [], [], 0, 0
    for asset, bars in bars_by_asset.items():
        ri, rc = classify_series(bars, incumbent), classify_series(bars, cand)
        inc_f[asset], ch_f[asset] = E.forward_rows(bars, ri, fwd), E.forward_rows(bars, rc, fwd)
        sw_i.append(E.switch_rate(ri)), sw_c.append(E.switch_rate(rc))
        cov_i += sum(1 for r in ri if r["confirmed_regime"] != "unknown")
        cov_c += sum(1 for r in rc if r["confirmed_regime"] != "unknown")
        per_asset[asset] = len(inc_f[asset])
    cmp_all, (qi, ei, qc, ec) = E.paired_compare(inc_f, ch_f, proto, fwd, seed)
    kq, ke = cmp_all.pop("_keys")
    si = [x for x in sw_i if x is not None]
    sc = [x for x in sw_c if x is not None]
    switch_ratio = (stats.mean(sc) / stats.mean(si)) if si and sc and stats.mean(si) > 0 else None
    cov_ratio = (cov_c / cov_i) if cov_i else None
    verdict, reason = E.challenger_verdict(cmp_all, switch_ratio, cov_ratio, proto)
    # walk-forward: improvement must hold in at least two of three chronological segments
    folds = []
    for seg in split_thirds(kq):
        dq = [qc[k]["qlike"] - qi[k]["qlike"] for k in seg]
        folds.append(dict(n=len(dq), qlike_delta=stats.mean(dq) if dq else None))
    for seg, f in zip(split_thirds(ke), folds):
        de = [ec[k]["edge"] - ei[k]["edge"] for k in seg]
        f["edge_delta"] = stats.mean(de) if de else None
    consistent = sum(1 for f in folds if (f["qlike_delta"] is not None and f["qlike_delta"] < 0) or (f["edge_delta"] is not None and f["edge_delta"] > 0))
    if verdict == "IMPROVED" and consistent < 2:
        verdict, reason = "NO_MEASURABLE_IMPROVEMENT", f"improved overall but only {consistent} of 3 chronological segments agree"
    ps = [x for x in (cmp_all["p_qlike"], cmp_all["p_edge"]) if x is not None]
    p = min(1.0, min(ps) * 2) if ps else None                          # two predeclared targets: Bonferroni inside the experiment, Holm across the family afterwards
    return dict(verdict=verdict, reason=reason, comparison=cmp_all, walk_forward=folds, switch_ratio=switch_ratio, coverage_ratio=cov_ratio, p_value=p, matched=per_asset)


def run_experiments(db, bars_by_asset, incumbent, proto, now_ms, recurring_kinds, budget=None):
    """One bounded round: pick unseen configurations, backtest them, adjust the family's p-values (Holm) and advance the lifecycle."""
    out = []
    family = "baseline-grid-v1"
    for cand, why in candidates(db, incumbent, proto, recurring_kinds, proto["learning"]["max_new_challengers_per_run"]):
        if budget is not None and budget.exhausted(20):
            break
        res = evaluate_candidate(bars_by_asset, incumbent, cand, proto, now_ms)
        alg, ch = cand.algorithm_id(), config_hash(cand)
        db.execute("INSERT OR IGNORE INTO regime_algorithms VALUES(?,?,?,?,?,?,?,?,?)",
                   (alg, cand.name, json.dumps(cand.as_dict(), sort_keys=True), ch, now_ms, "challenger", incumbent.algorithm_id(), "BACKTEST", json.dumps(why)))
        fam = [r for r in db.execute("SELECT p_value FROM regime_experiments WHERE family=? AND p_value IS NOT NULL", (family,))]
        pvals = [r[0] for r in fam] + ([res["p_value"]] if res["p_value"] is not None else [])
        adj = stats.holm(pvals)[-1] if res["p_value"] is not None and pvals else None
        verdict = res["verdict"]
        if verdict == "IMPROVED" and (adj is None or adj > 0.05):
            verdict, res["reason"] = "NO_MEASURABLE_IMPROVEMENT", f"improvement does not survive the multiple-testing correction (adjusted p={adj})"
        stage = {"IMPROVED": "PROSPECTIVE_SHADOW"}.get(verdict, "REJECTED")
        res["verdict"] = verdict
        db.execute("INSERT OR IGNORE INTO regime_experiments VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (hashlib.sha256(f"{alg}|BACKTEST".encode()).hexdigest()[:20], alg, ch, family, "BACKTEST", json.dumps(dict(addresses=why, params=cand.as_dict()), sort_keys=True),
                    json.dumps(res, sort_keys=True, default=str), res["p_value"], adj, verdict, now_ms))
        db.execute("INSERT OR REPLACE INTO regime_challengers VALUES(?,?,?,?)", (alg, stage, now_ms, res["reason"]))
        if stage == "REJECTED":
            db.execute("UPDATE regime_algorithms SET role='rejected', stage='REJECTED' WHERE algorithm_id=?", (alg,))
        else:
            db.execute("UPDATE regime_algorithms SET stage=? WHERE algorithm_id=?", (stage, alg))
        out.append(dict(algorithm=alg, verdict=verdict, reason=res["reason"], stage=stage, p_adjusted=adj))
    return out
