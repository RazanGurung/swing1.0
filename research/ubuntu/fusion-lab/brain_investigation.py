"""Read-only investigation of Fusion's own behaviour, for decisions it took AND decisions it declined. It adds no engine, no table and no decision input: every function reads recorded rows
(decisions, alternatives, counterfactuals, reflections, specialist outcomes, candidate and proposal events) and returns a structured finding with its evidence and what would disprove it.

Two ideas run through all of it.
  1. Outcome and decision quality are different questions. A decision is judged against its OWN recorded expectation at the time it was made (was its action consistent with what it believed?);
     the outcome then says whether the world agreed. Four cells result (good/poor decision x favourable/unfavourable outcome) and only the first row is ever a candidate for reinforcement;
     one observation never settles a decision rule, which is why skills are validated statistically on later data and never learned from a single case.
  2. Hindsight is not evidence. Counterfactuals are compared against the one predeclared comparator the evaluation already uses (the rejected trade at 1x, net of costs). The best retrospective
     leverage, direction, entry or exit is never computed here as achievable performance, opportunities are counted once, overlap shrinks the effective sample, and the evidence that happens to be
     available is checked for being a biased subset of the rejections."""
import json
import math

import brain_reflection as BR

VERSION = "brain-investigation-v1"

FINANCIAL = dict(PROFITABLE_TRADE="EXECUTED_PROFITABLE", LOSING_TRADE="EXECUTED_UNPROFITABLE", BREAKEVEN_TRADE="EXECUTED_BREAKEVEN", REJECTED_PROFITABLE="REJECTED_SUBSEQUENTLY_PROFITABLE",
                 AVOIDED_LOSS="REJECTED_SUBSEQUENTLY_UNPROFITABLE", REJECTED_NEUTRAL="REJECTED_INCONCLUSIVE", INCONCLUSIVE="INCONCLUSIVE", NOT_FILLED="EXECUTION_FAILURE")
LEARNING_CATEGORY = dict(EXECUTED_PROFITABLE="executed and profitable: repeatable strength, or luck?", EXECUTED_UNPROFITABLE="executed and unprofitable: avoidable error, or a justified loss?",
                         REJECTED_SUBSEQUENTLY_PROFITABLE="rejected and subsequently profitable: unnecessary restriction, or a favourable outcome of a correct abstention?",
                         REJECTED_SUBSEQUENTLY_UNPROFITABLE="rejected and subsequently unprofitable: effective safeguard, or luck?")
FAVOURABLE = {"EXECUTED_PROFITABLE": True, "EXECUTED_UNPROFITABLE": False, "REJECTED_SUBSEQUENTLY_UNPROFITABLE": True, "REJECTED_SUBSEQUENTLY_PROFITABLE": False}


def _j(x):
    return json.loads(x) if isinstance(x, str) else x


def _norm_p(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


# ---- decision quality versus outcome -------------------------------------------------------------------------------------------------------------------------------------
def classify(refl, d):
    """One reflection against its decision. Returns dict(financial, support, judgement, reinforce, penalise, note)."""
    fin = FINANCIAL.get(refl["kind"], "UNRESOLVED")
    m = _j(refl["measures"])
    if fin == "EXECUTION_FAILURE":
        return dict(financial=fin, support="EXECUTION_FAILURE", judgement="EXECUTION_FAILURE", reinforce=False, penalise=False, note="the order was never filled; the decision itself is not judged")
    if not refl["evidence_confirmed"] or fin in ("INCONCLUSIVE", "UNRESOLVED", "REJECTED_INCONCLUSIVE", "EXECUTED_BREAKEVEN"):
        return dict(financial=fin, support="DATA_QUALITY_FAILURE" if not refl["evidence_confirmed"] else "INSUFFICIENT_EVIDENCE_TO_JUDGE", judgement="UNJUDGED", reinforce=False, penalise=False,
                    note="the evidence is incomplete or the outcome is neutral; this is a recovery case, not a verdict")
    ev = m.get("expected_value_usd") if d["action"] == "TRADE" else m.get("expected_value_unit")
    if ev is None:
        return dict(financial=fin, support="INSUFFICIENT_EVIDENCE_TO_JUDGE", judgement="UNJUDGED", reinforce=False, penalise=False, note="no stored expectation, so consistency with it cannot be assessed")
    supported = (ev > 0) if d["action"] == "TRADE" else (ev <= 0)
    support = "SUPPORTED_BY_ITS_OWN_EXPECTATION" if supported else "UNSUPPORTED_BY_ITS_OWN_EXPECTATION"
    fav = FAVOURABLE[fin]
    cell = ("GOOD_DECISION" if supported else "POOR_DECISION") + ("_FAVOURABLE_OUTCOME" if fav else "_UNFAVOURABLE_OUTCOME")
    return dict(financial=fin, support=support, judgement=cell, reinforce=bool(supported and fav), penalise=bool((not supported) and not fav),
                note={"GOOD_DECISION_UNFAVOURABLE_OUTCOME": "consistent with what it believed and the outcome went the other way: no punishment from this case",
                      "POOR_DECISION_FAVOURABLE_OUTCOME": "the outcome was favourable although the action contradicted its own expectation: luck, not reinforced"}.get(cell, "one case; a rule is judged on many (see skills)"))


def quality_matrix(db, portfolio_id, version=BR.VERSION):
    """Counts of every financial outcome by judgement, for the primary portfolio, plus the four learning categories and the recovery cases. Counts only; nothing is inferred from a cell."""
    cells, fin_counts = {}, {}
    for r in db.execute("SELECT f.*, d.action, d.decision_id AS did FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND f.version=?", (portfolio_id, version)):
        c = classify(r, r)
        fin_counts[c["financial"]] = fin_counts.get(c["financial"], 0) + 1
        k = f"{c['financial']}|{c['judgement']}"
        cells[k] = cells.get(k, 0) + 1
    unresolved = db.execute("""SELECT count(*) FROM fusion_decisions d WHERE d.portfolio_id=? AND NOT EXISTS(SELECT 1 FROM brain_reflections f WHERE f.decision_id=d.decision_id AND f.version=?)""", (portfolio_id, version)).fetchone()[0]
    return dict(by_financial_outcome=fin_counts, by_outcome_and_judgement=cells, unresolved_decisions=unresolved,
                categories={k: dict(question=v, n=fin_counts.get(k, 0)) for k, v in LEARNING_CATEGORY.items()},
                recovery_cases=dict(inconclusive=fin_counts.get("INCONCLUSIVE", 0) + fin_counts.get("REJECTED_INCONCLUSIVE", 0), unresolved=unresolved, execution_failures=fin_counts.get("EXECUTION_FAILURE", 0)),
                note="a decision is judged against its own recorded expectation at the time; the outcome is separate. Neither is shown as zero when it is missing")


# ---- the investigation of one rejected decision --------------------------------------------------------------------------------------------------------------------------
def _q(question, status, answer=None, evidence=None, why_open=None):
    return dict(question=question, status=status, answer=answer, evidence=evidence, open_reason=why_open)


def rejection_investigation(db, decision_id, version=BR.VERSION):
    """A structured, deterministic investigation of ONE declined opportunity from recorded evidence only. Every question is ANSWERED with its evidence or OPEN with the reason it cannot be
    answered; none is guessed. Competing explanations are derived from which of the recorded quantities disagree, each with the observation that would separate it from the others. Nothing
    here is a closed list of findings: new questions are produced by new disagreement among the recorded numbers, and a recurring pattern becomes a skill question, not a conclusion."""
    d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (decision_id,)).fetchone()
    if d is None or d["action"] != "NO_TRADE":
        return None
    refl = db.execute("SELECT * FROM brain_reflections WHERE decision_id=? AND version=?", (decision_id, version)).fetchone()
    m = _j(refl["measures"]) if refl else {}
    stages = _j(d["stages"]) or []
    ins = [dict(r) for r in db.execute("SELECT * FROM fusion_decision_inputs WHERE decision_id=? ORDER BY member", (decision_id,))]
    el = [i for i in ins if i["eligible"] and i["weight"] > 0]
    tw = sum(i["weight"] for i in el) or 1.0
    so = {r["member"]: dict(r) for r in db.execute("SELECT * FROM brain_specialist_outcomes WHERE decision_id=? AND version=?", (decision_id, version))}
    up = m.get("outcome_up")
    if up is None and so:
        up = next(iter(so.values()))["outcome_up"]                    # the directional outcome the specialists were scored against (Central's matched, scored direction)
    qs = []
    # who said what
    up_w = sum(i["weight"] for i in el if i["p_original"] > 0.5) / tw if el else None
    qs.append(_q("Which specialist recommendations were available, and which agreed with the direction Fusion leaned toward?", "ANSWERED" if el else "OPEN",
                 dict(eligible=len(el), weight_toward_up=None if up_w is None else round(up_w, 4), fused_p=d["p_fused"], per_member={i["member"]: round(i["p_original"], 4) for i in ins}),
                 "fusion_decision_inputs", None if el else "no eligible specialist"))
    first_block = next((s["stage"] for s in stages if s.get("status") not in ("OK", None)), None)
    qs.append(_q("Which component caused the rejection?", "ANSWERED" if d["no_trade_reason"] else "OPEN", dict(reason=d["no_trade_reason"], first_non_ok_stage=first_block), "no_trade_reason, stages",
                 None if d["no_trade_reason"] else "no recorded reason"))
    ev = m.get("expected_value_unit")
    qs.append(_q("Was the stored expectation positive when it declined?", "ANSWERED" if ev is not None else "OPEN", None if ev is None else dict(expected_value_unit=ev, positive=ev > 0), "stages.EXPECTED_VALUE",
                 None if ev is not None else "no stored expectation"))
    alts = [dict(r) for r in db.execute("SELECT leverage,ev_usd,feasible,rejection,p_liquidation FROM fusion_alternatives WHERE decision_id=? ORDER BY leverage", (decision_id,))]
    viable = [a for a in alts if a["feasible"] and (a["ev_usd"] or 0) > 0]
    qs.append(_q("Would a lower leverage or a different margin have made the opportunity viable?", "ANSWERED" if alts else "OPEN", None if not alts else dict(feasible_positive_ev_leverages=[a["leverage"] for a in viable], considered=len(alts)),
                 "fusion_alternatives", None if alts else "no alternative leverages were recorded for this decision"))
    # the outcome side, kept apart from everything above
    alt = m.get("alternative_return_on_margin")
    qs.append(_q("What would the rejected trade have earned at 1x after costs (the predeclared comparator)?", "ANSWERED" if alt is not None else "OPEN", alt,
                 "NO_TRADE_ALT through the evidence gate", None if alt is not None else "counterfactual evidence incomplete or unresolved: " + ",".join(_j(refl["evidence_reasons"]) if refl else ["NO_REFLECTION"])))
    if up is not None and el:
        right = sum(i["weight"] for i in el if (i["p_original"] > 0.5) == (up == 1)) / tw
        qs.append(_q("Did the weighting suppress specialists that turned out right?", "ANSWERED", dict(weight_on_correct_specialists=round(right, 4),
                     correct_by_count=sum(1 for i in el if (i["p_original"] > 0.5) == (up == 1)), eligible=len(el)), "specialist outcomes (Central scored direction)"))
    else:
        qs.append(_q("Did the weighting suppress specialists that turned out right?", "OPEN", why_open="no compatible directional outcome yet"))
    pat = db.execute("""SELECT count(*) n, sum(CASE WHEN f.kind='REJECTED_PROFITABLE' THEN 1 ELSE 0 END) prof FROM brain_reflections f JOIN fusion_decisions x ON x.decision_id=f.decision_id
                        WHERE x.portfolio_id=? AND x.no_trade_reason IS ? AND x.asset=? AND f.version=? AND f.evidence_confirmed=1""", (d["portfolio_id"], d["no_trade_reason"], d["asset"], version)).fetchone()
    qs.append(_q("Is this rejection pattern recurring, and did similar rejections tend to be profitable?", "ANSWERED", dict(similar_confirmed=pat["n"], profitable=pat["prof"] or 0),
                 "reflections with the same reason and asset; descriptive only, a pattern is tested as a skill on later data"))
    qs.append(_q("Were projected trading costs realistic?", "OPEN", why_open="a trade that was never taken has no realised cost; the cost model is judged on executed trades"))
    qs.append(_q("Was the uncertainty penalty overstated?", "OPEN", why_open="needs the population of rejections with the same penalty, not one case; see abstention_report and skills"))
    # competing explanations derived from disagreements among recorded quantities
    hyp = []
    if ev is not None and ev > 0 and d["no_trade_reason"]:
        hyp.append(dict(explanation="a threshold or constraint blocked a positive expectation", distinguishing_test="if relaxed within bounds, do matched independent opportunities earn more net of cost?"))
        hyp.append(dict(explanation="the expectation itself was overstated", distinguishing_test="among positive-expectation rejections, is realised alternative return above that of non-positive ones?"))
    if alt is not None and ev is not None and ev <= 0 and alt > 0:
        hyp.append(dict(explanation="a correct abstention that happened to be profitable (luck)", distinguishing_test="across many such rejections the mean return is not reliably positive"))
    if viable:
        hyp.append(dict(explanation="a lower leverage was viable and was not chosen", distinguishing_test="compare the recorded feasible alternative with the chosen action on matched opportunities"))
    if up is not None and el and abs(up_w - up) > 0.5:
        hyp.append(dict(explanation="the specialist consensus was misleading for this outcome", distinguishing_test="consensus accuracy over many decisions versus a coin (specialist_findings)"))
    return dict(decision_id=decision_id, asset=d["asset"], slot=d["slot"], reason=d["no_trade_reason"], questions=qs, competing_explanations=hyp,
                judgement=None if refl is None else classify(refl, d),
                note="one case cannot establish that a rule is wrong; it generates the question the skill and experiment machinery then tests on independent evidence")


# ---- hindsight safeguards --------------------------------------------------------------------------------------------------------------------------------------------------------
def hindsight_report(db, portfolio_id, *, version=BR.VERSION, min_n=30):
    """What the rejected-opportunity record can and cannot support, before anyone concludes Fusion should be more aggressive. Compared against the single predeclared comparator only."""
    rows = [dict(r) for r in db.execute("""SELECT d.asset,d.slot,d.regime,d.no_trade_reason reason,f.kind,f.evidence_confirmed ok,f.measures FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id
                                           WHERE d.portfolio_id=? AND d.action='NO_TRADE' AND f.version=? ORDER BY d.asset,d.slot""", (portfolio_id, version))]
    total = len(rows)
    conf = [r for r in rows if r["ok"] and _j(r["measures"]).get("alternative_return_on_margin") is not None]
    out = dict(rejections=total, with_reliable_comparator=len(conf), comparator="NO_TRADE_ALT: the rejected trade at 1x, net of costs, through the evidence gate",
               hindsight_optimal_results_excluded=True, hindsight_note="best-in-hindsight leverage, direction, entry or exit are never computed or reported as achievable performance")
    if len(conf) < min_n:
        return dict(out, verdict="INSUFFICIENT_EVIDENCE", needed=min_n, reasons=["too few rejections with a reliable comparator to say anything about restriction"])
    ys = [_j(r["measures"])["alternative_return_on_margin"] for r in conf]
    mean = sum(ys) / len(ys)
    # overlap: adjacent slots of one asset share market state; the effective sample shrinks with the lag-1 autocorrelation of the comparator within each asset
    num = den = 0.0
    for a in {r["asset"] for r in conf}:
        s = [_j(r["measures"])["alternative_return_on_margin"] for r in sorted((r for r in conf if r["asset"] == a), key=lambda r: r["slot"])]
        mu = sum(s) / len(s)
        num += sum((s[i] - mu) * (s[i - 1] - mu) for i in range(1, len(s)))
        den += sum((v - mu) ** 2 for v in s)
    rho = max(0.0, min(0.95, num / den)) if den > 0 else 0.0
    neff = max(1.0, len(ys) * (1 - rho) / (1 + rho))
    sd = (sum((y - mean) ** 2 for y in ys) / (len(ys) - 1)) ** 0.5
    z = mean / (sd / math.sqrt(neff)) if sd > 0 else 0.0
    conc = {}
    for r in conf:
        conc[r["asset"]] = conc.get(r["asset"], 0) + 1
    # is the evidence that happens to be available a biased subset? compare the stored expectation of reliable vs unreliable rejections
    ev_ok = [_j(r["measures"]).get("expected_value_unit") for r in rows if r["ok"]]
    ev_bad = [_j(r["measures"]).get("expected_value_unit") for r in rows if not r["ok"]]
    ev_ok, ev_bad = [v for v in ev_ok if v is not None], [v for v in ev_bad if v is not None]
    avail_gap = None
    if len(ev_ok) >= 10 and len(ev_bad) >= 10:
        avail_gap = round(sum(ev_ok) / len(ev_ok) - sum(ev_bad) / len(ev_bad), 6)
    caveats = []
    if rho > 0.2:
        caveats.append(f"adjacent opportunities overlap (lag-1 autocorrelation {rho:.2f}): effective sample {neff:.0f} of {len(ys)}")
    if max(conc.values()) / len(conf) > 0.7:
        caveats.append("one asset supplies most of the evidence")
    if len(conf) / max(1, total) < 0.6:
        caveats.append(f"only {len(conf)} of {total} rejections have a reliable comparator; availability may depend on the outcome")
    if avail_gap is not None and abs(avail_gap) > 0.01:
        caveats.append("rejections with reliable evidence differ in stored expectation from those without: the available subset may be biased")
    supported = mean > 0 and z > 2.0 and not caveats
    return dict(out, verdict="RESTRICTION_COST_SUPPORTED" if supported else "NOT_ESTABLISHED", mean_return_on_margin=round(mean, 6), effective_sample=round(neff, 1), raw_sample=len(ys), lag1_autocorrelation=round(rho, 3),
                z_with_effective_sample=round(z, 3), asset_concentration={k: round(v / len(conf), 3) for k, v in sorted(conc.items())}, availability_gap_in_stored_expectation=avail_gap, caveats=caveats,
                multiple_testing="a single pooled comparison here; per-reason and per-regime comparisons are corrected in abstention_report and skill validation",
                note="a positive average does not mean Fusion should be more aggressive: it is evidence that a bounded relaxation deserves an independent test, not that it will earn that return")


# ---- findings about specialists and the evidence itself --------------------------------------------------------------------------------------------------------------------
def specialist_findings(db, portfolio_id, *, version=BR.VERSION, min_n=40, alpha=0.05):
    """Systematic bias, misleading consensus and uninformative expectations, found from recorded outcomes with a correction for how many things were looked at. Every finding states the
    observation that would disprove it. Silence is a result: with no structure in the data this returns no findings."""
    rows = db.execute("""SELECT o.decision_id,o.member,o.p_original,o.outcome_up,o.called_up,o.correct FROM brain_specialist_outcomes o JOIN fusion_decisions d ON d.decision_id=o.decision_id
                         WHERE d.portfolio_id=? AND o.version=? AND o.eligible=1 AND o.outcome_source='LEDGER'""", (portfolio_id, version)).fetchall()
    findings, by = [], {}
    for r in rows:
        by.setdefault(r["member"], []).append(r)
    tests = []
    for m, rs in by.items():
        n = len(rs)
        if n < min_n:
            continue
        gaps = [r["p_original"] - r["outcome_up"] for r in rs]
        mean = sum(gaps) / n
        sd = (sum((g - mean) ** 2 for g in gaps) / (n - 1)) ** 0.5
        z = mean / (sd / math.sqrt(n)) if sd > 0 else 0.0
        tests.append(("BIAS", m, n, mean, 2 * _norm_p(abs(z))))
    k = max(1, len(tests))
    for kind, m, n, mean, p in tests:
        if p * k <= alpha and abs(mean) >= 0.03:
            findings.append(dict(kind="SYSTEMATIC_SPECIALIST_BIAS", subject=m, n=n, mean_forecast_minus_outcome=round(mean, 4), p_corrected=round(min(1.0, p * k), 6),
                                 direction="over-forecasts up" if mean > 0 else "under-forecasts up", disproved_by="a later window where the mean gap is not distinguishable from zero"))
    # consensus: decisions where at least five of the six eligible specialists called the same side
    per = {}
    for r in rows:
        per.setdefault(r["decision_id"], []).append(r)
    cons = [(sum(1 for r in rs if r["called_up"] == 1), len(rs), rs[0]["outcome_up"]) for rs in per.values() if len(rs) >= 5]
    strong = [(u, t, y) for u, t, y in cons if u >= t - 1 or u <= 1]
    if len(strong) >= min_n:
        acc = sum(1 for u, t, y in strong if (u >= t - 1) == (y == 1)) / len(strong)
        z = (acc - 0.5) / math.sqrt(0.25 / len(strong))
        if _norm_p(-z) <= alpha:                          # significantly BELOW a coin
            findings.append(dict(kind="MISLEADING_CONSENSUS", subject="near-unanimous specialists", n=len(strong), consensus_accuracy=round(acc, 4), z=round(z, 3),
                                 disproved_by="a window where near-unanimous calls are right more often than a coin"))
        elif acc < 0.5 + 1.64 * math.sqrt(0.25 / len(strong)):
            findings.append(dict(kind="CONSENSUS_NOT_INFORMATIVE", subject="near-unanimous specialists", n=len(strong), consensus_accuracy=round(acc, 4),
                                 disproved_by="a window where near-unanimous calls are reliably better than a coin"))
    # does the stored expectation predict profit among rejections?
    ev_rows = [(_j(r["measures"]).get("expected_value_unit"), _j(r["measures"]).get("alternative_return_on_margin")) for r in
               db.execute("SELECT f.measures FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND d.action='NO_TRADE' AND f.evidence_confirmed=1 AND f.version=?", (portfolio_id, version))]
    ev_rows = [(e, y) for e, y in ev_rows if e is not None and y is not None]
    pos, non = [y > 0 for e, y in ev_rows if e > 0], [y > 0 for e, y in ev_rows if e <= 0]
    if len(pos) >= min_n // 2 and len(non) >= min_n // 2:
        p1, p0 = sum(pos) / len(pos), sum(non) / len(non)
        se = math.sqrt(p1 * (1 - p1) / len(pos) + p0 * (1 - p0) / len(non)) or 1e-9
        z = (p1 - p0) / se
        if _norm_p(z) > alpha:
            findings.append(dict(kind="EXPECTATION_NOT_PREDICTIVE", subject="stored expected value of rejected opportunities", n=len(ev_rows), share_profitable_when_positive=round(p1, 4),
                                 share_profitable_when_not=round(p0, 4), disproved_by="positive-expectation rejections becoming reliably more profitable than the others"))
    return dict(findings=findings, tested=dict(specialists=len(tests), consensus_n=len(strong), expectation_n=len(ev_rows)),
                note="a finding is a research question for the existing experiment pipeline; no weight, threshold or specialist changes because of it")


def evidence_duplication(db, portfolio_id, *, version=BR.VERSION, window=6, min_share=0.2):
    """Hidden duplication: the same ordered run of outcomes appearing again under different opportunity ids (a copied block, a replayed settlement). Runs of `window` consecutive per-asset
    comparator values that repeat exactly are counted once; a high share means the effective evidence is smaller than the row count."""
    seen, dup, total = {}, 0, 0
    for a in [r[0] for r in db.execute("SELECT DISTINCT asset FROM fusion_decisions WHERE portfolio_id=?", (portfolio_id,))]:
        s = [(r["slot"], _j(r["measures"]).get("alternative_return_on_margin")) for r in db.execute(
            "SELECT d.slot,f.measures FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND d.asset=? AND f.version=? AND d.action='NO_TRADE' ORDER BY d.slot", (portfolio_id, a, version))]
        vals = [v for _, v in s]
        for i in range(0, len(vals) - window + 1):
            run = tuple(vals[i:i + window])
            if None in run or len(set(run)) < 3:
                continue
            total += 1
            if run in seen and seen[run] != (a, i):
                dup += 1
            else:
                seen.setdefault(run, (a, i))
    share = 0.0 if not total else dup / total
    return dict(runs_checked=total, repeated_runs=dup, share=round(share, 4), verdict="DUPLICATION_SUSPECTED" if total >= 10 and share >= min_share else "NO_DUPLICATION_DETECTED",
                note="exact repeats of an ordered run of at least three distinct values; a repeat is counted once as one piece of evidence, never as replication")


# ---- which things deserve an expensive reasoning investigation -----------------------------------------------------------------------------------------------------------
def reasoning_triggers(db, portfolio_id, *, version=BR.VERSION, limit=5):
    """Deterministic gate for the LLM reasoning layer: ordinary reflections are handled without any model, and only the cases below are queued, highest priority first and capped. Learning
    needs none of this to run; it only decides where scarce inference is worth spending."""
    q = []
    for r in db.execute("""SELECT d.decision_id,d.asset,d.no_trade_reason,f.kind FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id
                           WHERE d.portfolio_id=? AND f.version=? AND f.evidence_confirmed=1 ORDER BY d.target_ms DESC LIMIT 400""", (portfolio_id, version)):
        so = db.execute("SELECT p_original,outcome_up FROM brain_specialist_outcomes WHERE decision_id=? AND version=? AND eligible=1", (r["decision_id"], version)).fetchall()
        if so:
            up = sum(1 for x in so if x["p_original"] > 0.5) / len(so)
            if 0.34 <= up <= 0.66:
                q.append((2, "SPECIALIST_DISAGREEMENT", r["decision_id"]))
        if r["kind"] in ("REJECTED_PROFITABLE", "LOSING_TRADE"):
            n = db.execute("""SELECT count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND f.version=? AND f.kind=? AND d.asset=? AND d.no_trade_reason IS ?""",
                           (portfolio_id, version, r["kind"], r["asset"], r["no_trade_reason"])).fetchone()[0]
            if n >= 5:
                q.append((3, "REPEATED_UNEXPLAINED_MISTAKE", r["decision_id"]))
    for r in db.execute("SELECT decision_id FROM brain_learning_progress WHERE responsibility='OUTCOME_CONSISTENCY' AND state='INCOMPATIBLE'"):
        q.append((4, "CONFLICTING_EVIDENCE", r["decision_id"]))
    try:
        for r in db.execute("SELECT skill_id,version FROM brain_skill_versions"):
            ev = db.execute("SELECT state FROM brain_skill_events WHERE skill_id=? AND version=? ORDER BY event_id DESC LIMIT 1", (r["skill_id"], r["version"])).fetchone()
            if ev and ev["state"] in ("SUSPENDED", "REJECTED"):
                q.append((3, "FAILED_OR_SUSPENDED_SKILL", f"{r['skill_id']}@{r['version']}"))
    except Exception:
        pass
    seen, out = set(), []
    for pri, kind, subject in sorted(q, key=lambda t: (-t[0], t[2])):
        if subject in seen:
            continue
        seen.add(subject)
        out.append(dict(priority=pri, trigger=kind, subject=subject))
        if len(out) >= limit:
            break
    return dict(queue=out, routine_reflections="handled deterministically, never queued", note="the queue selects where reasoning is worth its cost; it calls no model and changes nothing")


# ---- the published view (read-only; the dashboard renders this, it computes nothing) --------------------------------------------------------------------------------------
def learning_overview(db, portfolio_id, now, *, enabled, bridge_enabled=False, version=BR.VERSION):
    """One document for the Central Brain's learning state. Every number is a count of recorded rows; anything not measurable is None with the reason, never zero."""
    import brain_bridge as BB
    import brain_experience as BX
    import brain_skills as BS
    c = lambda sql, *a: db.execute(sql, a).fetchone()[0]
    decisions = c("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=?", portfolio_id)
    executed = c("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=? AND action='TRADE'", portfolio_id)
    reflected = c("SELECT count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND f.version=?", portfolio_id, version)
    kinds = {r[0]: r[1] for r in db.execute("SELECT f.kind,count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND f.version=? GROUP BY f.kind", (portfolio_id, version))}
    confirmed = c("SELECT count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.portfolio_id=? AND f.version=? AND f.evidence_confirmed=1", portfolio_id, version)
    backlog = BR.backlog(db, portfolio_id, now, version)
    versions = BS.library(db)
    states = {}
    for v in versions:
        states[v["state"]] = states.get(v["state"], 0) + 1
    link = BB.linkage(db)
    alts = c("SELECT count(*) FROM brain_failure_investigations WHERE alternative_proposal_id IS NOT NULL")
    out = dict(enabled=bool(enabled), challenger_bridge_enabled=bool(bridge_enabled),
               counts=dict(total_decisions=decisions, executed_trades=executed, rejected_opportunities=decisions - executed, completed_reflections=reflected,
                           decisions_awaiting_outcomes=backlog["specialist_pending_evidence"] + backlog["specialist_untried"],
                           profitable_rejected_alternatives=kinds.get("REJECTED_PROFITABLE", 0), avoided_losses=kinds.get("AVOIDED_LOSS", 0),
                           inconclusive_outcomes=kinds.get("INCONCLUSIVE", 0) + kinds.get("REJECTED_NEUTRAL", 0), decisions_without_a_reflection=decisions - reflected,
                           specialist_assessments_completed=c("SELECT count(*) FROM brain_specialist_outcomes WHERE version=?", version),
                           specialist_assessments_pending=None if not backlog["decisions"] else (backlog["specialist_pending_evidence"] + backlog["specialist_untried"]),
                           research_questions_generated=c("SELECT count(*) FROM brain_questions"), corrections_attempted=len([x for x in link if x["proposal_id"]]) + alts,
                           failed_corrections_investigated=c("SELECT count(*) FROM brain_failure_investigations"), skills_discovered=len(versions),
                           skills_under_validation=states.get("PROPOSED", 0) + states.get("INSUFFICIENT_EVIDENCE", 0), skills_independently_validated=states.get("VALIDATED_SHADOW", 0),
                           skills_suspended_or_retired=states.get("SUSPENDED", 0) + states.get("RETIRED", 0), skills_adopted=None, skills_rolled_back=None),
               not_measured=dict(skills_adopted="adoption into the active policy requires the frozen promotion protocol and prospective evidence; nothing is adopted by this layer",
                                 skills_rolled_back="no skill has been adopted, so nothing can have been rolled back"),
               coverage_and_maturity=dict(learning_coverage=None if not decisions else round(reflected / decisions, 4), evidence_maturity=None if not reflected else round(confirmed / reflected, 4),
                                          specialist_coverage=None if not backlog["decisions"] else round(backlog["specialist_outcomes_complete"] / backlog["decisions"], 4),
                                          note="coverage is how many decisions were learned from; maturity is how much of that evidence is reliable. They are different and both are shown"),
               backlog=backlog, decision_quality=quality_matrix(db, portfolio_id, version), hindsight=hindsight_report(db, portfolio_id, version=version),
               findings=specialist_findings(db, portfolio_id, version=version), duplication=evidence_duplication(db, portfolio_id, version=version),
               abstention=BX.abstention_report(db, portfolio_id, version=version), reasoning_queue=reasoning_triggers(db, portfolio_id, version=version),
               skills=[dict(skill_id=v["skill_id"], version=v["version"], kind=v["kind"], population=v["spec"].get("population", "EXECUTED"), statement=v["spec"]["statement"], state=v["state"],
                            parent_version=v["parent_version"]) for v in versions[:100]],
               corrections=dict(linkage=link[:100], failure_investigations=[dict(r) for r in db.execute("SELECT proposal_id,skill_id,depth,failed_state,outcome,alternative_proposal_id FROM brain_failure_investigations ORDER BY at_ms DESC LIMIT 50")]))
    return out


def specialist_view(db, portfolio_id, *, version=BR.VERSION):
    """Per-specialist accountability for display: forecast quality and its limits, how often Fusion followed or overruled it, and what is not measured."""
    acc = BR.accountability(db, version=version, min_n=20)
    return dict(specialists=acc, note="forecast-level accounting for the directional specialists only; the regime, weighting, risk and execution engines produce no directional forecast and are not scored as if they did",
                version_partition="by specialist name; the forecast model version is not recorded in Fusion's decision inputs")


def investigation_view(db, portfolio_id, *, limit=20, version=BR.VERSION):
    """Recent rejected decisions with their structured investigation, for the decision-level page. Missing, pending and insufficient states are explicit."""
    out = []
    for r in db.execute("SELECT decision_id FROM fusion_decisions WHERE portfolio_id=? AND action='NO_TRADE' ORDER BY target_ms DESC LIMIT ?", (portfolio_id, int(limit))):
        inv = rejection_investigation(db, r["decision_id"], version)
        if inv:
            out.append(inv)
    return dict(items=out, note="questions are ANSWERED from records or OPEN with the reason; nothing missing is shown as zero")
