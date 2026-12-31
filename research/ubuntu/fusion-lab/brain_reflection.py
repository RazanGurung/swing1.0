"""Post-decision reflection and specialist accountability. Pure analysis of what Fusion already recorded: decisions, their inputs, positions, results, attributions and counterfactuals.
Nothing here predicts, sizes a trade, changes a policy or contacts a model.

Reflection is symmetric: a profit and a loss are put through the same questions, the same evidence gate and the same explanation rules. A single trade is weak evidence about its cause, so
a reflection states what was MEASURED and which explanations the measurements are consistent with; it never declares a cause that a lone outcome cannot establish, and it never
turns a reflection into a rule. Only repeated, independently validated patterns become skills (brain_skills.py).

Every question is answered from recorded measurements or listed as OPEN with the missing input named; an open question is research input, not an error."""
import json
import math

import correction as CR
from correction import evidence_gate
from reasoning_models import canonical, sha

VERSION = "reflection-v1"
# Interpretation thresholds. They describe what a measurement is called, not what to trade; every one is stored with the reflection so a later version can be compared.
RULES = dict(informative_move_over_cost=3.0,    # |price move| must be this many times the round-trip cost before the outcome says anything about the direction call
             uninformative_move_over_cost=1.5,  # below this the outcome is dominated by cost and noise
             leverage_dominant_share=0.5,       # |leverage effect| >= this share of |net| means leverage, not direction, drove the result
             giveback_capture_max=0.4,          # realised gross / best unrealised gross below this is an exit problem
             near_liquidation_mae_share=0.6,    # worst drawdown as a share of margin
             entry_cost_bps=5.0,
             specialist_majority=0.6)           # weight share that must agree for "the specialists called it" / "the specialists were wrong"


def _j(x, default=None):
    try:
        return json.loads(x) if isinstance(x, str) else (x if x is not None else default)
    except ValueError:
        return default


def _stage(stages, name):
    for s in _j(stages, []) or []:
        if s.get("stage") == name:
            return s
    return {}


def _side_of(p):
    return None if p is None or p == 0.5 else (1 if p > 0.5 else -1)


def decision_features(d, stages=None):
    """Point-in-time facts about a decision, usable BEFORE its outcome exists (so a skill can be matched at decision time). Only what the decision record itself holds."""
    st = stages if stages is not None else d["stages"]
    dis = (_stage(st, "DISAGREEMENT_AND_UNCERTAINTY").get("data") or {})
    u = d["uncertainty"]
    lev = d["leverage"]
    return dict(asset=d["asset"], regime=d["regime"] or ("FALLBACK:" + str(d["regime_fallback"]) if d["regime_fallback"] else "UNKNOWN"),
                side=d["side"] if d["action"] == "TRADE" else _side_of(d["p_fused"]),
                leverage_band=None if not lev else ("1-3" if lev <= 3 else "4-8" if lev <= 8 else "9-14" if lev <= 14 else "15-20"),
                families=("DISAGREE" if dis.get("family_conflict") else "AGREE") if dis else "UNKNOWN",
                uncertainty=None if u is None else ("LOW" if u < 0.2 else "MID" if u < 0.5 else "HIGH"),
                reason=(d["no_trade_reason"] or "UNRECORDED") if d["action"] == "NO_TRADE" else None,
                action=d["action"])


def resolve_outcome(db, d, att, res, outcome_lookup=None):
    """(outcome_up, source). LEDGER = the evaluator's scored outcome (strong). POSITION_PATH = the sign of the price move over the life of the position, which can be cut short by an exit
    (weak: reported and kept apart, never silently merged). (None, 'UNAVAILABLE') when nothing is recorded."""
    if outcome_lookup is not None:
        v = outcome_lookup(d["decision_id"])
        if v in (0, 1):
            return int(v), "LEDGER"
    y = ((att or {}).get("prediction") or {}).get("actual_up")
    if y in (0, 1):
        return int(y), "LEDGER"
    if res is not None and res["status"] in ("SETTLED", "LIQUIDATED") and res["entry_px"] and res["exit_px"] and res["exit_px"] != res["entry_px"]:
        return (1 if res["exit_px"] > res["entry_px"] else 0), "POSITION_PATH"
    return None, "UNAVAILABLE"


def _load(db, decision_id):
    d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (decision_id,)).fetchone()
    if d is None:
        raise KeyError(decision_id)
    ins = [dict(r) for r in db.execute("SELECT * FROM fusion_decision_inputs WHERE decision_id=? ORDER BY member", (decision_id,))]
    pos = db.execute("SELECT * FROM fusion_positions WHERE decision_id=?", (decision_id,)).fetchone()
    res = db.execute("SELECT * FROM fusion_position_results WHERE position_id=?", (pos["position_id"],)).fetchone() if pos else None
    att = None
    if pos:
        r = db.execute("SELECT body FROM fusion_attributions WHERE position_id=?", (pos["position_id"],)).fetchone()
        att = _j(r["body"]) if r else None
    cfs = {(r["kind"], r["leverage"]): dict(r) for r in db.execute("SELECT * FROM fusion_counterfactuals WHERE decision_id=?", (decision_id,))}
    return d, ins, pos, res, att, cfs


def _cf_pnl(cf):
    """A counterfactual P&L is usable only through the same evidence gate that governs everything else."""
    if cf is None:
        return None, ["NO_COUNTERFACTUAL"]
    ok, why = evidence_gate(cf["net_pnl_usd"], cf["evidence"], CR._flags_of(cf["body"]), CR._approx_of(cf["body"]))
    return (cf["net_pnl_usd"] if ok else None), why


def _specialist_view(ins, outcome_up, side):
    """What the eligible specialists said, by weight, against the realised direction."""
    el = [i for i in ins if i["eligible"] and i["weight"] > 0]
    tw = sum(i["weight"] for i in el)
    if not el or tw <= 0:
        return dict(n=0, weight_called_up=None, weight_correct=None, per_member=[])
    per = []
    wc = 0.0
    for i in el:
        called = _side_of(i["p_original"])
        ok = None if outcome_up is None or called is None else bool((called == 1) == (outcome_up == 1))
        if ok:
            wc += i["weight"]
        per.append(dict(member=i["member"], called_up=None if called is None else called == 1, correct=ok, weight=round(i["weight"], 6)))
    return dict(n=len(el), weight_called_up=round(sum(i["weight"] for i in el if i["p_original"] > 0.5) / tw, 4), weight_correct=None if outcome_up is None else round(wc / tw, 4), per_member=per)


def reflect(db, decision_id, now, *, outcome_lookup=None, base_margin_usd=None, version=VERSION, persist=True, loaded=None):
    """Reflect on one decision whose outcome is recorded. Returns the reflection dict, or None when the outcome is not yet recorded (nothing is written). Idempotent per (decision, version)."""
    d, ins, pos, res, att, cfs = loaded or _load(db, decision_id)
    f = decision_features(d)
    meas, questions, expl, reasons = {}, [], [], []
    if d["action"] == "TRADE":
        if pos is None or res is None:
            return None
        if res["status"] in ("NOT_FILLED", "UNRESOLVED"):
            out = _record(db, d, version, "NOT_FILLED" if res["status"] == "NOT_FILLED" else "INCONCLUSIVE", False, ["RESULT_" + res["status"]], dict(features=f, status=res["status"]),
                          [], [], "INSUFFICIENT_EVIDENCE", now, persist)
            return out
        net = res["net_pnl_usd"]
        ok, why = evidence_gate(net, res["evidence"], CR._flags_of(res["flags"]))
        reasons = why
        kind = "PROFITABLE_TRADE" if (net or 0) > 0 else "LOSING_TRADE" if (net or 0) < 0 else "BREAKEVEN_TRADE"
        notional = d["margin_usd"] * d["leverage"] if d["margin_usd"] and d["leverage"] else None
        costs = sum(x or 0.0 for x in (res["fees_usd"], res["slippage_usd"], res["funding_usd"]))
        move_bps = round((res["exit_px"] - res["entry_px"]) / res["entry_px"] * 1e4, 3) if res["entry_px"] and res["exit_px"] else None
        cost_bps = round(costs / notional * 1e4, 3) if notional else None
        side_move_bps = None if move_bps is None else move_bps * d["side"]
        up, src = resolve_outcome(db, d, att, res, outcome_lookup)
        dir_ok = None if up is None else bool((d["side"] == 1) == (up == 1))
        cf1, cf1_why = _cf_pnl(cfs.get(("LEVERAGE_1X", 1)))
        lev_effect = None if cf1 is None or net is None else round(net - cf1, 6)
        mfe, mae = res["mfe_usd"], res["mae_usd"]
        capture = round(res["gross_pnl_usd"] / mfe, 4) if mfe and mfe > 0 and res["gross_pnl_usd"] is not None else None
        entry_bps = ((att or {}).get("entry") or {}).get("entry_cost_bps")
        sv = _specialist_view(ins, up, d["side"])
        meas = dict(features=f, net_pnl_usd=net, return_on_margin=None if net is None or not d["margin_usd"] else round(net / d["margin_usd"], 6), costs_usd=round(costs, 6),
                    cost_share_of_gross=None if not res["gross_pnl_usd"] else round(costs / abs(res["gross_pnl_usd"]), 4), signed_move_bps=side_move_bps, round_trip_cost_bps=cost_bps,
                    outcome_up=up, outcome_source=src, direction_correct=dir_ok, expected_value_usd=d["ev_usd"], realised_minus_expected=None if net is None or d["ev_usd"] is None else round(net - d["ev_usd"], 6),
                    leverage=d["leverage"], one_x_net_pnl_usd=cf1, leverage_effect_usd=lev_effect, capture_ratio=capture, mae_share_of_margin=None if mae is None or not d["margin_usd"] else round(abs(mae) / d["margin_usd"], 4),
                    entry_cost_bps=entry_bps, exit_reason=res["exit_reason"], specialists=sv, liquidated=bool(res["liquidated"]))
        informative = None if side_move_bps is None or not cost_bps else abs(side_move_bps) >= RULES["informative_move_over_cost"] * cost_bps
        noise = None if side_move_bps is None or not cost_bps else abs(side_move_bps) < RULES["uninformative_move_over_cost"] * cost_bps
        questions = [
            _q("Was the direction call right?", dir_ok, "outcome_up", None if dir_ok is not None else "no recorded price direction for this opportunity"),
            _q("Did the specialists that carried the weight call the direction right?", None if sv["weight_correct"] is None else sv["weight_correct"] >= RULES["specialist_majority"], "specialists.weight_correct",
               None if sv["weight_correct"] is not None else "direction unknown or no eligible specialist"),
            _q("Was the price move large enough, relative to costs, to say anything about the direction call?", informative, "signed_move_bps, round_trip_cost_bps",
               None if informative is not None else "price move or cost unavailable"),
            _q("Did leverage change the result compared with 1x?", None if lev_effect is None else abs(lev_effect) >= RULES["leverage_dominant_share"] * abs(net or 0), "leverage_effect_usd",
               None if lev_effect is not None else "no usable 1x counterfactual: " + ",".join(cf1_why)),
            _q("Did costs, rather than direction, decide the sign?", None if not res["gross_pnl_usd"] else bool((res["gross_pnl_usd"] > 0) != ((net or 0) > 0)), "gross vs net",
               None if res["gross_pnl_usd"] else "gross result unavailable"),
            _q("How much of the best unrealised result was kept?", capture, "capture_ratio", None if capture is not None else "no favourable excursion recorded"),
            _q("Did the realised result differ from the stored expectation?", meas["realised_minus_expected"], "expected_value_usd", None if meas["realised_minus_expected"] is not None else "no stored expectation"),
            _q("Is the evidence complete enough to learn from?", ok, "evidence_gate", None if ok else ",".join(why))]
        if ok:
            weak_dir = sv["weight_correct"] is not None and sv["weight_correct"] < RULES["specialist_majority"]
            expl = [
                _x("SIGNAL_CONSISTENT", bool(dir_ok and informative and not weak_dir) if dir_ok is not None and informative is not None else None,
                   "direction right, move large relative to cost, weighted specialists mostly right"),
                _x("DIRECTION_ERROR", bool(dir_ok is False and informative) if dir_ok is not None and informative is not None else None, "direction wrong on a move large relative to cost"),
                _x("OUTCOME_UNINFORMATIVE", noise, "the price move was within the cost band, so the sign says little about the forecast"),
                _x("LEVERAGE_DRIVEN", None if lev_effect is None else abs(lev_effect) >= RULES["leverage_dominant_share"] * abs(net or 0) and abs(net or 0) > 0, "most of the result is the difference from 1x"),
                _x("COST_DRIVEN", None if not res["gross_pnl_usd"] else bool((res["gross_pnl_usd"] > 0) != ((net or 0) > 0)), "gross and net have opposite signs"),
                _x("ENTRY_COST", None if entry_bps is None else entry_bps >= RULES["entry_cost_bps"], "entry was well away from the mark"),
                _x("EXIT_GIVEBACK", None if capture is None else capture < RULES["giveback_capture_max"], "most of the favourable excursion was returned"),
                _x("NEAR_LIQUIDATION", None if meas["mae_share_of_margin"] is None else meas["mae_share_of_margin"] >= RULES["near_liquidation_mae_share"], "drawdown approached the margin"),
                _x("FAMILIES_DISAGREED", None if f["families"] == "UNKNOWN" else f["families"] == "DISAGREE", "the model families disagreed on direction at decision time")]
        finding = _finding(kind, ok, expl)
        return _record(db, d, version, kind, ok, reasons, meas, questions, expl, finding, now, persist)
    # ---- abstentions -------------------------------------------------------------------------------------------------------------
    cf = cfs.get(("NO_TRADE_ALT", None)) or next((v for (k, _l), v in cfs.items() if k == "NO_TRADE_ALT"), None)
    if cf is None:
        return None
    alt, why = _cf_pnl(cf)
    ev = (_stage(d["stages"], "EXPECTED_VALUE").get("data") or {}).get("ev_unit")
    up, src = resolve_outcome(db, d, None, None, outcome_lookup)
    ok = alt is not None
    kind = "REJECTED_PROFITABLE" if ok and alt > 0 else "AVOIDED_LOSS" if ok and alt < 0 else "REJECTED_NEUTRAL" if ok else "INCONCLUSIVE"
    ret = None if alt is None or not base_margin_usd else round(alt / base_margin_usd, 6)
    meas = dict(features=f, no_trade_reason=d["no_trade_reason"], alternative_net_pnl_usd=alt, alternative_return_on_margin=ret, expected_value_unit=ev, outcome_up=up, outcome_source=src,
                specialists=_specialist_view(ins, up, None))
    questions = [
        _q("What would the rejected trade have earned at 1x?", alt, "NO_TRADE_ALT", None if ok else "counterfactual evidence incomplete: " + ",".join(why)),
        _q("Was the abstention correct ex ante (non-positive stored expectation)?", None if ev is None else ev <= 0, "expected_value_unit", None if ev is not None else "no stored expectation"),
        _q("Which rule rejected it?", d["no_trade_reason"], "no_trade_reason", None if d["no_trade_reason"] else "no recorded reason"),
        _q("Is the evidence complete enough to learn from?", ok, "evidence_gate", None if ok else ",".join(why))]
    if ok:
        expl = [_x("ABSTENTION_CORRECT_EX_ANTE", None if ev is None else ev <= 0, "the stored expectation was non-positive, so a profit is a favourable outcome rather than a missed edge"),
                _x("THRESHOLD_CONSTRAINED_MISS", None if ev is None else bool(ev > 0 and alt > 0), "the expectation was positive and a threshold or constraint blocked the trade"),
                _x("AVOIDED_LOSS_EVIDENCE", alt < 0, "the alternative would have lost money")]
    return _record(db, d, version, kind, ok, [] if ok else why, meas, questions, expl, _finding(kind, ok, expl), now, persist)


def _q(question, answer, source, open_reason=None):
    return dict(question=question, answer=answer, status="OPEN" if answer is None else "ANSWERED", measured_from=source, **({"open_reason": open_reason} if answer is None else {}))


def _x(name, supported, rule):
    return dict(hypothesis=name, status="UNTESTABLE" if supported is None else ("CONSISTENT" if supported else "NOT_CONSISTENT"), rule=rule)


def _finding(kind, ok, expl):
    """A short, honest label. Several consistent explanations are reported as MIXED; none as NO_DOMINANT_EXPLANATION. A lone trade never yields a stronger statement."""
    if not ok:
        return "INSUFFICIENT_EVIDENCE"
    cons = [e["hypothesis"] for e in expl if e["status"] == "CONSISTENT"]
    primary = [c for c in cons if c in ("SIGNAL_CONSISTENT", "DIRECTION_ERROR", "OUTCOME_UNINFORMATIVE", "LEVERAGE_DRIVEN", "COST_DRIVEN", "ABSTENTION_CORRECT_EX_ANTE", "THRESHOLD_CONSTRAINED_MISS", "AVOIDED_LOSS_EVIDENCE")]
    if len(primary) == 1:
        return primary[0]
    if len(primary) > 1:
        return "MIXED:" + "+".join(primary)
    return "NO_DOMINANT_EXPLANATION"


def _record(db, d, version, kind, ok, reasons, measures, questions, expl, finding, now, persist):
    rid = "RF-" + sha(f"{d['decision_id']}|{version}")[:20]
    row = dict(reflection_id=rid, decision_id=d["decision_id"], version=version, kind=kind, evidence_confirmed=bool(ok), evidence_reasons=list(reasons), measures=measures, questions=questions,
               explanations=expl, finding=finding, at_ms=int(now), rules=RULES,
               single_case_note="One outcome is weak evidence about its cause. This reflection records what was measured; it is not a rule and cannot promote anything.")
    if persist:
        db.execute("INSERT OR IGNORE INTO brain_reflections(reflection_id,decision_id,version,kind,evidence_confirmed,evidence_reasons,measures,questions,explanations,finding,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (rid, d["decision_id"], version, kind, int(bool(ok)), canonical(list(reasons)), canonical(dict(measures, rules=RULES)), canonical(questions), canonical(expl), finding, int(now)))
    return row


# ---- specialist accountability --------------------------------------------------------------------------------------------------------------------------------
def record_specialist_outcomes(db, decision_id, now, *, outcome_lookup=None, version=VERSION, loaded=None):
    """One row per specialist per decision once a realised direction exists: what it called, whether that was right, its Brier score, and whether removing it would have flipped the
    fused side. The leave-one-out check re-weights the remaining eligible members and recomputes ONLY the weighted forecast; Fusion's later stages (shrinkage, penalties, constraints)
    are not re-run, so `flips_side` describes the forecast, not a re-simulated decision. Returns the number of rows written."""
    d, ins, pos, res, att, cfs = loaded or _load(db, decision_id)
    up, src = resolve_outcome(db, d, att, res, outcome_lookup)
    if up is None:
        return 0
    el = [i for i in ins if i["eligible"] and i["weight"] > 0]
    tw = sum(i["weight"] for i in el)
    if not el or tw <= 0:
        return 0
    fused_side = _side_of(sum(i["weight"] * i["p_original"] for i in el) / tw)
    n = 0
    for i in ins:
        called = _side_of(i["p_original"])
        flips = None
        if i["eligible"] and i["weight"] > 0 and len(el) > 1:
            rest = [j for j in el if j["member"] != i["member"]]
            rw = sum(j["weight"] for j in rest)
            flips = int(_side_of(sum(j["weight"] * j["p_original"] for j in rest) / rw) != fused_side) if rw > 0 else None
        ens_ok = None if fused_side is None else int((fused_side == 1) == (up == 1))
        c = db.execute("INSERT OR IGNORE INTO brain_specialist_outcomes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (decision_id, i["member"], version, i["p_original"], i["weight"], int(i["eligible"]), d["regime"], up, src, None if called is None else int(called == 1),
                        None if called is None else int((called == 1) == (up == 1)), round((i["p_original"] - up) ** 2, 8), flips, ens_ok, int(now)))
        n += c.rowcount
    return n


def accountability(db, *, version=VERSION, min_n=20, sources=("LEDGER",)):
    """Per-specialist accounting from recorded rows only. Decisions are counted once per (asset, slot) in the PRIMARY portfolio (the frozen and ablation portfolios decide the same
    opportunities, so counting them would multiply the same outcome). A specialist with fewer than `min_n` outcomes is reported as INSUFFICIENT, never ranked.
    skill_vs_ensemble compares the specialist's Brier with the fused forecast's on the SAME opportunities; decisive_* count outcomes where removing the specialist flips the fused side."""
    q = ",".join("?" for _ in sources)
    rows = db.execute(f"""SELECT o.member,o.regime,o.p_original,o.outcome_up,o.correct,o.brier,o.flips_side,o.ensemble_correct,d.p_fused
                          FROM brain_specialist_outcomes o JOIN fusion_decisions d ON d.decision_id=o.decision_id JOIN fusion_portfolios p ON p.portfolio_id=d.portfolio_id
                          WHERE o.version=? AND p.kind='PRIMARY' AND o.eligible=1 AND o.outcome_source IN ({q})""", (version, *sources)).fetchall()
    by = {}
    for r in rows:
        a = by.setdefault(r["member"], dict(n=0, brier=0.0, ens_brier=0.0, correct=0, dec_ok=0, dec_bad=0, regimes={}))
        a["n"] += 1
        a["brier"] += r["brier"]
        if r["p_fused"] is not None:
            a["ens_brier"] += (r["p_fused"] - r["outcome_up"]) ** 2
        a["correct"] += r["correct"] or 0
        if r["flips_side"]:
            if r["correct"]:
                a["dec_ok"] += 1
            else:
                a["dec_bad"] += 1
        g = a["regimes"].setdefault(r["regime"] or "UNKNOWN", [0, 0.0])
        g[0] += 1
        g[1] += r["brier"]
    out = {}
    for m, a in sorted(by.items()):
        if a["n"] < min_n:
            out[m] = dict(status="INSUFFICIENT", n=a["n"], min_n=min_n)
            continue
        out[m] = dict(status="MEASURED", n=a["n"], brier=round(a["brier"] / a["n"], 5), baseline_brier=0.25, brier_skill_vs_coin=round(1 - (a["brier"] / a["n"]) / 0.25, 5),
                      brier_minus_ensemble=round((a["brier"] - a["ens_brier"]) / a["n"], 5), hit_rate=round(a["correct"] / a["n"], 4), decisive_correct=a["dec_ok"], decisive_wrong=a["dec_bad"],
                      by_regime={r: dict(n=g[0], brier=round(g[1] / g[0], 5)) for r, g in sorted(a["regimes"].items()) if g[0] >= max(5, min_n // 4)},
                      note="forecast-level accounting; it does not by itself show that the specialist added trading value")
    return out


# ---- bounded scheduled entry --------------------------------------------------------------------------------------------------------------------------------------------
def pending(db, portfolio_id, version=VERSION, limit=50):
    """Primary-portfolio decisions with a recorded outcome and no reflection of this version yet, oldest first. Bounded: one cheap indexed scan, `limit` rows."""
    return [r["decision_id"] for r in db.execute(
        """SELECT d.decision_id FROM fusion_decisions d
           LEFT JOIN fusion_positions p ON p.decision_id=d.decision_id LEFT JOIN fusion_position_results x ON x.position_id=p.position_id
           WHERE d.portfolio_id=? AND NOT EXISTS(SELECT 1 FROM brain_reflections r WHERE r.decision_id=d.decision_id AND r.version=?)
             AND ((d.action='TRADE' AND x.position_id IS NOT NULL)
               OR (d.action='NO_TRADE' AND EXISTS(SELECT 1 FROM fusion_counterfactuals c WHERE c.decision_id=d.decision_id AND c.kind='NO_TRADE_ALT')))
           ORDER BY d.target_ms, d.decision_id LIMIT ?""", (portfolio_id, version, int(limit)))]


def run(db, portfolio_id, now, *, limit=50, outcome_lookup=None, base_margin_usd=None, version=VERSION):
    """Reflect on up to `limit` newly resolved decisions and write their specialist outcomes. Safe to call on every tick: finished decisions are skipped by the query and the database
    refuses duplicates."""
    done, spec, kinds = 0, 0, {}
    for did in pending(db, portfolio_id, version, limit):
        loaded = _load(db, did)
        r = reflect(db, did, now, outcome_lookup=outcome_lookup, base_margin_usd=base_margin_usd, version=version, loaded=loaded)
        if r is None:
            continue
        done += 1
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        spec += record_specialist_outcomes(db, did, now, outcome_lookup=outcome_lookup, version=version, loaded=loaded)
    return dict(reflected=done, specialist_rows=spec, kinds=kinds)
