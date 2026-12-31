"""Fusion correction integration: causal decision-path analysis, universe screening, proposal consumption and versioned learning.

Nothing here changes an active policy. An accepted proposal becomes a bounded challenger in the existing candidate lifecycle; every parameter
change is first tested against Fusion's own recorded decisions to learn whether it would change any of them at all."""
import json
import math
import re
from pathlib import Path

import database as D
import economics_core as EC
from configuration import MAX_LEVERAGE, dump
from pipeline import STAGES

POLICY_PATH = Path(__file__).resolve().parent / "protocols" / "correction_policy_v1.json"
NO_EFFECT, PARTIAL, CONFIRMED = "NO_DECISION_EFFECT", "PARTIAL_DECISION_EFFECT", "DECISION_EFFECT_CONFIRMED"
UNKNOWN_DOWNSTREAM, INSUFFICIENT = "DOWNSTREAM_CONSTRAINT_UNKNOWN", "INSUFFICIENT_REPLAY_EVIDENCE"
ADDS, REMOVES = "ADDS_EXPOSURE", "REMOVES_EXPOSURE"
PROPOSAL_ID = re.compile(r"^C-[0-9a-f]{16}$")


# ---- evidence gate (audit finding, commit 7f340b7) ------------------------------------------------------------------------
# A simulated P&L may support a confirmed statement only if its evidence class is confirmable AND it carries no flag that says part of the evidence is
# missing, stale, ambiguous or approximate. The same gate applies to profits and losses, to added and to removed exposure. Anything that fails it is kept
# as DIAGNOSTIC evidence with the explicit reasons, never discarded and never counted as confirmed. Mirrors execution-lab simulation.evidence.CONFIRMABLE
# (a test asserts the two stay equal) plus the Decision Evaluation ledger label CONFIRMED_SIMULATION.
CONFIRMABLE_EVIDENCE = frozenset({"ACTUAL_CENTRAL_EXECUTION", "PROSPECTIVE_SHADOW_EXECUTION", "HISTORICAL_POSITION_REPLAY", "POSITION_SPECIFIC_SIMULATION", "CONFIRMED_SIMULATION"})
_BLOCKING_FLAG = re.compile(r"(GAP|MISSING|STALE|UNAVAILABLE|AMBIGUOUS|APPROXIMATE|BOUNDED|PENDING|UNRESOLVED|INCOMPLETE|UNKNOWN|UNVERIFIED)")


def evidence_gate(pnl, evidence_class, flags=None, approximate=False):
    """Returns (confirmed, reasons). `reasons` is empty exactly when confirmed. Pure and sign-blind: profit and loss are treated identically."""
    reasons = []
    if pnl is None or isinstance(pnl, bool) or not isinstance(pnl, (int, float)) or not math.isfinite(pnl):
        reasons.append("NO_FINITE_RESULT")
    if evidence_class not in CONFIRMABLE_EVIDENCE:
        reasons.append("EVIDENCE_CLASS_" + str(evidence_class or "MISSING"))
    for f in sorted({str(x) for x in (flags or [])}):
        if _BLOCKING_FLAG.search(f):
            reasons.append("FLAG_" + f)
    if approximate:
        reasons.append("APPROXIMATE_RESULT")
    return (not reasons), reasons


def _flags_of(raw):
    """Flags live in a JSON list (counterfactual body or position result)."""
    if isinstance(raw, (list, tuple)):
        return list(raw)
    if isinstance(raw, str) and raw:
        try:
            v = json.loads(raw)
        except ValueError:
            return ["UNPARSEABLE_FLAGS"]
        return list(v.get("flags") or []) if isinstance(v, dict) else list(v or [])
    return []


def _approx_of(raw):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return False
    return bool(isinstance(v, dict) and v.get("approximate"))


def tunable_bounds(proto):
    """Fusion's frozen learning bounds PLUS the economics@1 bounds, which live in the shared economics core and not in the frozen protocol file (editing that file would change its recorded hash)."""
    b = {k: list(v) for k, v in proto["learning"]["bounds"].items()}
    b.update({k: list(v) for k, v in EC.BOUNDS.items()})
    return b


def current_value(base, k):
    """A policy's current value of a tunable. An absent economics key means its incumbent default, never 'unknown'."""
    return base.get(k, EC.DEFAULTS.get(k))


def load_policy():
    return json.loads(POLICY_PATH.read_text(encoding="utf-8"))


# ---- causal decision-path analysis (Finding G) -------------------------------------------------------------------------------
PARAM_STAGE = {**{k: "EXPECTED_VALUE" for k in EC.DEFAULTS}, "min_edge": "NO_TRADE_ASSESSMENT", "shrink_k": "DISAGREEMENT_AND_UNCERTAINTY", "disagreement_penalty": "DISAGREEMENT_AND_UNCERTAINTY",
               "hurdle_usd": "LEVERAGE_SELECTION", "risk_aversion": "LEVERAGE_ALTERNATIVES", "liq_penalty": "LEVERAGE_ALTERNATIVES",
               "stop_sigma": "LEVERAGE_ALTERNATIVES", "risk_budget_frac": "LEVERAGE_ALTERNATIVES", "portfolio_risk_frac": "PORTFOLIO_EXPOSURE"}


def _stages(d):
    raw = d["stages"]
    return json.loads(raw) if isinstance(raw, str) else (raw or [])


def _cond(name, value, op, threshold):
    passes = None if value is None or threshold is None else (value >= threshold if op == ">=" else value > threshold)
    return dict(name=name, value=value, op=op, threshold=threshold, passes=passes)


def _classify(before, after, downstream_evaluated):
    fb = [c["name"] for c in before if c["passes"] is False]
    fa = [c["name"] for c in after if c["passes"] is False]
    if any(c["passes"] is None for c in after):
        return INSUFFICIENT
    if fa:
        return PARTIAL if [n for n in fb if n not in fa] else NO_EFFECT
    return CONFIRMED if downstream_evaluated else UNKNOWN_DOWNSTREAM


def decision_path(d, changes, proto):
    """Would `changes` ({param: [old, new]}) alter this recorded decision? Uses only stored stage data; never guesses.

    Returns dict(classification, effect, first_blocker, original, after, unreached_stages, explanation). `original`/`after` list the independent conditions
    evaluated at the stage that stopped the decision, so a change that clears one blocker while another still fails is reported as PARTIAL."""
    stages = _stages(d)
    by = {s["stage"]: s for s in stages}
    unreached = [s["stage"] for s in stages if s["status"] == "NOT_REACHED"]
    reason = d.get("no_trade_reason")
    new = {k: float(v[1]) for k, v in changes.items()}
    old = {k: float(v[0]) for k, v in changes.items()}
    out = dict(first_blocker=reason, unreached_stages=unreached, original=[], after=[], effect=None)

    def data(name):
        return (by.get(name) or {}).get("data") or {}

    def res(cls, effect, why):
        return dict(out, classification=cls, effect=effect, explanation=why)

    mps = proto["decision"]["move_per_sigma"]
    asm, ev = data("NO_TRADE_ASSESSMENT"), data("EXPECTED_VALUE")

    def edge_ev(shrink_k=None):
        """edge and expected net return per unit notional, recomputed from stored inputs when shrink_k changes."""
        if shrink_k is None:
            return asm.get("edge"), asm.get("ev_unit")
        pf, u, sig8, cost = d.get("p_fused"), d.get("uncertainty"), ev.get("sigma_8h"), ev.get("cost")
        if None in (pf, u, sig8, cost):
            return None, None
        p_adj = 0.5 + (pf - 0.5) * max(0.0, 1 - shrink_k * u)
        return abs(p_adj - 0.5), 2 * abs(p_adj - 0.5) * mps * sig8 - cost

    def stage_after(param, first):
        return STAGES.index(PARAM_STAGE.get(param, "FINAL_RECORD")) > STAGES.index(first)

    if d.get("action") == "TRADE":
        edge, evu = asm.get("edge"), asm.get("ev_unit") if "ev_unit" in asm else ev.get("ev_unit")
        if "shrink_k" in new:
            edge, evu = edge_ev(new["shrink_k"])
            if edge is None:
                return res(INSUFFICIENT, None, "the stored uncertainty or cost inputs are missing, so the changed shrinkage cannot be replayed")
            out["after"] = [_cond("EDGE_AT_LEAST_MINIMUM", edge, ">=", new.get("min_edge", old.get("min_edge", asm.get("min_edge")))), _cond("EXPECTED_VALUE_POSITIVE", evu, ">", 0.0)]
            if any(c["passes"] is False for c in out["after"]):
                return res(CONFIRMED, REMOVES, "the changed shrinkage removes the edge or the positive expectation that justified this trade")
            return res(INSUFFICIENT, None, "the trade survives, but a different shrinkage changes the expected value and therefore the leverage that would have been chosen; that needs a full replay")
        if "min_edge" in new and edge is not None:
            out["after"] = [_cond("EDGE_AT_LEAST_MINIMUM", edge, ">=", new["min_edge"])]
            return res(CONFIRMED, REMOVES, "the executed trade's edge is below the new minimum") if edge < new["min_edge"] else res(NO_EFFECT, None, "the executed trade already satisfied the new minimum edge")
        if "hurdle_usd" in new and d.get("score_usd") is not None:
            mult = (data("RISK_ENGINE_CONTEXT").get("hurdle") / old["hurdle_usd"]) if old.get("hurdle_usd") else 1.0
            out["after"] = [_cond("SCORE_AT_LEAST_HURDLE", d["score_usd"], ">=", new["hurdle_usd"] * mult)]
            return res(CONFIRMED, REMOVES, "the executed trade's score is below the new hurdle") if d["score_usd"] < new["hurdle_usd"] * mult else res(NO_EFFECT, None, "the executed trade already cleared the new hurdle")
        return res(INSUFFICIENT, None, "a trade's response to this parameter needs a full replay of the leverage selection")

    econ_keys = [k for k in new if k in EC.DEFAULTS]
    if econ_keys:
        # an economics change acts at EXPECTED_VALUE: recompute that one stage from the stored inputs; nothing is guessed
        p_adj, sig8, cost = ev.get("p_adjusted"), ev.get("sigma_8h"), ev.get("cost")
        if None in (p_adj, sig8, cost):
            return res(INSUFFICIENT, None, "the stored expected-value inputs are missing, so the economics change cannot be replayed")
        side = d.get("side") or (1 if p_adj > 0.5 else -1)
        cur = {k: float(v[0]) for k, v in changes.items()}
        before = EC.economics_ev_unit(p_adj, side, sig8, cost, mps, cur)        # economics keys this change does not name stay at their defaults on both sides
        after = EC.economics_ev_unit(p_adj, side, sig8, cost, mps, new)
        out["original"] = [_cond("EXPECTED_VALUE_POSITIVE", before["ev_unit"], ">", 0.0)]
        out["after"] = [_cond("EXPECTED_VALUE_POSITIVE", after["ev_unit"], ">", 0.0)]
        if d.get("action") == "TRADE":
            return res(CONFIRMED, REMOVES, "the changed economics remove the positive expectation that justified this trade") if after["ev_unit"] <= 0 else res(INSUFFICIENT, None, "the trade survives, but changed economics alter its expected value and therefore the leverage it would have been given; that needs a full replay")
        if reason not in ("EDGE_BELOW_MINIMUM", "EDGE_DOES_NOT_COVER_COSTS"):
            return res(NO_EFFECT, None, f"the decision stopped at {reason or 'an earlier stage'}, before the expected-value stage these parameters act on")
        edge0, min_edge = asm.get("edge"), asm.get("min_edge")
        out["after"].append(_cond("EDGE_AT_LEAST_MINIMUM", edge0, ">=", min_edge))
        cls = _classify(out["original"] + [_cond("EDGE_AT_LEAST_MINIMUM", edge0, ">=", min_edge)], out["after"], downstream_evaluated=False)
        if cls in (NO_EFFECT, PARTIAL):
            return res(cls, None, "the changed economics leave the expected net return per unit notional at %+.6f, which stays non-positive" % after["ev_unit"] if after["ev_unit"] <= 0 else "the expected value becomes positive, but the minimum-edge condition still fails")
        if cls == INSUFFICIENT:
            return res(INSUFFICIENT, None, "the stored inputs needed to replay this change are missing")
        return res(UNKNOWN_DOWNSTREAM, ADDS, "every condition at the stopping stage would pass, but risk, capital, exposure and leverage selection were never evaluated for this decision")
    # ---- a NO_TRADE record ----
    if reason in ("EDGE_BELOW_MINIMUM", "EDGE_DOES_NOT_COVER_COSTS"):
        shrink = new.get("shrink_k")
        edge0, ev0 = asm.get("edge"), asm.get("ev_unit")
        edge1, ev1 = edge_ev(shrink) if shrink is not None else (edge0, ev0)
        min0, min1 = asm.get("min_edge"), new.get("min_edge", asm.get("min_edge"))
        out["original"] = [_cond("EDGE_AT_LEAST_MINIMUM", edge0, ">=", min0), _cond("EXPECTED_VALUE_POSITIVE", ev0, ">", 0.0)]
        out["after"] = [_cond("EDGE_AT_LEAST_MINIMUM", edge1, ">=", min1), _cond("EXPECTED_VALUE_POSITIVE", ev1, ">", 0.0)]
        irrelevant = [k for k in new if k not in ("min_edge", "shrink_k") and PARAM_STAGE.get(k) and stage_after(k, "NO_TRADE_ASSESSMENT")]
        cls = _classify(out["original"], out["after"], downstream_evaluated=False)
        failing = [c["name"] for c in out["after"] if c["passes"] is False]
        if cls == NO_EFFECT or cls == PARTIAL:
            why = ("the change leaves the expected net return per unit notional at %+.6f, which stays non-positive; the stored costs are not altered by this parameter" % ev1
                   if "EXPECTED_VALUE_POSITIVE" in failing else "the edge still does not reach the minimum")
            if cls == PARTIAL:
                why = "the change clears the minimum-edge condition, but " + why
            if irrelevant:
                why += "; " + ", ".join(irrelevant) + " act on stages this decision never reached"
            return res(cls, None, why)
        if cls == INSUFFICIENT:
            return res(INSUFFICIENT, None, "the stored inputs needed to replay this change are missing")
        return res(UNKNOWN_DOWNSTREAM, ADDS, "every condition at the stopping stage would pass, but risk, capital, exposure and leverage selection were never evaluated for this decision")
    if reason == "SCORE_BELOW_HURDLE":
        ls = data("LEVERAGE_SELECTION")
        best, hurdle0 = ls.get("best"), ls.get("hurdle")
        out["original"] = [_cond("SCORE_AT_LEAST_HURDLE", (best or {}).get("score_usd"), ">=", hurdle0)]
        if "hurdle_usd" not in new:
            out["after"] = out["original"]
            return res(NO_EFFECT, None, "the recorded stopping condition is the score hurdle, which this change does not touch")
        mult = (hurdle0 / old["hurdle_usd"]) if old.get("hurdle_usd") else 1.0
        out["after"] = [_cond("SCORE_AT_LEAST_HURDLE", (best or {}).get("score_usd"), ">=", new["hurdle_usd"] * mult)]
        cls = _classify(out["original"], out["after"], downstream_evaluated=True)
        return res(cls, ADDS if cls == CONFIRMED else None, f"best feasible alternative scored {(best or {}).get('score_usd')} against the changed hurdle")
    if reason == "NO_FEASIBLE_POSITIVE_SCORE":
        if any(k in new for k in ("risk_aversion", "liq_penalty", "stop_sigma", "risk_budget_frac", "portfolio_risk_frac")):
            return res(INSUFFICIENT, None, "re-pricing the leverage alternatives needs the recorded alternatives replayed with the changed penalty")
        return res(NO_EFFECT, None, "the decision stopped because no alternative was feasible, which this change does not touch")
    # every other stop is decided before any tunable threshold is read
    pstage = [k for k in new if PARAM_STAGE.get(k)]
    earlier = [k for k in pstage if stage_after(k, _stop_stage(by))]
    if earlier or not pstage:
        return res(NO_EFFECT, None, f"the decision stopped at {reason or 'an earlier stage'}; the changed parameter acts on a stage that was never reached")
    return res(INSUFFICIENT, None, "the changed parameter acts on a stage before the recorded stop, which would need a full replay of that stage")


def _stop_stage(by):
    for name in STAGES:
        s = by.get(name)
        if s and s["status"] in ("NO_TRADE", "VETO", "UNRESOLVED", "UNAVAILABLE"):
            return name
    last = None
    for name in STAGES:
        s = by.get(name)
        if s and s["status"] != "NOT_REACHED":
            last = name
    return last or STAGES[0]


# ---- universe screening (Finding H) ------------------------------------------------------------------------------------------
def change_digest(changes):
    return hashlib_digest(sorted((k, float(v[0]), float(v[1])) for k, v in changes.items()))


def hashlib_digest(x):
    import hashlib
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]


def universe(eng, changes, now, record=True):
    """Replay `changes` over the complete eligible universe of the primary portfolio: accepted winners and losers, rejected winners and losers, correct abstentions
    and unresolved opportunities. Exposure added by the change is valued with the settled shared-simulator counterfactual (NO_TRADE_ALT); exposure removed is valued as
    the executed result no longer earned. Nothing is scaled. Anything not settled is counted and disclosed, never assumed."""
    pol = load_policy()["universe"]
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    cd = change_digest(changes)
    has_flags = any(c[1] == "flags" for c in eng.db.execute("PRAGMA table_info(fusion_position_results)"))     # older or synthetic schemas may lack it
    rows = eng.db.execute("""SELECT d.*, x.net_pnl_usd AS exec_pnl, x.status AS exec_status, x.evidence AS exec_evidence, %s AS exec_flags FROM fusion_decisions d LEFT JOIN fusion_positions p ON p.decision_id=d.decision_id
                             LEFT JOIN fusion_position_results x ON x.position_id=p.position_id WHERE d.portfolio_id=? ORDER BY d.target_ms LIMIT ?""" % ("x.flags" if has_flags else "NULL"), (primary, pol["max_decisions"])).fetchall()
    cf = {}
    for c in eng.db.execute("SELECT decision_id,kind,net_pnl_usd,evidence,body FROM fusion_counterfactuals WHERE kind IN ('NO_TRADE_ALT','NO_TRADE_ALT_UNRESOLVED')"):
        cf.setdefault(c["decision_id"], {})[c["kind"]] = c
    summary = dict(decisions=len(rows), by_classification={}, no_effect=0, partial=0, adds_confirmed_settled=0, adds_pending_replay=0, adds_unfilled_or_unresolved=0, removes=0,
                   removes_confirmed=0, downstream_unknown=0, insufficient_replay=0, gain_usd_from_settled_evidence=0.0, confirmed_effective_decisions=0,
                   diagnostic_only=dict(adds_downstream_unknown=0, adds_incomplete_evidence=0, removes_incomplete_evidence=0, gain_usd_not_confirmed=0.0, reasons={}),
                   change=changes, change_digest=cd)
    diag = summary["diagnostic_only"]

    def diagnose(kind, pnl, reasons):
        diag[kind] += 1
        if isinstance(pnl, (int, float)) and not isinstance(pnl, bool) and math.isfinite(pnl):
            diag["gain_usd_not_confirmed"] += pnl if kind.startswith("adds") else -pnl
        for why in reasons:
            diag["reasons"][why] = diag["reasons"].get(why, 0) + 1
    examples = []
    for r in rows:
        d = dict(r)
        e = decision_path(d, changes, eng.proto)
        c = e["classification"]
        summary["by_classification"][c] = summary["by_classification"].get(c, 0) + 1
        if e["effect"] == REMOVES:
            summary["removes"] += 1
            if d["exec_status"] in ("SETTLED", "LIQUIDATED") and d["exec_pnl"] is not None:
                ok, why = evidence_gate(d["exec_pnl"], d["exec_evidence"], _flags_of(d["exec_flags"]), _approx_of(d["exec_flags"]))
                if ok and c == CONFIRMED:
                    summary["removes_confirmed"] += 1
                    summary["gain_usd_from_settled_evidence"] -= d["exec_pnl"]
                else:
                    diagnose("removes_incomplete_evidence", d["exec_pnl"], why or ["DOWNSTREAM_NOT_EVALUATED"])
        elif e["effect"] == ADDS:
            alt = cf.get(d["decision_id"], {})
            if "NO_TRADE_ALT" in alt and alt["NO_TRADE_ALT"]["net_pnl_usd"] is not None:
                a = alt["NO_TRADE_ALT"]
                ok, why = evidence_gate(a["net_pnl_usd"], a["evidence"], _flags_of(a["body"]), _approx_of(a["body"]))
                if c != CONFIRMED:
                    # downstream risk, margin, exposure and execution feasibility were never evaluated: the settled P&L is real but the trade is not known to be takeable
                    diagnose("adds_downstream_unknown", a["net_pnl_usd"], ["DOWNSTREAM_CONSTRAINT_UNKNOWN"] + why)
                elif not ok:
                    diagnose("adds_incomplete_evidence", a["net_pnl_usd"], why)
                else:
                    summary["adds_confirmed_settled"] += 1
                    summary["gain_usd_from_settled_evidence"] += a["net_pnl_usd"]
            elif "NO_TRADE_ALT_UNRESOLVED" in alt:
                summary["adds_unfilled_or_unresolved"] += 1
            else:
                summary["adds_pending_replay"] += 1
        if (c != NO_EFFECT and len(examples) < 12) or (c == NO_EFFECT and sum(x["classification"] == NO_EFFECT for x in examples) < 4):
            examples.append(dict(decision_id=d["decision_id"], asset=d["asset"], reason=d["no_trade_reason"], classification=c, explanation=e["explanation"]))
        if record:
            eng.db.execute("INSERT OR IGNORE INTO fusion_decision_effects VALUES(?,?,?,?,?,?,?,?)", ("E-" + hashlib_digest([d["decision_id"], cd]), d["decision_id"], cd, c, e["effect"],
                           e["first_blocker"], dump(dict(original=e["original"], after=e["after"], unreached=e["unreached_stages"], explanation=e["explanation"])), now))
    bc = summary["by_classification"]
    summary.update(no_effect=bc.get(NO_EFFECT, 0), partial=bc.get(PARTIAL, 0), downstream_unknown=bc.get(UNKNOWN_DOWNSTREAM, 0), insufficient_replay=bc.get(INSUFFICIENT, 0),
                   confirmed_effective_decisions=bc.get(CONFIRMED, 0))
    eligible_for_effect = sum(v for k, v in bc.items() if k in (CONFIRMED, UNKNOWN_DOWNSTREAM))
    summary["alters_any_decision"] = eligible_for_effect > 0
    summary["verdict"] = ("INEFFECTIVE" if rows and not eligible_for_effect and not summary["insufficient_replay"] else
                          "UNTESTABLE" if rows and not eligible_for_effect else "EFFECTIVE_OR_UNRESOLVED")
    summary["examples"] = examples
    summary["evidence_rule"] = ("a P&L counts as confirmed only with a confirmable evidence class, no missing/stale/ambiguous/approximate flag and a fully evaluated downstream "
                                "(risk, margin, exposure, execution) path; everything else is listed under diagnostic_only with its reasons")
    summary["portfolio_realism"] = ("not applied by this screen: added exposures are valued independently. The prospective shadow portfolio is what decides with real margin, "
                                    "concurrent positions and BTC/ETH correlation, and it is the only evidence that can confirm the change")
    return summary


# ---- proposal contract, transferability and consumption (Finding F) --------------------------------------------------------
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def normalise(doc, proto, now, policy=None):
    """Validate one inbox document against the contract. Returns (canonical dict or None, errors list). Never executes or interprets any field."""
    pol = (policy or load_policy())["proposal"]
    errs = []
    if not isinstance(doc, dict):
        return None, ["the document is not an object"]
    if doc.get("inbox_version") not in pol["accepted_inbox_versions"]:
        return None, [f"unsupported inbox_version {doc.get('inbox_version')!r}"]
    pid = doc.get("proposal_id")
    if not isinstance(pid, str) or not PROPOSAL_ID.match(pid):
        return None, ["proposal_id is missing or malformed"]
    if str(doc.get("target_engine", "")).lower() != "fusion":
        errs.append("the proposal does not target fusion")
    if doc.get("max_leverage", MAX_LEVERAGE) != MAX_LEVERAGE:
        errs.append("a proposal may never carry a leverage ceiling other than 20")
    bounds, step = tunable_bounds(proto), proto["learning"]["max_step_fraction"]
    changes = {}
    raw = doc.get("changes")
    if not isinstance(raw, dict) or not raw or len(raw) > pol["max_changes"]:
        errs.append(f"changes must name between 1 and {pol['max_changes']} parameters")
        raw = {}
    for k, v in raw.items():
        if k not in bounds:
            errs.append(f"{k!r} is not an approved tunable parameter")
        elif not (isinstance(v, list) and len(v) == 2 and _num(v[0]) and _num(v[1])):
            errs.append(f"{k}: a change must be [current, proposed] numbers")
        else:
            lo, hi = bounds[k]
            if not (lo <= v[1] <= hi):
                errs.append(f"{k}: {v[1]} is outside the protocol bound [{lo}, {hi}]")
            elif v[0] and abs(v[1] / v[0] - 1) > step + 1e-9:
                errs.append(f"{k}: the step exceeds {step:.0%} of the current value")
            else:
                changes[k] = [float(v[0]), float(v[1])]
    q = doc.get("question") if isinstance(doc.get("question"), dict) else {}
    key = str((q.get("recurring_pattern") or {}).get("key") or "")
    src = str(doc.get("source_engine") or (key.split("|")[-1] if "|" in key else "UNKNOWN")).upper()
    created = doc.get("created_ms") if _num(doc.get("created_ms")) else None
    expires = doc.get("expires_ms") if _num(doc.get("expires_ms")) else (created + pol["default_ttl_days"] * 86_400_000 if created else None)
    canon = dict(proposal_id=pid, version=doc["inbox_version"], source_engine=src, target_engine="FUSION", changes=changes, created_ms=created, expires_ms=expires,
                 diagnosis=str(doc.get("diagnosis") or q.get("kind") or "")[:200], question_id=str(doc.get("question_id") or q.get("question_id") or "")[:64],
                 independent_opportunities=(doc.get("independent_opportunities") if _num(doc.get("independent_opportunities")) else (q.get("recurring_pattern") or {}).get("independent")),
                 expected_mechanism=str(doc.get("expected_mechanism") or q.get("proposed_explanation") or "")[:pol["max_string_chars"]],
                 status_at_source=str(doc.get("status") or "")[:64])
    return (canon if not errs else None), errs


def current_params(eng):
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    pid = eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0]
    return pid, eng.params(pid)


def proposal_state(db, proposal_id):
    r = db.execute("SELECT state FROM fusion_proposal_events WHERE proposal_id=? ORDER BY event_id DESC LIMIT 1", (proposal_id,)).fetchone()
    return r[0] if r else None


def event(db, now, proposal_id, state, reason=None, body=None, ref=None):
    db.execute("INSERT OR IGNORE INTO fusion_proposal_events(proposal_id,state,at_ms,reason,body,source_ref) VALUES(?,?,?,?,?,?)", (proposal_id, state, now, reason, dump(body) if body is not None else None, ref))


def review(eng, canon, now):
    """Decide a validated proposal. Returns (state, reason, evidence). Pure with respect to the active policy."""
    pol = load_policy()
    if canon["expires_ms"] is not None and now > canon["expires_ms"]:
        return "EXPIRED", "the proposal's validity window ended before it was reviewed", {}
    pid, base = current_params(eng)
    stale = {k: (v[0], current_value(base, k)) for k, v in canon["changes"].items() if current_value(base, k) is None or abs(current_value(base, k) - v[0]) > 1e-9}
    if stale:
        return "INCOMPATIBLE", "the proposal was made against a different parent policy: " + "; ".join(f"{k} is {b!r} now, not {a!r}" for k, (a, b) in stale.items()), dict(stale=stale)
    fp = dump(canon["changes"])
    dup = eng.db.execute("SELECT c.candidate_id FROM fusion_candidates c WHERE c.mutation=?", (dump({k: v for k, v in canon["changes"].items()}),)).fetchone()
    if dup:
        return "DUPLICATE", f"an identical challenger ({dup[0]}) already exists", dict(candidate_id=dup[0])
    eff = universe(eng, canon["changes"], now, record=True)
    evidence = dict(effect=eff)
    if eff["verdict"] == "INEFFECTIVE":
        return "REJECTED_WITH_REASON", ("the change would not alter any of Fusion's %d recorded decisions: %s" % (eff["decisions"], "; ".join(
            f"{x['classification']} ({x['explanation']})" for x in eff["examples"][:2]))), evidence
    effective = eff["by_classification"].get(CONFIRMED, 0)          # unknown-downstream decisions are reported, never counted as effective sample
    unverified = eff["by_classification"].get(UNKNOWN_DOWNSTREAM, 0)
    if canon["source_engine"] not in ("FUSION",) and effective < pol["transfer"]["min_effective_decisions"]:
        return "INCOMPATIBLE", (f"the diagnosis was observed on {canon['source_engine']}. On Fusion's own record only {effective} decision(s) would change "
                                f"(needs {pol['transfer']['min_effective_decisions']}; {unverified} more would change only if downstream risk, margin and execution checks, which were never evaluated, also pass); partial effects: {eff['by_classification'].get(PARTIAL, 0)}, no effect: {eff['by_classification'].get(NO_EFFECT, 0)}"), evidence
    return "ACCEPTED_FOR_EXPERIMENT", f"{effective} of Fusion's own decisions would change; the experiment starts as a bounded challenger", evidence


def ingest(eng, doc, now, ref):
    """One inbox document through the whole receiving path: validate, record DISCOVERED, review, record the decision. The single implementation behind both the inbox directories and any in-process
    producer, so a proposal can never reach the challenger lifecycle by a path with weaker checks. Idempotent: a proposal already seen is left alone. Returns (outcome, proposal_id, state)."""
    pid = doc.get("proposal_id") if isinstance(doc, dict) else None
    canon, errs = normalise(doc, eng.proto, now)
    if canon is None:
        if isinstance(pid, str) and PROPOSAL_ID.match(pid) and proposal_state(eng.db, pid) is None:
            event(eng.db, now, pid, "DISCOVERED", None, None, ref)
            event(eng.db, now, pid, "REJECTED_WITH_REASON", "; ".join(errs)[:500], dict(errors=errs), ref)
            return "rejected_invalid", pid, "REJECTED_WITH_REASON"
        return "invalid", pid, None
    if proposal_state(eng.db, pid) is not None:
        return "seen", pid, proposal_state(eng.db, pid)
    event(eng.db, now, pid, "DISCOVERED", None, dict(canonical=canon), ref)
    event(eng.db, now, pid, "UNDER_REVIEW", None, None, ref)
    state, why, evidence = review(eng, canon, now)
    event(eng.db, now, pid, state, why, dict(canonical=canon, evidence=evidence), ref)
    return ("accepted" if state == "ACCEPTED_FOR_EXPERIMENT" else "rejected" if state != "UNDER_REVIEW" else "pending"), pid, state


def consume(eng, now):
    """Discover inbox proposals, validate, review and (when accepted) hand the change to the existing challenger lifecycle. Idempotent and crash-safe:
    every transition is an append-only event keyed by (proposal, state), so a repeated run records nothing twice."""
    dirs = [Path(d) for d in (getattr(eng.paths, "inbox_dir", None), getattr(eng.paths, "economics_inbox_dir", None), getattr(eng.paths, "evolution_inbox_dir", None))
            if d is not None and Path(d).is_dir()]
    out = dict(seen=0, new=0, accepted=0, rejected=0, invalid=0)
    if not dirs:
        return dict(out, inbox="absent")
    files = sorted((f for d in dirs for f in d.glob("C-*.json")), key=lambda f: f.name)[:200]
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out["invalid"] += 1
            continue
        out["seen"] += 1
        outcome, _, _ = ingest(eng, doc, now, f.name)
        if outcome == "invalid":
            out["invalid"] += 1
        elif outcome == "rejected_invalid":
            out["rejected"] += 1
        elif outcome != "seen":
            out["new"] += 1
            out["accepted"] += outcome == "accepted"
            out["rejected"] += outcome == "rejected"
    return out


def accepted_unstarted(eng):
    rows = eng.db.execute("""SELECT e.proposal_id,e.body FROM fusion_proposal_events e WHERE e.state='ACCEPTED_FOR_EXPERIMENT'
                             AND NOT EXISTS(SELECT 1 FROM fusion_proposal_events x WHERE x.proposal_id=e.proposal_id AND x.state IN ('BACKTESTING','REJECTED','SHADOW_TESTING'))
                             AND NOT EXISTS(SELECT 1 FROM fusion_candidate_origin o WHERE o.proposal_id=e.proposal_id) ORDER BY e.event_id""").fetchall()
    return [(r["proposal_id"], json.loads(r["body"])["canonical"]) for r in rows]


def sync_proposals(eng, now, reports):
    """Mirror each proposal-derived candidate's lifecycle into the proposal's own append-only event log, so the lineage is explicit and never inferred."""
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    for r in eng.db.execute("""SELECT o.proposal_id,c.candidate_id,c.status FROM fusion_candidate_origin o JOIN fusion_candidates c ON c.candidate_id=o.candidate_id
                               WHERE o.origin='PROPOSAL'""").fetchall():
        pid, st = r["proposal_id"], r["status"]
        pf = "fusion-challenger-" + r["candidate_id"].split("-")[1]
        if st == "ACTIVE":
            if eng.db.execute("SELECT 1 FROM fusion_portfolios WHERE portfolio_id=?", (pf,)).fetchone():
                event(eng.db, now, pid, "SHADOW_TESTING", None, dict(candidate_id=r["candidate_id"], portfolio=pf))
                if reports.get(("MATCHED_SINCE_START", pf, primary)):
                    event(eng.db, now, pid, "INDEPENDENT_REVIEW", None, dict(candidate_id=r["candidate_id"]))
        elif st in ("REJECTED", "PROMOTION_ELIGIBLE", "PROMOTED", "ROLLED_BACK"):
            if st in ("PROMOTION_ELIGIBLE", "PROMOTED", "ROLLED_BACK"):
                event(eng.db, now, pid, "INDEPENDENT_REVIEW", None, dict(candidate_id=r["candidate_id"]))
            if st == "ROLLED_BACK":                       # a rollback only ever follows a promotion, even when both happened between two synchronisations
                event(eng.db, now, pid, "PROMOTED", None, dict(candidate_id=r["candidate_id"], note="recorded retroactively: promotion and rollback occurred within one synchronisation interval"))
            event(eng.db, now, pid, st, None, dict(candidate_id=r["candidate_id"]))


# ---- versioned learning (Component D) ---------------------------------------------------------------------------------------
def mistakes_v2(eng, now):
    """Version-2 review of the recorded decisions. Judges by return on committed margin, separates ex-ante negative expected value from threshold-constrained
    rejections and reviews profitable trades. Version 1 keeps running unchanged."""
    lv = load_policy()["learning_v2"]
    ver = lv["version"]
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    n = 0

    def add(did, cat, pattern, measure, detail):
        nonlocal n
        c = eng.db.execute("INSERT OR IGNORE INTO fusion_mistakes_v2 VALUES(?,?,?,?,?,?,?)", (did, cat, ver, pattern, measure, dump(detail), now))
        n += c.rowcount
    for r in eng.db.execute("""SELECT d.decision_id,d.asset,d.no_trade_reason,d.margin_usd,d.stages,c.net_pnl_usd,c.evidence,c.body FROM fusion_decisions d
                               JOIN fusion_counterfactuals c ON c.decision_id=d.decision_id AND c.kind='NO_TRADE_ALT' WHERE d.portfolio_id=?""", (primary,)):
        margin = eng.proto["account"]["base_margin_usd"]
        ret = (r["net_pnl_usd"] or 0.0) / margin
        if ret < lv["opportunity_min_return_on_margin"]:
            continue
        ok, why = evidence_gate(r["net_pnl_usd"], r["evidence"], _flags_of(r["body"]), _approx_of(r["body"]))
        if not ok:      # same rule for every sign of P&L: an incomplete replay is a diagnostic observation, not a confirmed missed opportunity
            add(r["decision_id"], "UNCONFIRMED_OPPORTUNITY", f"asset={r['asset']}|reason={r['no_trade_reason']}", ret, dict(return_on_margin=ret, reasons=why,
                note="the counterfactual lacks complete evidence; kept as a diagnostic and excluded from missed-opportunity patterns"))
            continue
        ev = ((_stage(r["stages"], "EXPECTED_VALUE").get("data") or {}).get("ev_unit"))
        negative_ev = ev is not None and ev <= 0
        add(r["decision_id"], "MISSED_NEGATIVE_EV" if negative_ev else "MISSED_THRESHOLD_CONSTRAINED", f"asset={r['asset']}|reason={r['no_trade_reason']}", ret,
            dict(return_on_margin=ret, ev_unit=ev, note=("the abstention was correct ex ante: the stored expectation was non-positive, so the profit is a favourable outcome unless forecasts are shown to be biased"
                                                           if negative_ev else "the rejection was driven by a threshold, not by a negative expectation")))
    for r in eng.db.execute("""SELECT d.decision_id,d.asset,d.margin_usd,x.net_pnl_usd,x.mfe_usd,x.mae_usd,x.liquidated FROM fusion_decisions d JOIN fusion_positions p ON p.decision_id=d.decision_id
                               JOIN fusion_position_results x ON x.position_id=p.position_id WHERE d.portfolio_id=? AND x.status IN ('SETTLED','LIQUIDATED') AND x.net_pnl_usd>0""", (primary,)):
        m = r["margin_usd"] or 1.0
        if r["mae_usd"] is not None and abs(r["mae_usd"]) >= lv["near_liquidation_mae_fraction_of_margin"] * m:
            add(r["decision_id"], "PROFITABLE_NEAR_LIQUIDATION", f"asset={r['asset']}", abs(r["mae_usd"]) / m, dict(mae_fraction_of_margin=abs(r["mae_usd"]) / m, net=r["net_pnl_usd"],
                                                                                                                  note="profit came after a drawdown close to the margin; the same return may have been available with less risk"))
        if r["mfe_usd"] and r["mfe_usd"] > 0 and (r["mfe_usd"] - r["net_pnl_usd"]) / r["mfe_usd"] >= lv["giveback_fraction"]:
            add(r["decision_id"], "PROFITABLE_GIVEBACK", f"asset={r['asset']}", (r["mfe_usd"] - r["net_pnl_usd"]) / r["mfe_usd"],
                dict(mfe=r["mfe_usd"], net=r["net_pnl_usd"], note="most of the favourable excursion was returned before exit"))
    return n


def _stage(stages, name):
    for s in (json.loads(stages) if isinstance(stages, str) else stages or []):
        if s["stage"] == name:
            return s
    return {}


def patterns_v2(eng):
    lv = load_policy()["learning_v2"]
    rows = eng.db.execute("""SELECT category,pattern,count(*) n,avg(measure) mean_measure FROM fusion_mistakes_v2 WHERE learning_version=? GROUP BY category,pattern
                             HAVING count(*)>=? ORDER BY count(*) DESC""", (lv["version"], lv["min_pattern_observations"])).fetchall()
    return [dict(r) for r in rows]


ROUTES = {"UNCONFIRMED_OPPORTUNITY": ("COMPLETE_EVIDENCE", "recover or re-simulate the missing market evidence before drawing any conclusion; excluded from threshold experiments"),
          "MISSED_THRESHOLD_CONSTRAINED": ("FUSION_PARAMETER", "a bounded threshold change, accepted only if the decision-path analysis shows it alters recorded decisions"),
          "MISSED_NEGATIVE_EV": ("PRESERVE_ABSTENTION", "keep the positive expected-value requirement; investigate forecast calibration or the movement estimate only if a systematic bias is shown"),
          "PROFITABLE_NEAR_LIQUIDATION": ("RISK_REVIEW", "compare the realised return with a lower-leverage alternative from the leverage engine"),
          "PROFITABLE_GIVEBACK": ("EXIT_REVIEW", "compare against alternative exits from the execution engine")}


def route(pattern):
    r = ROUTES.get(pattern["category"], ("INVESTIGATE", "no routing rule"))
    return dict(pattern, route=r[0], rationale=r[1])
