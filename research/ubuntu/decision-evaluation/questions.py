"""Autonomous self-questioning from recurring decision patterns, with deterministic templates (no language model).

A question carries its observations, the recurring pattern, the proposed explanation, a bounded candidate correction, the measurable benefit, the evidence it needs and its expiry. The
corrections are proposals only: they go to an isolated research inbox for the existing, authorised challenger lifecycle. This engine never writes into Fusion or the hypothesis engine.
A question is never recreated from the same unchanged evidence, and a correction that an existing experiment already tried and rejected is not proposed again without new evidence."""
import json

import database as D
import reach
import sources as S
from configuration import canonical, digest

# observation -> (explanation, [(engine, parameter, direction)], measurable benefit)
TEMPLATES = {
    "NEGATIVE_EXPECTED_VALUE": ("The expected movement estimate may be too small, or the cost estimate too large, so costs appear to exceed the edge more often than realised outcomes support.",
                                [("fusion", "hurdle_usd", -1), ("fusion", "min_edge", -1)], "higher net portfolio return per eligible opportunity at no larger drawdown"),
    "EDGE_BELOW_MINIMUM": ("The minimum directional edge may reject opportunities whose net expectation is positive.", [("fusion", "min_edge", -1)], "higher net return per eligible opportunity"),
    "EXCESSIVE_SHRINKAGE": ("Probability shrinkage may remove usable edge when the model families already agree.", [("fusion", "shrink_k", -1)], "better calibrated adjusted probabilities (lower Brier score) and higher net return"),
    "MODEL_DISAGREEMENT": ("The disagreement penalty may suppress useful signals.", [("fusion", "disagreement_penalty", -1)], "higher net return where families disagree"),
    "NO_FEASIBLE_POSITIVE_SCORE": ("The risk and liquidation penalties may leave no feasible positive-score action in conditions that were not dangerous.", [("fusion", "liq_penalty", -1), ("fusion", "risk_aversion", -1)], "higher net return without more liquidations"),
    "SCORE_BELOW_HURDLE": ("The score hurdle may be higher than the realised value of the rejected opportunities supports.", [("fusion", "hurdle_usd", -1)], "higher net return per eligible opportunity"),
    "FORECAST_DIRECTION": ("The direction forecast loses repeatedly in this context; more shrinkage or a higher edge requirement may avoid those trades.", [("fusion", "min_edge", +1), ("fusion", "shrink_k", +1)], "fewer losing trades with unchanged net return on the winners"),
    "LEVERAGE": ("Leverage amplified repeated losses that a lower leverage would have limited.", [("fusion", "liq_penalty", +1), ("fusion", "risk_aversion", +1)], "lower drawdown and fewer liquidations at comparable return"),
    "EXIT_TIMING": ("Positions repeatedly gave back large unrealised gains before exiting.", [("fusion", "stop_sigma", -1)], "higher captured fraction of favourable excursion"),
    "ENTRY_TIMING": ("Entry costs repeatedly reduced otherwise sound trades.", [("fusion", "hurdle_usd", +1)], "lower entry cost per trade"),
    "MARKET_REGIME": ("Rejections concentrate where the regime is unknown, which may be a fallback that never allows trading.", [], "trade participation only where the regime evidence supports it"),
}


def _base_params(eng):
    try:
        row = eng.db.execute("SELECT policy_id FROM decision_reviews WHERE source_engine='FUSION' AND portfolio_id='fusion-primary' ORDER BY first_seen_ms DESC LIMIT 1").fetchone()
        return S.fusion_policy_params(eng.paths.fusion_db, row[0]) if row else {}
    except Exception:
        return {}


def _bounded(proto, base, name, direction):
    lo, hi = proto["learning"]["bounds"][name]
    step = proto["learning"]["max_step_fraction"]
    v = base.get(name)
    if v is None:
        return None
    new = round(max(lo, min(hi, v * (1 + direction * step))), 6)
    return dict(parameter=name, from_value=v, to_value=new, within_bounds=bool(lo <= new <= hi and abs(new - v) > 1e-12 and lo <= v <= hi))


def _rejected_experiments(eng):
    """(parameter, direction) pairs that an existing experiment already tried and rejected. Two sources: formal Fusion candidates, and proposals the consumer screened out BEFORE any
    candidate existed (the production case: every proposal was turned down in preliminary behavioural screening, so none ever became a candidate)."""
    import lineage
    out = set(lineage.rejected_directions(eng))
    lr = S.fusion_learning(eng.paths.fusion_db)
    for c in lr.get("candidates", []):
        if str(c["status"]).upper() in ("REJECTED", "FAILED", "ROLLED_BACK", "RETIRED"):
            try:
                for k, (a, b) in json.loads(c["mutation"]).items():
                    out.add((k, 1 if b > a else -1))
            except (ValueError, TypeError):
                continue
    return out


def _make(eng, now, kind, subject, pattern, observation, observed, templ_key, refs, n_ind, extra_changes=None):
    proto = eng.proto
    base = _base_params(eng)
    expl, fam, benefit = TEMPLATES.get(templ_key, ("The pattern has no template yet; it is recorded for investigation.", [], "to be defined with the first reviewer"))
    changes = list(extra_changes or [])
    if not changes:
        for engine, p, d in fam:
            c = _bounded(proto, base, p, d)
            if c:
                changes.append(dict(c, engine=engine, direction=d))
    rej = _rejected_experiments(eng)
    qid = "Q-" + digest((kind, subject, [(c["parameter"], c["direction"]) for c in changes]), 16)
    ev_digest = digest((pattern["pattern_id"] if pattern else subject, n_ind))
    prior = eng.db.execute("SELECT question_id,status,independent_at_creation FROM research_questions WHERE question_id=? OR question_id LIKE ? ORDER BY created_ms DESC", (qid, qid + "-r%")).fetchall()
    if prior:
        latest = prior[0]
        if latest["status"] in ("OPEN", "TESTING"):
            return None
        if n_ind < latest["independent_at_creation"] + proto["questions"]["new_independent_for_reopen"]:
            return None             # the same unchanged evidence: not recreated
        qid = f"{qid.split('-r')[0]}-r{len(prior)}"
    open_n = eng.db.execute("SELECT count(*) FROM research_questions WHERE status IN ('OPEN','TESTING')").fetchone()[0]
    if open_n >= proto["questions"]["max_open"]:
        return None
    already = [c for c in changes if (c["parameter"], c["direction"]) in rej]
    body = dict(question_id=qid, kind=kind, observation=observation, source_observations=observed, recurring_pattern=pattern and dict(pattern_id=pattern["pattern_id"], key=pattern["key"], independent=n_ind),
                decision_references=refs[:10], proposed_explanation=expl, candidate_correction=changes, expected_measurable_benefit=benefit,
                required_evidence=f">= {proto['skill']['min_matched_for_conclusion']} matched independent opportunities and >= {proto['skill']['min_prospective_weeks_validated']} prospective weeks, validated by the existing independent evaluation",
                validation_protocol="isolated research comparison on identical eligible opportunities; existing historical screening, walk-forward, prospective shadow and independent review",
                expires_after_days=proto["questions"]["expire_after_days"], previously_rejected=bool(already),
                note=("a correction in the same direction was already tried and rejected by an existing experiment; it is held until new independent evidence exists" if already else None))
    status = "OPEN" if not already else "HELD_PREVIOUSLY_REJECTED"
    # causal-order screen BEFORE anything is proposed: a change that cannot reach the condition that stopped these decisions is recorded, not published
    screens = {}
    if status == "OPEN" and pattern:
        for c in changes:
            screens[c["parameter"]] = reach.screen(eng, pattern["pattern_id"], c["parameter"])
        if screens:
            body["reachability_screen"] = screens
            if all(s["verdict"] == "UNREACHABLE" for s in screens.values()):
                blockers = sorted({b for s in screens.values() for b in s["blockers"]})
                body["binding_blockers"] = blockers
                body["competing_explanations"] = list(reach.EXPECTED_VALUE_EXPLANATIONS) if "NEGATIVE_EXPECTED_VALUE" in blockers else []
    eng.db.execute("INSERT INTO research_questions VALUES(?,?,?,?,?,?,?,?)", (qid, pattern["pattern_id"] if pattern else "P-" + digest(subject, 16), now, status, ev_digest, n_ind, None, canonical(body)))
    if status == "OPEN":
        for i, c in enumerate(changes):
            pid = "C-" + digest((qid, c["parameter"], c["direction"]), 16)
            unreachable = screens.get(c["parameter"], {}).get("verdict") == "UNREACHABLE"
            eng.db.execute("INSERT OR IGNORE INTO correction_proposals VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (pid, qid, c.get("engine", "fusion"), "THRESHOLD_OR_PENALTY", canonical({c["parameter"]: [c["from_value"], c["to_value"]]}), int(c["within_bounds"]), now,
                            "SCREENED_OUT" if unreachable else "PROPOSED" if c["within_bounds"] else "RESEARCH_ONLY", None, canonical(dict(question_id=qid, screen=screens.get(c["parameter"]), **c))))
    return qid


def run(eng, now):
    """Generate questions from the current patterns, threshold results and conservatism signal. Idempotent."""
    proto = eng.proto
    made = []
    minimum = proto["patterns"]["min_independent"]
    with D.tx(eng.db):
        for p in eng.db.execute("SELECT * FROM patterns WHERE state IN ('RECURRING','CANDIDATE_EXPLANATION','VALIDATED','RETAINED') ORDER BY pattern_id").fetchall():
            body = json.loads(p["body"] or "{}")
            refs = [r[0] for r in eng.db.execute("SELECT review_id FROM pattern_members WHERE pattern_id=? LIMIT 10", (p["pattern_id"],))]
            n = p["independent_count"]
            if n < minimum:
                continue
            observed = dict(independent=n, occurrences=p["occurrence_count"], impact_usd=p["impact_usd"], conclusion=p["conclusion"], provenance=body.get("provenance_mix"))
            q = None
            if p["kind"] == "ABSTENTION" and (p["impact_usd"] or 0) > 0:
                first = p["key"].split("|")[1]
                q = _make(eng, now, "EXCESSIVE_RESTRICTION", p["key"], p, f"{n} independent opportunities rejected first by {first} had a positive 1x alternative on average (total {p['impact_usd']:+.2f} USD).", observed, first, refs, n)
            elif p["kind"] == "WEAKNESS":
                cause = p["key"].split("|")[1]
                q = _make(eng, now, "RECURRING_WEAKNESS", p["key"], p, f"{n} independent losing trades are associated with {cause} (total {p['impact_usd']:+.2f} USD).", observed, cause, refs, n)
            elif p["kind"] == "SUCCESS" and p["state"] in ("RECURRING", "CANDIDATE_EXPLANATION"):
                q = _make(eng, now, "REPEATABLE_SUCCESS", p["key"], p, f"{n} independent profitable, process-supported trades share {p['key']}. Is this repeatable or favourable conditions?", observed, "SUCCESS", refs, n)
            if q:
                made.append(q)
                if p["state"] == "RECURRING":
                    eng.db.execute("UPDATE patterns SET state='CANDIDATE_EXPLANATION',experiment_id=NULL WHERE pattern_id=?", (p["pattern_id"],))
                    eng.db.execute("INSERT INTO pattern_events(pattern_id,at_ms,state,occurrence_count,independent_count,impact_usd,conclusion,note) VALUES(?,?,?,?,?,?,?,?)",
                                   (p["pattern_id"], now, "CANDIDATE_EXPLANATION", p["occurrence_count"], n, p["impact_usd"], p["conclusion"], "research question " + q))
        # threshold candidates with a potential advantage over the incumbent
        th = proto["thresholds"]
        for r in eng.db.execute("SELECT * FROM threshold_results ORDER BY candidate").fetchall():
            b = json.loads(r["body"])
            a = b["assessment"]
            if b.get("is_incumbent") or b.get("no_effect") or a["conclusion"] not in ("POTENTIAL_REPEATABLE_ADVANTAGE", "INDEPENDENTLY_VALIDATED") or a["n"] < proto["skill"]["min_matched_for_conclusion"]:
                continue
            inc = th["incumbent"]
            ch = []
            if b["min_edge"] != inc["min_edge"]:
                ch.append(dict(parameter="min_edge", from_value=inc["min_edge"], to_value=b["min_edge"], within_bounds=not b["research_only"], direction=1 if b["min_edge"] > inc["min_edge"] else -1, engine="fusion"))
            if not ch:
                continue
            fake = dict(pattern_id="P-" + digest(("THRESHOLD", b["candidate"]), 16), key=b["candidate"])
            eng.db.execute("INSERT OR IGNORE INTO patterns(pattern_id,kind,engine,asset,context,policy_version,key,state,occurrence_count,independent_count,impact_usd,conclusion,first_ms,last_ms,body) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (fake["pattern_id"], "THRESHOLD", "FUSION", None, None, None, b["candidate"], "RECURRING", a["n"], a["n"], b["net_vs_incumbent_usd"], a["conclusion"], now, now, canonical(b)))
            q = _make(eng, now, "THRESHOLD_CANDIDATE", b["candidate"], fake, f"Replaying all {a['n']} eligible opportunities, {b['candidate']} earned {b['net_vs_incumbent_usd']:+.2f} USD more than the incumbent rule.",
                      dict(independent=a["n"], conclusion=a["conclusion"], ci=a["ci"]), "EDGE_BELOW_MINIMUM", [], a["n"], extra_changes=ch)
            if q:
                made.append(q)
        cons = json.loads(eng.meta("conservatism", "[]") or "[]")
        for c in cons:
            if c["signal"]:
                fake = dict(pattern_id="P-" + digest(("CONSERVATISM", c["engine"]), 16), key="conservatism|" + c["engine"])
                eng.db.execute("INSERT OR IGNORE INTO patterns(pattern_id,kind,engine,asset,context,policy_version,key,state,occurrence_count,independent_count,impact_usd,conclusion,first_ms,last_ms,body) "
                               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (fake["pattern_id"], "CONSERVATISM", c["engine"], None, None, None, fake["key"], "RECURRING", c["decisions"], c["decisions"], None, "INSUFFICIENT_EVIDENCE", now, now, canonical(c)))
                q = _make(eng, now, "CONSERVATISM_SIGNAL", fake["key"], fake, f"{c['engine']} rejected {c['abstention_rate']:.0%} of {c['decisions']} opportunities (longest run {c['longest_rejection_run']}, mostly {c['dominant_reason']}).",
                          dict(independent=c["decisions"]), "MARKET_REGIME" if c.get("dominant_reason") == "REGIME" else "NEGATIVE_EXPECTED_VALUE" if c.get("dominant_reason") == "EDGE_DOES_NOT_COVER_COSTS" else "EDGE_BELOW_MINIMUM", [], c["decisions"])
                if q:
                    made.append(q)
        _expire(eng, now)
    return dict(questions_created=made)


def run_untemplated(eng, now):
    """Questions from discoveries and from the research process itself. Run AFTER the lineage has been synchronised, so a process finding reads the same statuses the lineage shows."""
    with D.tx(eng.db):
        return dict(discovery_questions=from_discoveries(eng, now), process_questions=from_process(eng, now))


# ---- questions that no template names --------------------------------------------------------------------------------------------------------------------------------------------
CAPABILITY = {"forecast_direction": "directional and context-conditional forecasting challengers (promotion-lab: evolution.directional, evolution.challengers)",
              "regime": "regime-conditional correction methods (promotion-lab: evolution.methods) and the Market Regime engine's time-correct labels",
              "confidence": "probability calibration methods (promotion-lab: evolution.methods)", "uncertainty": "probability calibration methods (promotion-lab: evolution.methods)",
              "leverage_bucket": "alternative-leverage counterfactuals (leverage-lab, replayed through replay-lab position simulation)",
              "asset": "asset-specific correction methods (promotion-lab: evolution.methods)", "first_stop": "the Fusion decision-path analysis (fusion-lab: correction.decision_path)",
              "forecast_change": "responsiveness analysis of the member forecasts", "policy": "policy-versus-policy matched comparison (fusion-lab evaluator)",
              "utc_block": "time-conditioned calibration", "day_type": "time-conditioned calibration", "engine": "engine-versus-engine matched comparison"}


def _free_question(eng, now, kind, key, pattern_kind, observation, observed, hypothesis, n_ind, refs, capabilities, experiments, confounders, explanations):
    """A research question created from a finding that no template names. Contract: observation, hypothesis, competing explanations, populations, materiality, sample size, evidence for and
    against, confounders, required capabilities, proposed experiments, falsification and success criteria, priority, budget and status."""
    proto = eng.proto
    qid = "Q-" + digest((kind, key), 16)
    pid = "P-" + digest((pattern_kind, key), 16)
    if eng.db.execute("SELECT 1 FROM research_questions WHERE question_id=?", (qid,)).fetchone():
        return None
    if eng.db.execute("SELECT count(*) FROM research_questions WHERE status IN ('OPEN','TESTING')").fetchone()[0] >= proto["questions"]["max_open"]:
        return None
    eng.db.execute("INSERT OR IGNORE INTO patterns(pattern_id,kind,engine,asset,context,policy_version,key,state,occurrence_count,independent_count,impact_usd,conclusion,first_ms,last_ms,body) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, pattern_kind, "FUSION", None, None, None, key, "OBSERVATION", n_ind, n_ind, None, "INSUFFICIENT_EVIDENCE", now, now, canonical(observed)))
    for rid in refs[:20]:
        eng.db.execute("INSERT OR IGNORE INTO pattern_members SELECT ?,review_id FROM decision_reviews WHERE review_id=?", (pid, rid))
    body = dict(question_id=qid, kind=kind, observation=observation, originating_observation=dict(key=key, source=pattern_kind), discovery_method="de-discovery-v1 / de-process-v1 (template-free)",
                hypothesis=hypothesis, alternative_explanations=list(explanations), affected_population=observed.get("population"), comparison_population=observed.get("comparison"),
                economic_materiality=observed.get("materiality"), independent_sample_size=n_ind, supporting_evidence=observed.get("supporting"), contradictory_evidence=observed.get("contradicting") or "none recorded",
                confounders=list(confounders), required_capabilities=list(capabilities), proposed_experiments=list(experiments), epistemic_status="ASSOCIATION",
                falsification_criteria="the association does not recur in later, unseen decisions, or disappears when the competing explanations are controlled for",
                success_criteria="an independently validated, prospectively confirmed improvement over the unchanged baseline on matched opportunities (the frozen protocol's requirements are not reduced)",
                priority="MATERIAL" if abs(observed.get("effect") or 0) >= 0.05 else "ROUTINE", research_budget=dict(experiments=len(experiments), note="bounded by the existing historical-experiment budget"),
                recurring_pattern=dict(pattern_id=pid, key=key, independent=n_ind), expires_after_days=proto["questions"]["expire_after_days"], candidate_correction=[],
                discovery=dict(cell=observed.get("cell"), scan=observed.get("scan"), effect=observed.get("effect"), discovery_id=key if kind == "DISCOVERED_ASSOCIATION" else None),
                note="no correction is proposed: the association is investigated first; a change is only a candidate after an experiment separates the explanations")
    eng.db.execute("INSERT INTO research_questions VALUES(?,?,?,?,?,?,?,?)", (qid, pid, now, "OPEN", digest((key, n_ind)), n_ind, None, canonical(body)))
    return qid


def from_discoveries(eng, now):
    made = []
    for d in eng.db.execute("SELECT * FROM discoveries ORDER BY first_ms,discovery_id").fetchall():
        c = json.loads(d["body"])
        dims = c["dims"]
        caps = [CAPABILITY[x] for x in dims if x in CAPABILITY]
        scan = d["scan"]
        what = {"TRADES": "executed trades", "ABSTENTIONS": "abstentions (the alternative that was not taken)", "PARTICIPATION": "how often the system acts at all"}[scan]
        cell = " and ".join(f"{k}={v}" for k, v in c["cell"])
        better = "higher" if c["effect"] > 0 else "lower"
        obs = f"For {what}, the group [{cell}] has a {better} outcome than all other decisions by {c['effect']:+.4f} (mean {c['mean_in']:+.4f} against {c['mean_rest']:+.4f}); {c['n']} independent opportunities, family-wise p {c['fwer_p']}"
        observed = dict(population=cell, comparison="all other independent decisions of the same kind", materiality=dict(effect=c["effect"], unit="return on margin per decision" if scan != "PARTICIPATION" else "participation rate"),
                        supporting=dict(z=c["z"], halves=c["halves"], fwer_p=c["fwer_p"]), effect=c["effect"], cell=c["cell"], scan=scan)
        q = _free_question(eng, now, "DISCOVERED_ASSOCIATION", d["discovery_id"], "DISCOVERY", obs, observed,
                           f"the difference reflects a systematic weakness or a systematic omission in decisions with [{cell}]", c["n"], c["reviews"], caps or ["a capability for these dimensions is not registered"],
                           [dict(experiment="matched historical comparison of the group against its complement, with the competing explanations controlled one at a time", executor="replay-lab (historical experiment request)", requires=caps)],
                           ["market regime", "asset mix", "period concentration", "overlapping opportunities", "selection by the very search that found the group"], DS_COMPETING)
        if q:
            made.append(q)
    return made


def from_process(eng, now):
    import process
    made = []
    fc = S.fusion_correction(eng.paths.fusion_db)
    for f in process.findings(eng, now, fc if fc.get("available") else None):
        observed = dict(population="the research process", comparison="its own earlier behaviour", supporting=f["counts"], effect=None, materiality=None)
        q = _free_question(eng, now, "PROCESS_WEAKNESS", f["key"], "PROCESS", f["observation"], observed, "the investigation method, not only the decisions, may be limiting what JEV can learn",
                           max(1, sum(f["counts"].values())), [], [f["capability"]], [dict(experiment="inspect which stage of the correction lifecycle stops the work and what would let it proceed", executor="decision-evaluation / promotion-lab", requires=[f["capability"]])],
                           ["too little evidence so far", "an intentional safeguard working as designed"], PROCESS_EXPLANATIONS)
        if q:
            made.append(q)
    return made


DS_COMPETING = ("forecast calibration deteriorated in this group", "correlated model errors", "regime dependence", "an incorrect expected-payoff assumption", "excessive leverage",
                "execution cost underestimated", "concentration in a single market event", "normal statistical variation (a group chosen after looking at many)")
PROCESS_EXPLANATIONS = ("the method cannot reach the target (a structural limit)", "there has not been enough evidence yet", "a safeguard is doing what it was designed to do", "the data needed is not available to the consumer")


def _expire(eng, now):
    day = 24 * 3600 * 1000
    for q in eng.db.execute("SELECT question_id,created_ms,body FROM research_questions WHERE status='OPEN'").fetchall():
        days = json.loads(q["body"]).get("expires_after_days", 60)
        if now - q["created_ms"] > days * day:
            eng.db.execute("UPDATE research_questions SET status='EXPIRED',closed_ms=? WHERE question_id=?", (now, q["question_id"]))
            eng.db.execute("UPDATE correction_proposals SET status='EXPIRED' WHERE question_id=? AND status='PROPOSED'", (q["question_id"],))
