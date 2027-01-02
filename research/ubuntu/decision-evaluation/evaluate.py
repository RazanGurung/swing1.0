"""Evaluates every matured decision: links the existing settled evidence (Fusion's own results, the leverage engine's scenarios, Central's orders), classifies the FINANCIAL OUTCOME and
the DECISION QUALITY as two independent dimensions, and records root-cause associations.

No simulation is run here. A comparison that the existing engines have not settled stays pending, then UNRESOLVED with an explicit reason; it is never replaced by a scaled or invented
PnL. A hindsight-optimal outcome is stored separately and is never the primary estimate of a missed profit."""
import json

import database as D
import sources as S
from configuration import B, FINAL, LEARNABLE_EVIDENCE, canonical

CONFIRMED_LIKE = frozenset({"CONFIRMED_SIMULATION", "FUSION_PAPER", "CENTRAL_PAPER", "PROSPECTIVE_SIMULATION"})


def _band(proto, margin):
    return proto["outcome"]["neutral_band_fraction_of_margin"] * (margin or proto["alternatives"]["ORIGINAL_1X"]["margin_usd"])


# ---- evidence lookup -----------------------------------------------------------------------------------------------------------------
def leverage_alts(eng, r, cache):
    """The predeclared comparable alternatives for this decision, read from the leverage engine's registered scenarios. Each entry: status OK|PENDING|UNRESOLVED|INFEASIBLE|MISSING with a reason."""
    key = (r["asset"], r["slot"])
    if key not in cache:
        try:
            cache[key] = S.leverage_opportunity(eng.paths.leverage_db, *key)
        except S.Unavailable as e:
            cache[key] = e
    opp = cache[key]
    cfgs = eng.proto["alternatives"]
    names = [k for k in cfgs if isinstance(cfgs[k], dict) and "relation" in cfgs[k]]
    if isinstance(opp, S.Unavailable):
        return {n: dict(status="MISSING", reason="LEVERAGE_SOURCE_UNAVAILABLE", detail=str(opp)) for n in names}, None
    if opp is None:
        return {n: dict(status="MISSING", reason="LEVERAGE_OPPORTUNITY_NOT_REGISTERED") for n in names}, None
    out = {}
    side = r["side"]
    for n in names:
        c = cfgs[n]
        want = side if c["relation"] == "ORIGINAL" else -side if side else None
        if want is None:
            out[n] = dict(status="MISSING", reason="NO_DIRECTION_FOR_COMPARISON")
            continue
        hit = [s for s in opp["scenarios"] if s["side"] == want and s["leverage"] == c["leverage"] and abs(s["margin_usd"] - c["margin_usd"]) < 1e-9]
        if not hit:
            out[n] = dict(status="MISSING", reason="NO_COMPARABLE_SCENARIO_REGISTERED", detail=f"side {want}, {c['leverage']}x, ${c['margin_usd']:g}", opportunity_id=opp["opportunity_id"])
            continue
        s = hit[0]
        base = dict(opportunity_id=opp["opportunity_id"], scenario_id=s["scenario_id"], protocol=opp["protocol"], margin=s["margin_usd"], evidence=s["evidence"], mae=s["mae_usd"], liquidated=s["liquidated"],
                    provenance=opp["provenance"])
        if not s["feasible"]:
            out[n] = dict(base, status="INFEASIBLE", reason=s["infeasible_reason"] or "INFEASIBLE")
        elif s["status"] is None:
            q = s["qstate"]
            out[n] = dict(base, status="UNRESOLVED" if q == "GAVE_UP" else "PENDING", reason=(s["qreason"] or "GAVE_UP") if q == "GAVE_UP" else "SCENARIO_NOT_YET_SETTLED")
        elif s["evidence"] in ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE") and s["net_pnl_usd"] is not None:
            out[n] = dict(base, status="OK", net=s["net_pnl_usd"])
        elif s["evidence"] == "INFEASIBLE":
            out[n] = dict(base, status="INFEASIBLE", reason="INFEASIBLE")
        else:
            out[n] = dict(base, status="UNRESOLVED", reason=s["evidence"])
    best = None
    for s in opp["scenarios"]:
        if s["evidence"] in ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE") and s["net_pnl_usd"] is not None and (best is None or s["net_pnl_usd"] > best["net_pnl_usd"]):
            best = s
    hind = dict(cell=f"side {best['side']} | {best['leverage']}x | ${best['margin_usd']:g}", net=best["net_pnl_usd"], note="HINDSIGHT: not an achievable policy") if best else None
    return out, hind


def fusion_alt_fallback(eng, r):
    cf = S.fusion_counterfactual(eng.paths.fusion_db, r["source_decision_id"]) if r["source_engine"] == "FUSION" else None
    if cf and cf["net_pnl_usd"] is not None:
        return dict(status="OK", net=cf["net_pnl_usd"], margin=eng.proto["alternatives"]["ORIGINAL_1X"]["margin_usd"], evidence=cf["evidence"] or "POSITION_SPECIFIC_SIMULATION", scenario_id=None,
                    opportunity_id=None, protocol="fusion-counterfactual", mae=None, liquidated=0, provenance="HISTORICAL_RECONSTRUCTION", fallback="fusion_counterfactuals")
    return None


# ---- classification ------------------------------------------------------------------------------------------------------------------
def alt_outcome(proto, alt):
    if alt is None or alt["status"] in ("MISSING", "PENDING"):
        return "INSUFFICIENT_EVIDENCE"
    if alt["status"] == "UNRESOLVED":
        return "UNRESOLVED"
    if alt["status"] == "INFEASIBLE":
        return "INFEASIBLE_ALTERNATIVE"
    band = _band(proto, alt["margin"])
    return "MISSED_PROFIT" if alt["net"] > band else "AVOIDED_LOSS" if alt["net"] < -band else "FINANCIALLY_NEUTRAL"


def root_causes(r, conds, res, alts, att):
    """Associations, never proven causes. Each carries its evidence and an explicit confidence; an unexplained outcome says so."""
    out = []
    names = {c["condition"] for c in conds}
    if r["action"] == "NO_TRADE":
        m = {"NEGATIVE_EXPECTED_VALUE": "COST_ESTIMATION", "EDGE_BELOW_MINIMUM": "TRADE_ELIGIBILITY", "EXCESSIVE_SHRINKAGE": "PROBABILITY_SHRINKAGE", "MODEL_DISAGREEMENT": "DISAGREEMENT_PENALTY",
             "REGIME_UNKNOWN": "MARKET_REGIME", "STALE_OR_MISSING_INPUT": "MARKET_DATA_QUALITY", "MARKET_EVIDENCE_MISSING": "MARKET_DATA_QUALITY", "INSUFFICIENT_CAPITAL": "CAPITAL_ALLOCATION",
             "EXISTING_EXPOSURE": "CAPITAL_ALLOCATION", "NO_RELIABLE_MODEL": "MODEL_SELECTION", "KNOWLEDGE_VETO": "TRADE_ELIGIBILITY", "RISK_BUDGET": "LEVERAGE", "DRAWDOWN_PAUSE": "CAPITAL_ALLOCATION"}
        for c in conds:
            if c["condition"] in m:
                out.append(dict(cause=m[c["condition"]], evidence=f"{c['condition']} ({c['role']})", confidence="ASSOCIATION"))
        if "NEGATIVE_EXPECTED_VALUE" in names:
            out.append(dict(cause="EXPECTED_MOVE_ESTIMATE", evidence="the expected move did not cover the cost estimate", confidence="ASSOCIATION"))
        return out or [dict(cause="UNEXPLAINED", evidence="no recorded condition", confidence="NONE")]
    if res and res.get("net") is not None and res["net"] < 0:
        if att and (att.get("prediction") or {}).get("price_direction_correct") is False:
            out.append(dict(cause="FORECAST_DIRECTION", evidence="the price moved against the forecast direction", confidence="ASSOCIATION"))
        if res.get("liquidated"):
            out.append(dict(cause="LIQUIDATION", evidence="the position was liquidated", confidence="DIRECT"))
        a1 = alts.get("ORIGINAL_1X")
        if a1 and a1["status"] == "OK" and r["leverage"] and r["leverage"] > 1 and res["net"] < a1["net"] and a1["net"] < 0:
            out.append(dict(cause="LEVERAGE", evidence=f"same direction at 1x lost {a1['net']:.2f}; the position lost {res['net']:.2f}", confidence="ASSOCIATION", impact_usd=round(res["net"] - a1["net"], 4)))
        if res.get("funding") is not None and res["funding"] < 0 and abs(res["funding"]) > 0.25 * abs(res["net"]):
            out.append(dict(cause="FUNDING", evidence=f"funding {res['funding']:.2f} of the {res['net']:.2f} loss", confidence="DIRECT"))
        if res.get("mfe") and res["mfe"] >= 2 * abs(res["net"]):
            out.append(dict(cause="EXIT_TIMING", evidence="the position was ahead by at least twice the final loss", confidence="ASSOCIATION"))
        bps = ((att or {}).get("entry") or {}).get("entry_cost_bps")
        if bps is not None and bps >= 5:
            out.append(dict(cause="ENTRY_TIMING", evidence=f"entry cost {bps} bps", confidence="ASSOCIATION"))
        if not out:
            out.append(dict(cause="UNEXPLAINED", evidence="no component stands out; may be an ordinary loss within the risk distribution", confidence="NONE"))
    return out


def trade_quality(eng, r, res, alts, conds):
    q = eng.proto["quality"]
    flags, notes = [], []
    lim = []
    if not (1 <= r["leverage"] <= 20) and r["source_engine"] == "FUSION":
        flags.append("LEVERAGE_OUT_OF_RANGE")
    if r["margin_usd"] is not None and r["margin_usd"] <= 0:
        flags.append("INVALID_MARGIN")
    if r["provenance"] == "PROSPECTIVE_SHADOW" and r["source_registered_ms"] and r["source_registered_ms"] > r["target_ms"] + eng.proto["prospective_eligibility_ms"]:
        flags.append("LATE_REGISTRATION_LABELLED_PROSPECTIVE")
    if flags:
        return "PROCESS_VIOLATION", dict(violations=flags), lim
    risky = []
    if res.get("liquidated"):
        risky.append("liquidated")
    if res.get("mae") is not None and r["margin_usd"] and abs(res["mae"]) >= q["near_liquidation_mae_fraction"] * r["margin_usd"]:
        risky.append("adverse excursion reached at least half of the margin")
    if r["uncertainty"] is not None and r["uncertainty"] >= q["high_uncertainty"]:
        risky.append(f"uncertainty {r['uncertainty']:.2f} was high when the trade was taken")
    if r["risk_budget_usd"] and res.get("net") is not None and res["net"] < -q["risk_overrun_multiple"] * r["risk_budget_usd"]:
        risky.append("the loss exceeded the risk budget by more than 50%")
    if risky:
        return "QUESTIONABLE", dict(reasons=risky), lim
    if res.get("evidence") not in CONFIRMED_LIKE and res.get("evidence") is not None and res.get("evidence") not in LEARNABLE_EVIDENCE:
        return "INSUFFICIENT_EVIDENCE", dict(reasons=["settlement evidence is not of a confirmable class"]), ["evidence class " + str(res.get("evidence"))]
    lim.append("one trade cannot establish skill or luck")
    return "SUPPORTED_BY_AVAILABLE_EVIDENCE", dict(reasons=["recorded process within limits; no risk flag"]), lim


def abstention_quality(eng, r, conds, alt, outcome):
    blocking = {c["condition"] for c in conds if c["blocking"]}
    lim = ["a single abstention cannot establish that a rule is too strict or too loose"]
    if outcome in ("INSUFFICIENT_EVIDENCE", "UNRESOLVED"):
        return "INSUFFICIENT_EVIDENCE", dict(reasons=["the alternative outcome is not available"]), lim
    if outcome == "MISSED_PROFIT":
        if blocking and blocking <= {"EDGE_BELOW_MINIMUM"}:
            return "QUESTIONABLE", dict(reasons=["the only blocking condition was a threshold (minimum edge); expected value was not negative"]), lim
        if "NEGATIVE_EXPECTED_VALUE" in blocking:
            return "SUPPORTED_BY_AVAILABLE_EVIDENCE", dict(reasons=["expected value net of costs was not positive ex ante; the later profit does not by itself make the rejection wrong"]), lim
        return "SUPPORTED_BY_AVAILABLE_EVIDENCE", dict(reasons=["rejected by " + ", ".join(sorted(blocking)) if blocking else "rejected by a recorded condition"]), lim
    return "SUPPORTED_BY_AVAILABLE_EVIDENCE", dict(reasons=["abstention did not forgo a profit" if outcome != "AVOIDED_LOSS" else "abstention avoided a loss"]), lim


DISPOSITION = {("SUPPORTED_BY_AVAILABLE_EVIDENCE", "PROFIT"): "INVESTIGATE_REPEATABLE_SUCCESS", ("SUPPORTED_BY_AVAILABLE_EVIDENCE", "LOSS"): "PRESERVE_AND_MONITOR",
               ("QUESTIONABLE", "PROFIT"): "INVESTIGATE_FAVORABLE_RANDOMNESS", ("QUESTIONABLE", "LOSS"): "INVESTIGATE_CORRECTION", ("SUPPORTED_BY_AVAILABLE_EVIDENCE", "AVOIDED_LOSS"): "EVALUATE_PROTECTIVE_RULE",
               ("SUPPORTED_BY_AVAILABLE_EVIDENCE", "MISSED_PROFIT"): "MONITOR_RESTRICTION", ("QUESTIONABLE", "MISSED_PROFIT"): "EVALUATE_EXCESSIVE_RESTRICTION"}


def disposition(quality, fin, execution_poor=False):
    if quality == "PROCESS_VIOLATION":
        return "REVIEW_PROCESS_VIOLATION"
    if execution_poor:
        return "IMPROVE_EXECUTION"
    if quality == "INSUFFICIENT_EVIDENCE" or fin == "UNRESOLVED":
        return "CONTINUE_OBSERVING"
    return DISPOSITION.get((quality, fin), "NO_ACTION_ROUTINE")


# ---- evaluation of one decision --------------------------------------------------------------------------------------------------------
def _conds(eng, rid):
    return [dict(r) for r in eng.db.execute("SELECT condition,role,blocking,detail FROM abstention_conditions WHERE review_id=?", (rid,))]


# ---- semantic revision detection --------------------------------------------------------------------------------------------------------
# A revision is a change in what the evaluation SAYS. The attempt time, the revision number and the order of keys are operational and never make a revision; a retry that finds the same evidence is
# counted (review_status.attempts) and recorded as an attempt, not as another row of evidence. A RECURRING_WEAKNESS row is a labelled overlay on top of a base evaluation (patterns.mark_recurring):
# the base is what a fresh evaluation is compared with, so the overlay and the retry can never take turns writing revisions.
OVERLAY_QUALITY = "RECURRING_WEAKNESS"
_EV_COLS = ("financial_outcome", "alt_outcome", "realized_net_usd", "alt_name", "alt_net_usd", "alt_margin_usd", "alt_evidence", "alt_mae_usd", "hindsight_cell", "hindsight_net_usd",
            "quality", "learning_disposition", "root_causes", "supporting", "limitations", "evidence_provenance")


def _semantic_new(ev):
    return (ev["financial"], ev.get("alt_outcome"), ev.get("realized"), ev.get("alt_name"), ev.get("alt_net"), ev.get("alt_margin"), ev.get("alt_evidence"), ev.get("alt_mae"), ev.get("hind_cell"),
            ev.get("hind_net"), ev["quality"], ev["disposition"], canonical(ev["causes"]), canonical(ev["supporting"]), canonical(ev["limitations"]), ev["provenance"])


def _links_new(links):
    return sorted((n, a.get("opportunity_id"), a.get("scenario_id"), a.get("protocol"), a.get("evidence"), a.get("net"), a["status"], a.get("reason")) for n, a in (links or {}).items())


def base_revision(eng, review_id):
    """The latest revision that is not a recurring-weakness overlay: what a fresh evaluation is compared with."""
    return eng.db.execute("SELECT * FROM decision_evaluations WHERE review_id=? AND quality<>? ORDER BY rev DESC LIMIT 1", (review_id, OVERLAY_QUALITY)).fetchone()


def is_repeat(eng, review_id, ev, links):
    b = base_revision(eng, review_id)
    if b is None or tuple(b[c] for c in _EV_COLS) != _semantic_new(ev):
        return False
    stored = sorted((x["alt_name"], x["opportunity_id"], x["scenario_id"], x["protocol_version"], x["evidence_class"], x["net_pnl_usd"], x["status"], x["reason"])
                    for x in eng.db.execute("SELECT * FROM outcome_links WHERE review_id=? AND rev=?", (review_id, b["rev"])))
    return stored == _links_new(links)


def _write(eng, r, st, status, reason, now, ev=None, links=None):
    rev = st["rev"]
    if ev is not None and is_repeat(eng, r["review_id"], ev, links):
        ev = None                                             # the same evaluation again: an attempt is recorded below, a revision is not
    if ev is not None:
        rev += 1
        eng.db.execute("""INSERT INTO decision_evaluations(review_id,rev,evaluated_ms,financial_outcome,alt_outcome,realized_net_usd,alt_name,alt_net_usd,alt_margin_usd,alt_evidence,alt_mae_usd,hindsight_cell,
                          hindsight_net_usd,quality,learning_disposition,root_causes,supporting,limitations,evidence_provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (r["review_id"], rev, now, ev["financial"], ev.get("alt_outcome"), ev.get("realized"), ev.get("alt_name"), ev.get("alt_net"), ev.get("alt_margin"), ev.get("alt_evidence"), ev.get("alt_mae"),
                        ev.get("hind_cell"), ev.get("hind_net"), ev["quality"], ev["disposition"], canonical(ev["causes"]), canonical(ev["supporting"]), canonical(ev["limitations"]), ev["provenance"]))
        for n, a in (links or {}).items():
            eng.db.execute("INSERT OR IGNORE INTO outcome_links VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (r["review_id"], rev, n, a.get("opportunity_id"), a.get("scenario_id"), a.get("protocol"), a.get("evidence"), a.get("net"), a["status"], a.get("reason")))
    eng.db.execute("UPDATE review_status SET status=?,reason=?,attempts=attempts+1,last_attempt_ms=?,updated_ms=?,rev=? WHERE review_id=?", (status, reason, now, now, rev, r["review_id"]))


def evaluate_one(eng, r, st, now, cache):
    proto = eng.proto
    conds = _conds(eng, r["review_id"])
    mature_for = now - st["matured_ms"]
    gave_up = mature_for > proto["maturity"]["unresolved_after_ms"]
    alts, hind = leverage_alts(eng, r, cache) if r["side"] else ({}, None)
    primary_name = proto["alternatives"]["primary"]
    primary = alts.get(primary_name)
    fb_used = None
    if (primary is None or primary["status"] != "OK") and r["action"] == "NO_TRADE":
        fb = fusion_alt_fallback(eng, r)
        if fb:
            primary, fb_used = fb, "fusion_counterfactuals"
            alts[primary_name] = fb
    prov = "HISTORICAL_RECONSTRUCTION" if (r["provenance"] != "PROSPECTIVE_SHADOW" or (primary or {}).get("provenance", "PROSPECTIVE_SHADOW") != "PROSPECTIVE_SHADOW") else "PROSPECTIVE_SHADOW"
    links = {n: a for n, a in alts.items()}
    if r["action"] == "NO_TRADE":
        if r["side"] is None:
            return _write(eng, r, st, "EXCLUDED_WITH_REASON", "NO_DIRECTION_AVAILABLE: the decision ended before a forecast direction existed, so no counterfactual direction is defined", now,
                          ev=dict(financial="UNRESOLVED", alt_outcome="INSUFFICIENT_EVIDENCE", quality="INSUFFICIENT_EVIDENCE", disposition="CONTINUE_OBSERVING", causes=[dict(cause="UNEXPLAINED", evidence="no direction", confidence="NONE")],
                                  supporting=dict(first_reason=r["first_reason"]), limitations=["no forecast direction"], provenance=prov))
        if primary is None or primary["status"] in ("MISSING", "PENDING") or primary["status"] == "UNRESOLVED" and not gave_up:
            why = (primary or {}).get("reason", "NO_EVIDENCE")
            if gave_up:
                return _write(eng, r, st, "UNRESOLVED", f"UNRESOLVED_AFTER_{proto['maturity']['unresolved_after_ms'] // 3_600_000}H: {why}", now,
                              ev=dict(financial="UNRESOLVED", alt_outcome="UNRESOLVED", quality="INSUFFICIENT_EVIDENCE", disposition="CONTINUE_OBSERVING", causes=[dict(cause="MARKET_DATA_QUALITY", evidence=why, confidence="ASSOCIATION")],
                                      supporting=dict(reason=why), limitations=["alternative outcome never became available"], provenance=prov), links=links)
            return _write(eng, r, st, "AWAITING_EXECUTION_EVIDENCE", why, now)
        out = alt_outcome(proto, primary)
        fin = {"MISSED_PROFIT": "MISSED_PROFIT", "AVOIDED_LOSS": "AVOIDED_LOSS", "FINANCIALLY_NEUTRAL": "BREAK_EVEN", "INFEASIBLE_ALTERNATIVE": "BREAK_EVEN"}.get(out, "UNRESOLVED")
        qual, support, lim = abstention_quality(eng, r, conds, primary, out)
        if fb_used:
            lim.append("alternative taken from Fusion's own 1x counterfactual (HISTORICAL_RECONSTRUCTION)")
        causes = root_causes(r, conds, None, alts, None) if fin in ("MISSED_PROFIT", "AVOIDED_LOSS") else [dict(cause="UNEXPLAINED", evidence="neutral or unavailable alternative", confidence="NONE")]
        support.update(first_reason=r["first_reason"], conditions=[(c["condition"], c["role"], c["blocking"]) for c in conds],
                       relaxing_first_stop_alone_sufficient=(sum(c["blocking"] for c in conds) <= 1))
        within = None
        if primary.get("mae") is not None and r["risk_budget_usd"] is None:
            budget = eng.proto["outcome"]["reference_equity_usd"] * 0.01
            within = abs(primary["mae"]) <= budget
            support["alternative_within_original_risk_budget"] = within
        ev = dict(financial=fin, alt_outcome=out, alt_name=primary_name, alt_net=primary.get("net"), alt_margin=primary.get("margin"), alt_evidence=primary.get("evidence"), alt_mae=primary.get("mae"),
                  hind_cell=(hind or {}).get("cell"), hind_net=(hind or {}).get("net"), quality=qual, disposition=disposition(qual, fin), causes=causes, supporting=support, limitations=lim, provenance=prov)
        final = "UNRESOLVED" if out in ("UNRESOLVED", "INSUFFICIENT_EVIDENCE") else "EVALUATED"
        return _write(eng, r, st, final, f"abstention evaluated: {out}" if final == "EVALUATED" else f"alternative evidence is {out.lower()} after the waiting period", now, ev=ev, links=links)
    # ---- an executed decision ----
    res = None
    if r["source_engine"] == "FUSION":
        fr = S.fusion_result(eng.paths.fusion_db, r["source_decision_id"])
        if not fr.get("position"):
            if gave_up:
                return _write(eng, r, st, "UNRESOLVED", "UNRESOLVED_AFTER_48H: no position record exists for an accepted decision", now,
                              ev=dict(financial="UNRESOLVED", quality="INSUFFICIENT_EVIDENCE", disposition="CONTINUE_OBSERVING", causes=[dict(cause="INFRASTRUCTURE", evidence="no position", confidence="ASSOCIATION")],
                                      supporting={}, limitations=["position missing"], provenance=prov))
            return _write(eng, r, st, "AWAITING_EXECUTION_EVIDENCE", "POSITION_NOT_RECORDED", now)
        if not fr["has_result"] or fr["status"] == "UNRESOLVED":
            if gave_up:
                return _write(eng, r, st, "UNRESOLVED", "UNRESOLVED_AFTER_48H: settlement evidence never became available", now,
                              ev=dict(financial="UNRESOLVED", quality="INSUFFICIENT_EVIDENCE", disposition="CONTINUE_OBSERVING", causes=[dict(cause="MARKET_DATA_QUALITY", evidence="unresolved settlement", confidence="ASSOCIATION")],
                                      supporting={}, limitations=["unresolved settlement"], provenance=prov))
            return _write(eng, r, st, "AWAITING_EXECUTION_EVIDENCE", "SETTLEMENT_PENDING", now)
        res = dict(net=fr["net_pnl_usd"], liquidated=fr["liquidated"], mae=fr["mae_usd"], mfe=fr["mfe_usd"], funding=fr["funding_usd"], evidence="FUSION_PAPER" if fr["status"] in ("SETTLED", "LIQUIDATED") else fr["evidence"],
                   status=fr["status"], attribution=fr["attribution"])
    else:
        o = S.central_order(eng.paths.central_ledger, r["asset"], r["target_ms"])
        if o and o.get("not_entered_reason"):
            # Central's own ledger says this order was never entered (for example 'already exposed'): there is no position to close, so nothing is waited for. Recorded as a non-fill, never as a result.
            res = dict(net=0.0, liquidated=0, mae=None, mfe=None, funding=None, evidence="CENTRAL_PAPER", status="NOT_FILLED", attribution=None, central_not_entered=o["not_entered_reason"])
        elif not o or o["status"] != "closed" or o["pnl"] is None:
            if gave_up:
                return _write(eng, r, st, "UNRESOLVED", "UNRESOLVED_AFTER_48H: Central order never closed", now,
                              ev=dict(financial="UNRESOLVED", quality="INSUFFICIENT_EVIDENCE", disposition="CONTINUE_OBSERVING", causes=[dict(cause="INFRASTRUCTURE", evidence="open order", confidence="ASSOCIATION")],
                                      supporting={}, limitations=["order not closed"], provenance=prov))
            return _write(eng, r, st, "AWAITING_EXECUTION_EVIDENCE", "CENTRAL_ORDER_NOT_CLOSED", now)
        else:
            res = dict(net=o["pnl"], liquidated=0, mae=None, mfe=None, funding=None, evidence="CENTRAL_PAPER", status="SETTLED", attribution=None)
    margin = r["margin_usd"] or proto["alternatives"]["ORIGINAL_1X"]["margin_usd"]
    band = _band(proto, margin)
    if res["status"] == "NOT_FILLED":
        fin = "BREAK_EVEN"
    else:
        fin = "PROFIT" if res["net"] > band else "LOSS" if res["net"] < -band else "BREAK_EVEN"
    qual, support, lim = trade_quality(eng, r, res, alts, conds)
    causes = root_causes(r, conds, res, alts, res.get("attribution")) if fin == "LOSS" else ([] if fin != "PROFIT" else _profit_notes(r, res, alts))
    poor_exec = bool(fin in ("LOSS", "BREAK_EVEN") and (res.get("attribution") or {}).get("prediction", {}).get("price_direction_correct") is True)
    ev = dict(financial=fin, realized=res["net"], alt_name=primary_name, alt_net=(primary or {}).get("net"), alt_margin=(primary or {}).get("margin"), alt_evidence=(primary or {}).get("evidence"),
              alt_mae=(primary or {}).get("mae"), hind_cell=(hind or {}).get("cell"), hind_net=(hind or {}).get("net"), quality=qual, disposition=disposition(qual, fin, poor_exec), causes=causes,
              supporting=dict(support, leverage=r["leverage"], margin_usd=r["margin_usd"], liquidated=res["liquidated"], settlement_status=res["status"]), limitations=lim, provenance=prov)
    if res.get("central_not_entered"):
        ev["limitations"] = list(ev["limitations"]) + [f"Central never entered this order ({res['central_not_entered']}); there was no position, so no realised result exists"]
        ev["supporting"]["central_not_entered_reason"] = res["central_not_entered"]
        if str(st.get("prior_reason") or "").startswith("UNRESOLVED_AFTER_48H"):
            ev["limitations"].append("reclassified by reconciliation: an earlier revision recorded UNRESOLVED_AFTER_48H: Central order never closed; that revision is preserved")
        lim = ev["limitations"]
    have_alt = primary is not None and primary["status"] == "OK"
    if not have_alt:
        ev["limitations"] = lim + [f"comparison with the 1x alternative unavailable: {(primary or {}).get('reason', 'not registered')}"]
        return _write(eng, r, st, "PARTIALLY_EVALUATED" if not gave_up else "EVALUATED", "realised outcome evaluated; alternatives unavailable: " + str((primary or {}).get("reason", "not registered")), now, ev=ev, links=links)
    return _write(eng, r, st, "EVALUATED", "trade evaluated with realised and alternative evidence", now, ev=ev, links=links)


def _profit_notes(r, res, alts):
    """Why a profitable trade should be questioned before it is reinforced: market move, leverage necessity, and danger on the way."""
    out = []
    a1 = alts.get("ORIGINAL_1X")
    if a1 and a1["status"] == "OK" and a1["net"] > 0 and r["leverage"] and r["leverage"] > 1:
        out.append(dict(cause="LEVERAGE", evidence=f"the same direction at 1x earned {a1['net']:.2f}; the leveraged position earned {res['net']:.2f}", confidence="ASSOCIATION"))
    if a1 and a1["status"] == "OK" and a1["net"] > 0 and (not r["leverage"] or r["leverage"] <= 1):
        out.append(dict(cause="FORECAST_DIRECTION", evidence="the direction was correct and a 1x position profited", confidence="ASSOCIATION"))
    return out or [dict(cause="UNEXPLAINED", evidence="success not decomposed; no evidence yet that it is repeatable", confidence="NONE")]


RETRY_FREE_ATTEMPTS = 2
RETRY_BASE_MS = 15 * 60 * 1000
RETRY_CAP_MS = 6 * 3600 * 1000

# What a waiting review is waiting FOR. The class says whether waiting can ever help (a record that is missing at the source will not appear by itself) and is published, never stored in a frozen record.
BLOCKER_CLASSES = {
    "LEVERAGE_OPPORTUNITY_NOT_REGISTERED": "MISSING_SOURCE_RECORD", "NO_COMPARABLE_SCENARIO_REGISTERED": "MISSING_SOURCE_RECORD", "NO_DIRECTION_FOR_COMPARISON": "MISSING_SOURCE_RECORD",
    "POSITION_NOT_RECORDED": "MISSING_SOURCE_RECORD", "NO_EVIDENCE": "MISSING_SOURCE_RECORD",
    "SCENARIO_NOT_YET_SETTLED": "PENDING_SETTLEMENT", "SETTLEMENT_PENDING": "PENDING_SETTLEMENT", "CENTRAL_ORDER_NOT_CLOSED": "PENDING_SETTLEMENT",
    "LEVERAGE_SOURCE_UNAVAILABLE": "SOURCE_UNREADABLE",
}


def blocker_of(reason):
    return BLOCKER_CLASSES.get((reason or "").split(":")[0].strip(), "UNCLASSIFIED")


def central_reclassification_candidates(eng, now, limit):
    """Reviews an earlier release closed as 'UNRESOLVED_AFTER_48H: Central order never closed' although Central's ledger shows the order was never entered. Bounded and idempotent: once re-evaluated
    the review is EVALUATED and is not selected again. The earlier revision is append-only and stays; the new revision records the reclassification."""
    out = []
    for r in eng.db.execute("""SELECT r.*, s.status AS st_status, s.reason AS st_reason, s.matured_ms, s.rev, s.attempts FROM decision_reviews r JOIN review_status s ON s.review_id=r.review_id
                               WHERE r.source_engine='CENTRAL' AND s.status='UNRESOLVED' AND s.reason LIKE 'UNRESOLVED_AFTER_48H: Central order never closed%' ORDER BY s.matured_ms LIMIT ?""", (limit,)).fetchall():
        o = S.central_order(eng.paths.central_ledger, r["asset"], r["target_ms"])
        if o and o.get("not_entered_reason"):
            out.append(r)
    return out


def run(eng, now):
    proto = eng.proto
    cache = {}
    lim = proto["resources"]["max_rows_per_run"]
    give_up = proto["maturity"]["unresolved_after_ms"]
    # Bounded exponential backoff for reviews waiting on evidence: the first RETRY_FREE_ATTEMPTS are immediate, then the wait doubles from RETRY_BASE_MS up to RETRY_CAP_MS. The give-up time always overrides
    # the wait, so a review is never held past the moment it must be finalised. Evidence that has not changed is not re-read every tick.
    due = ("(s.status<>'AWAITING_EXECUTION_EVIDENCE' OR s.attempts<? OR s.last_attempt_ms IS NULL OR ?-s.last_attempt_ms >= MIN(?, ?*(1<<MIN(s.attempts-?,10))) OR ?-s.matured_ms > ?)")
    dparams = (RETRY_FREE_ATTEMPTS, now, RETRY_CAP_MS, RETRY_BASE_MS, RETRY_FREE_ATTEMPTS, now, give_up)
    rows = eng.db.execute("""SELECT r.*, s.status AS st_status, s.reason AS st_reason, s.matured_ms, s.rev, s.attempts FROM decision_reviews r JOIN review_status s ON s.review_id=r.review_id
                             WHERE s.status NOT IN ('EVALUATED','UNRESOLVED','EXCLUDED_WITH_REASON') AND s.matured_ms<=? AND """ + due + """ ORDER BY s.matured_ms LIMIT ?""", (now,) + dparams + (lim,)).fetchall()
    deferred = eng.db.execute("""SELECT count(*) FROM review_status s WHERE s.status='AWAITING_EXECUTION_EVIDENCE' AND s.matured_ms<=? AND NOT """ + due, (now,) + dparams).fetchone()[0]
    rows = list(rows) + central_reclassification_candidates(eng, now, lim)
    done = 0
    counts = {}
    for r in rows:
        st = dict(matured_ms=r["matured_ms"], rev=r["rev"], attempts=r["attempts"], prior_reason=r["st_reason"])
        try:
            with D.tx(eng.db):
                evaluate_one(eng, r, st, now, cache)
        except Exception as e:      # a bad record must not stop the queue; it is recorded and retried, never silently dropped
            D.incident(eng.db, now, "evaluation_failed", r["review_id"], f"{type(e).__name__}: {e}")
            counts["error"] = counts.get("error", 0) + 1
            continue
        s = eng.db.execute("SELECT status FROM review_status WHERE review_id=?", (r["review_id"],)).fetchone()[0]
        counts[s] = counts.get(s, 0) + 1
        done += s in FINAL
    return dict(examined=len(rows), finalised=done, by_status=counts, deferred_by_backoff=deferred)
