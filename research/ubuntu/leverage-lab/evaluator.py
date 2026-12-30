"""The independent evaluator. It reads the portfolios' immutable position rows and settled results and writes only evaluation rows; it can change no portfolio and no policy.

Unit of analysis: ONE opportunity matched across portfolios. The ~370 alternatives of one opportunity are never 370 observations. BTC and ETH opportunities of the same forecast slot share
a market path, so paired differences are summed per slot before the moving-block bootstrap. Only PROSPECTIVE_SHADOW opportunities count towards a conclusion; reconstructions are reported
separately. Holm correction runs across the whole comparison family; a validated improvement also needs the 16-week prospective requirement, confirmed evidence, and no extra tail risk."""
import json
import math
from collections import defaultdict

import stats
from configuration import B, canonical, digest

WEEK = 7 * 86_400_000


def series(db, portfolio_id, prospective_only=True):
    """{opportunity_id: dict(pnl, liq, confirmed, slot, decided_ms, asset, margin, leverage, action)} for resolved decisions. NOT_ELIGIBLE (no usable outcome) is excluded, not zero."""
    q = ("SELECT p.opportunity_id,p.action,p.net_pnl_usd,p.margin_usd,p.leverage,p.decided_ms,p.scenario_id,o.slot,o.asset,o.provenance,r.liquidated,r.evidence "
         "FROM leverage_positions p JOIN leverage_opportunities o ON o.opportunity_id=p.opportunity_id LEFT JOIN leverage_scenario_results r ON r.scenario_id=p.scenario_id WHERE p.portfolio_id=?")
    out = {}
    for r in db.execute(q, (portfolio_id,)):
        if prospective_only and r["provenance"] != "PROSPECTIVE_SHADOW":
            continue
        if r["action"] == "NOT_ELIGIBLE":
            continue
        if r["action"] == "TRADE":
            pnl, liq, conf = r["net_pnl_usd"], bool(r["liquidated"]), r["evidence"] == "CONFIRMED_SIMULATION"
        else:
            pnl, liq, conf = 0.0, False, True
        out[r["opportunity_id"]] = dict(pnl=pnl, liq=liq, confirmed=conf, slot=r["slot"], asset=r["asset"], decided_ms=r["decided_ms"], margin=r["margin_usd"], leverage=r["leverage"], action=r["action"])
    return out


def max_drawdown(pnls, initial):
    eq, peak, dd = initial, initial, 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak if peak > 0 else 0.0)
    return dd


def summarize(s, initial):
    ordered = sorted(s.values(), key=lambda x: x["decided_ms"])
    pnls = [x["pnl"] for x in ordered]
    n_tr = sum(1 for x in ordered if x["action"] == "TRADE")
    wins = sum(1 for x in ordered if x["action"] == "TRADE" and x["pnl"] > 0)
    return dict(opportunities=len(ordered), trades=n_tr, net_pnl_usd=round(sum(pnls), 4), roi=round(sum(pnls) / initial, 6), win_rate=round(wins / n_tr, 4) if n_tr else None,
                liquidations=sum(1 for x in ordered if x["liq"]), max_drawdown=round(max_drawdown(pnls, initial), 6),
                mean_pnl=round(sum(pnls) / len(pnls), 6) if pnls else None)


def compare(db, subject, versus, proto, subj_series=None, vs_series=None, prospective_only=True):
    """Matched paired comparison. Returns a report dict; the conclusion is one of the protocol's conclusions."""
    ev, acct = proto["evaluation"], proto["account"]
    a = subj_series if subj_series is not None else series(db, subject, prospective_only)
    b = vs_series if vs_series is not None else series(db, versus, prospective_only)
    common = sorted(set(a) & set(b), key=lambda k: (a[k]["decided_ms"], k))
    n = len(common)
    rep = dict(subject=subject, versus=versus, matched=n, prospective_only=prospective_only)
    if n == 0:
        return dict(rep, conclusion="INSUFFICIENT_EVIDENCE", reason="no matched opportunities yet", mean_diff_usd=None)
    by_slot = defaultdict(float)
    for k in common:
        by_slot[a[k]["slot"]] += a[k]["pnl"] - b[k]["pnl"]
    diffs = [by_slot[s] for s in sorted(by_slot)]
    mean = sum(diffs) / len(diffs)
    span = max(a[k]["decided_ms"] for k in common) - min(a[k]["decided_ms"] for k in common)
    weeks = span / WEEK
    conf_frac = sum(1 for k in common if a[k]["confirmed"] and b[k]["confirmed"]) / n
    sa, sb = summarize({k: a[k] for k in common}, acct["initial_equity_usd"]), summarize({k: b[k] for k in common}, acct["initial_equity_usd"])
    rep.update(slots=len(diffs), mean_diff_usd=round(mean, 6), total_diff_usd=round(sum(diffs), 4), weeks=round(weeks, 2), confirmed_fraction=round(conf_frac, 4), subject_summary=sa, versus_summary=sb,
               extra_drawdown=round(sa["max_drawdown"] - sb["max_drawdown"], 6), extra_liquidations=sa["liquidations"] - sb["liquidations"])
    if n < ev["min_matched_collecting"]:
        return dict(rep, conclusion="INSUFFICIENT_EVIDENCE", reason=f"{n} matched opportunities; at least {ev['min_matched_collecting']} are needed before any preliminary reading", ci=None, p=None)
    seed = digest(dict(s=subject, v=versus, n=n), 16)
    ci = stats.block_bootstrap_mean(diffs, ev["block"], ev["bootstrap_resamples"], ev["confidence"], seed)
    p = stats.bootstrap_p_le_zero(diffs, ev["block"], ev["bootstrap_resamples"], seed)
    rep.update(ci=ci, p=p)
    if n < ev["min_matched_for_conclusion"]:
        return dict(rep, conclusion="COLLECTING_EVIDENCE", reason=f"{n} of {ev['min_matched_for_conclusion']} matched opportunities needed for a conclusion; any difference is preliminary")
    if ci is None:
        return dict(rep, conclusion="INCONCLUSIVE", reason="too few independent slots for a block bootstrap")
    lo, hi = ci
    m = ev["equivalence_margin_usd"]
    if lo > 0:
        concl = "OUTPERFORMING"
    elif hi < 0:
        concl = "UNDERPERFORMING"
    elif lo > -m and hi < m:
        concl = "COMPARABLE"
    else:
        concl = "INCONCLUSIVE"
    rep["conclusion"] = concl
    rep["reason"] = "block-bootstrap interval of the matched mean difference"
    return rep


def validate(rep, p_adj, proto):
    """Upgrade OUTPERFORMING to VALIDATED_IMPROVEMENT only when every protocol requirement holds. Never relaxed."""
    ev = proto["evaluation"]
    rep = dict(rep, p_holm=p_adj)
    if rep["conclusion"] != "OUTPERFORMING":
        return rep
    why = []
    if p_adj is None or p_adj > ev["alpha"]:
        why.append("Holm-adjusted p-value above alpha")
    if rep["weeks"] < ev["min_prospective_weeks_validated"]:
        why.append(f"only {rep['weeks']:.1f} prospective weeks of {ev['min_prospective_weeks_validated']} required")
    if rep["confirmed_fraction"] < ev["min_confirmed_fraction"]:
        why.append("too little confirmed (non-estimated) evidence")
    if rep["extra_drawdown"] > ev["max_extra_drawdown_fraction"]:
        why.append("extra drawdown above the allowed margin")
    if rep["extra_liquidations"] > ev["max_extra_liquidations"]:
        why.append("more liquidations than the comparator")
    if why:
        rep["validation_blockers"] = why
    else:
        rep["conclusion"] = "VALIDATED_IMPROVEMENT"
    return rep


def comparison_family(eng):
    """The fixed set of pre-registered comparisons (the 'questions'). Pairs that do not exist yet are skipped."""
    ports = {r["portfolio_id"] for r in eng.db.execute("SELECT portfolio_id FROM leverage_portfolios")}
    fam = []
    for lev in eng.proto["portfolios"]["fixed"]:
        if lev != 1:
            fam.append(("Q1", f"Does {lev}x beat 1x?", f"lev-fixed-{lev}x", "lev-fixed-1x"))
    fam += [("Q2", "Does dynamic leverage beat a fixed 3x?", "lev-dynamic-leverage", "lev-fixed-3x"),
            ("Q3", "Does dynamic margin beat the fixed base margin at the same leverage?", "lev-dynamic-margin", "lev-fixed-3x"),
            ("Q4", "Does joint leverage and margin selection beat fixed 3x?", "lev-joint", "lev-fixed-3x"),
            ("Q4", "Does joint selection beat 1x?", "lev-joint", "lev-fixed-1x"),
            ("Q5", "Does equal-risk sizing beat 1x?", "lev-equal-risk", "lev-fixed-1x"),
            ("Q6", "Is the adaptive champion better than the frozen original?", "lev-adaptive-champion", "lev-frozen-champion"),
            ("Q7", "Does the joint policy beat never trading?", "lev-joint", "lev-no-trade"),
            ("Q7", "Does 1x beat never trading?", "lev-fixed-1x", "lev-no-trade"),
            ("Q8", "Does the joint policy beat the conservative benchmark?", "lev-joint", "lev-conservative")]
    for r in eng.db.execute("SELECT portfolio_id FROM leverage_portfolios WHERE kind='CHALLENGER'"):
        fam.append(("Q9", "Does this challenger beat the adaptive champion?", r["portfolio_id"], "lev-adaptive-champion"))
    return [f for f in fam if f[2] in ports and f[3] in ports]


def selected_series(eng, prospective_only=True):
    """What the primary systems actually did (Fusion's recorded paper outcome; NO_TRADE = 0). Only opportunities with a final recorded outcome are included; nothing is invented."""
    import sources as SRC
    db = eng.db
    refs = {}
    for r in db.execute("SELECT opportunity_id,original_action,source_refs,decided_ms,provenance FROM leverage_opportunities"):
        if prospective_only and r["provenance"] != "PROSPECTIVE_SHADOW":
            continue
        fid = json.loads(r["source_refs"]).get("fusion_decision")
        if fid:
            refs[r["opportunity_id"]] = (fid, r["original_action"], r["decided_ms"])
    res = SRC.fusion_results(eng.paths.fusion_db, [v[0] for v in refs.values()])
    out = {}
    meta = {r["opportunity_id"]: r for r in db.execute("SELECT opportunity_id,slot,asset FROM leverage_opportunities")}
    for oid, (fid, action, dec) in refs.items():
        if action == "NO_TRADE":
            pnl = 0.0
        elif fid in res and res[fid]["net_pnl_usd"] is not None and res[fid]["status"] in ("SETTLED", "LIQUIDATED", "NOT_FILLED"):
            pnl = res[fid]["net_pnl_usd"]
        else:
            continue
        out[oid] = dict(pnl=pnl, liq=bool(fid in res and res[fid]["status"] == "LIQUIDATED"), confirmed=True, slot=meta[oid]["slot"], asset=meta[oid]["asset"], decided_ms=dec, margin=None, leverage=None, action=action)
    return out


def run(eng, now):
    """Compute the whole family with Holm correction, store the evaluations append-only and return them."""
    proto = eng.proto
    reps = []
    for q, text, s, v in comparison_family(eng):
        r = compare(eng.db, s, v, proto)
        r.update(question=q, text=text)
        reps.append(r)
    sel = selected_series(eng)
    for pid in ("lev-joint", "lev-adaptive-champion", "lev-dynamic-leverage"):
        if eng.db.execute("SELECT 1 FROM leverage_portfolios WHERE portfolio_id=?", (pid,)).fetchone():
            r = compare(eng.db, pid, "selected-fusion", proto, vs_series=sel)
            r.update(question="Q10", text=f"Would {pid} have beaten what Fusion actually did?")
            reps.append(r)
    ps = [r.get("p") if r.get("p") is not None else 1.0 for r in reps]
    adj = stats.holm(ps) if ps else []
    out = []
    for r, pa in zip(reps, adj):
        out.append(validate(r, pa if r.get("p") is not None else None, proto))
    for r in out:
        eng.db.execute("INSERT INTO leverage_evaluations(at_ms,window,subject,versus,question,conclusion,body) VALUES(?,?,?,?,?,?,?)",
                       (now, "prospective", r["subject"], r["versus"], r["question"], r["conclusion"], canonical(r)))
    return out


def latest(db, subject, versus):
    r = db.execute("SELECT body FROM leverage_evaluations WHERE subject=? AND versus=? ORDER BY evaluation_id DESC LIMIT 1", (subject, versus)).fetchone()
    return json.loads(r[0]) if r else None


# ---- descriptive performance (never a claim of improvement) -----------------
def cell_stats(vals, liqs):
    n = len(vals)
    if not n:
        return None
    mean = sum(vals) / n
    sv = sorted(vals)
    sd = math.sqrt(sum((x - mean) ** 2 for x in vals) / (n - 1)) if n > 1 else None
    return dict(n=n, mean=round(mean, 6), median=round(sv[n // 2], 6), win_rate=round(sum(1 for x in vals if x > 0) / n, 4), liq_rate=round(sum(liqs) / n, 4), total=round(sum(vals), 6),
                worst=round(sv[0], 6), best=round(sv[-1], 6), sd=round(sd, 6) if sd is not None else None, sharpe=round(mean / sd, 4) if sd else None, max_drawdown=round(max_drawdown([v for v in vals], 1.0), 6))


def examples(db):
    """Opportunities whose outcomes are usable (the finalised example plus anything recovered since). An empty example is not an example of anything and is never yielded."""
    import portfolios as PF
    for r in db.execute("SELECT e.opportunity_id,e.known_ms,e.context_key,o.provenance,o.slot FROM leverage_learning_examples e JOIN leverage_opportunities o ON o.opportunity_id=e.opportunity_id ORDER BY o.decided_ms"):
        cells = PF.effective_cells(db, r["opportunity_id"])
        if cells:
            yield dict(oid=r["opportunity_id"], known=r["known_ms"], key=json.loads(r["context_key"]), cells=cells, provenance=r["provenance"], slot=r["slot"])
