"""Experience retrieval, evidence packets built from real records, reasoning-model accountability and the 'what do I not know' summary. Deterministic and read-only: it reads what Fusion and
the Brain have recorded and writes nothing.

Point-in-time is the rule. Experience offered for a decision at time T contains only outcomes that were KNOWN by T (the position had settled, or the abstention's counterfactual existed),
never the reflection's own timestamp, which can be later. A pre-decision packet therefore cannot contain this decision's outcome or anything learned after it."""
import json

import brain_reflection as BR
import brain_skills as BS
import reasoning_packet as RP

MATCH_KEYS = ("asset", "regime", "side", "leverage_band", "families", "uncertainty")
MIN_MATCH = 3
MIN_INFORMATIVE_N = 10


def _known(db, portfolio_id, as_of_ms, version=BR.VERSION, exclude=None):
    """Confirmed reflections whose outcome was known at `as_of_ms`, one per (asset, slot), with the time the outcome became known."""
    out, seen = [], set()
    for r in db.execute("""SELECT f.decision_id,f.kind,f.finding,f.measures,d.asset,d.slot,COALESCE(x.settled_ms,c.at_ms) AS known_ms
                           FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id
                           LEFT JOIN fusion_positions p ON p.decision_id=d.decision_id LEFT JOIN fusion_position_results x ON x.position_id=p.position_id
                           LEFT JOIN (SELECT decision_id,max(at_ms) at_ms FROM fusion_counterfactuals WHERE kind='NO_TRADE_ALT' GROUP BY decision_id) c ON c.decision_id=d.decision_id
                           WHERE d.portfolio_id=? AND f.version=? AND f.evidence_confirmed=1 ORDER BY known_ms,f.decision_id""", (portfolio_id, version)):
        if r["known_ms"] is None or r["known_ms"] > as_of_ms or r["decision_id"] == exclude or (r["asset"], r["slot"]) in seen:
            continue
        seen.add((r["asset"], r["slot"]))
        out.append(dict(r, measures=json.loads(r["measures"])))
    return out


def retrieve(db, portfolio_id, features, as_of_ms, *, k=8, min_match=MIN_MATCH, version=BR.VERSION, exclude=None):
    """Past decisions most like this one, as known at `as_of_ms`. Similarity is the number of matching decision-time features (closed vocabulary), no embedding, no model. Returns the nearest
    `k` with their measured outcome, and the aggregate over every neighbour with at least `min_match` matches next to the overall base rate, so a neighbourhood is always read against
    the population. Fewer than MIN_INFORMATIVE_N neighbours is flagged INSUFFICIENT: it is shown, not trusted."""
    pool = _known(db, portfolio_id, as_of_ms, version, exclude)
    scored = []
    for r in pool:
        f = r["measures"].get("features") or {}
        m = sum(1 for key in MATCH_KEYS if features.get(key) is not None and f.get(key) == features.get(key))
        if m >= min_match:
            scored.append((m, r))
    scored.sort(key=lambda t: (-t[0], -t[1]["known_ms"], t[1]["decision_id"]))
    rets = lambda rows: [x["measures"].get("return_on_margin") for x in rows if x["measures"].get("return_on_margin") is not None]
    near, allr = [r for _m, r in scored], rets(pool)
    nr = rets(near)
    mean = lambda v: None if not v else round(sum(v) / len(v), 6)
    return dict(as_of_ms=as_of_ms, neighbours=[dict(decision_id=r["decision_id"], matched=m, kind=r["kind"], finding=r["finding"], return_on_margin=r["measures"].get("return_on_margin"), known_ms=r["known_ms"])
                                               for m, r in scored[:k]],
                neighbourhood=dict(n=len(near), n_trades=len(nr), mean_return_on_margin=mean(nr), share_profitable=None if not nr else round(sum(1 for v in nr if v > 0) / len(nr), 4)),
                base_rate=dict(n=len(allr), mean_return_on_margin=mean(allr), share_profitable=None if not allr else round(sum(1 for v in allr if v > 0) / len(allr), 4)),
                status="INFORMATIVE" if len(nr) >= MIN_INFORMATIVE_N else "INSUFFICIENT", min_match=min_match)


def _decision(db, decision_id):
    d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (decision_id,)).fetchone()
    if d is None:
        raise KeyError(decision_id)
    return d


def decision_packet(db, decision_id, now, *, purpose, expires_ms, max_input_tokens=2048, version=BR.VERSION):
    """An immutable evidence packet from recorded rows. PRE_DECISION: only what was known at the decision (specialist forecasts, context, point-in-time skills, point-in-time experience).
    POST_DECISION_REFLECTION: the same plus, labelled as such, the matured outcome and the measured reflection. The packet builder itself refuses to carry any later fact into a
    PRE_DECISION packet (tested), so a mistake here cannot leak the outcome."""
    d = _decision(db, decision_id)
    t0 = d["decided_ms"]
    f = BR.decision_features(d)
    facts = []

    def add(i, text, cls="KNOWN_BEFORE_DECISION", avail=None, quality="GOOD", contradicts=False, value=None):
        facts.append(dict(id=i, source="fusion_record", source_ts_ms=t0 if avail is None else avail, available_ts_ms=t0 if avail is None else avail, evidence_class=cls, quality=quality, text=text,
                          contradicts=contradicts, value=value))
    ins = [dict(r) for r in db.execute("SELECT * FROM fusion_decision_inputs WHERE decision_id=? ORDER BY member", (decision_id,))]
    sides = {(1 if i["p_original"] > 0.5 else -1) for i in ins if i["eligible"] and i["p_original"] != 0.5}
    for i in ins:
        add(f"spec:{i['member']}", f"specialist {i['member']} forecast p_up={i['p_original']:.3f}, weight {i['weight']:.3f}, {'eligible' if i['eligible'] else 'excluded: ' + str(i['exclusion_reason'])}",
            contradicts=bool(len(sides) > 1 and i["eligible"] and ((1 if i["p_original"] > 0.5 else -1) != (1 if (d["p_fused"] or 0.5) > 0.5 else -1))), value=dict(p_up=i["p_original"], weight=i["weight"]))
    add("ctx:regime", f"regime {f['regime']}; family agreement {f['families']}; uncertainty bucket {f['uncertainty']}; fused p_up {d['p_fused']}")
    for sk in BS.packet_facts(db, t0, as_of=t0):
        facts.append(dict(sk, source_ts_ms=t0, available_ts_ms=t0))
    ex = retrieve(db, d["portfolio_id"], f, t0, exclude=decision_id, version=version)
    nb, base = ex["neighbourhood"], ex["base_rate"]
    add("exp:similar", f"{nb['n']} similar past decisions known by decision time (n with a trade outcome {nb['n_trades']}); mean return on margin {nb['mean_return_on_margin']} versus all-decision base rate {base['mean_return_on_margin']} "
                       f"over {base['n']}; status {ex['status']}", quality="GOOD" if ex["status"] == "INFORMATIVE" else "PARTIAL", value=dict(status=ex["status"]))
    if purpose == "POST_DECISION_REFLECTION":
        r = db.execute("SELECT * FROM brain_reflections WHERE decision_id=? AND version=?", (decision_id, version)).fetchone()
        if r is None:
            raise ValueError("no reflection recorded for this decision")
        m = json.loads(r["measures"])
        known = db.execute("""SELECT COALESCE((SELECT x.settled_ms FROM fusion_positions p JOIN fusion_position_results x ON x.position_id=p.position_id WHERE p.decision_id=?),
                                              (SELECT max(at_ms) FROM fusion_counterfactuals WHERE decision_id=?),?)""", (decision_id, decision_id, now)).fetchone()[0]
        add("outcome:result", f"outcome known at {known}: kind {r['kind']}, return on margin {m.get('return_on_margin', m.get('alternative_return_on_margin'))}, outcome source {m.get('outcome_source')}",
            cls="MATURED_OUTCOME", avail=known)
        add("reflection:finding", f"measured reflection finding {r['finding']}; evidence confirmed {bool(r['evidence_confirmed'])}; open questions "
                                  f"{sum(1 for q in json.loads(r['questions']) if q['status'] == 'OPEN')}", cls="DISCOVERED_AFTER_DECISION", avail=known)
    return RP.build_packet(purpose, facts, asset=d["asset"], opportunity_id=f"{d['asset']}:{d['slot']}", decision_id=decision_id, decision_cutoff_ms=t0, analysis_cutoff_ms=max(t0, int(now)),
                           policy_version=d["policy_id"], expires_ms=expires_ms, max_input_tokens=max_input_tokens)


# ---- reasoning-model accountability ---------------------------------------------------------------------------------------------------------------------------------
def model_accountability(db, *, min_n=20):
    """Reliability and breadth per model identity (`id@digest`) and role, from recorded assessments and inference events only. What it measures: how often output was usable, how often
    it was truncated, malformed or invalid, how many claims had to be downgraded for fabricated references or unsupported numbers, and how long it took. Unique contribution counts
    evidence ids that only this model identity cited as SUPPORTED within a deliberation (a count of what it alone pointed at, not a measure of whether it was right).

    What it does NOT measure, stated plainly: whether the model's reasoning made any decision better. That needs the comparative experiments (numerical Fusion alone against Fusion with
    each model), which are not built. `value_added` is therefore always NOT_MEASURED."""
    fam = {r["model_key"]: r["family"] for r in db.execute("SELECT model_key,family FROM brain_models")}
    by, cited = {}, {}
    for r in db.execute("SELECT deliberation_id,model_key,role,status,body,issues,late FROM brain_assessments"):
        a = by.setdefault((r["model_key"], r["role"]), dict(n=0, status={}, down=0, fab=0, claims=0, late=0))
        a["n"] += 1
        a["status"][r["status"]] = a["status"].get(r["status"], 0) + 1
        a["late"] += r["late"]
        iss = json.loads(r["issues"] or "[]")
        a["fab"] += sum(1 for x in iss if "fabricated" in x)
        a["down"] += sum(1 for x in iss if "downgraded" in x)
        if r["status"] in ("VALID", "VALID_WITH_DOWNGRADES"):
            body = json.loads(r["body"])
            a["claims"] += len(body.get("observations", []))
            for o in body.get("observations", []):
                if o["classification"] == "SUPPORTED":
                    for e in o["evidence_ids"]:
                        cited.setdefault((r["deliberation_id"], e), set()).add(r["model_key"])
    secs = {}
    for r in db.execute("SELECT model_key,role,seconds FROM brain_inference_events WHERE kind='COMPLETED' AND seconds IS NOT NULL"):
        secs.setdefault((r["model_key"], r["role"]), []).append(r["seconds"])
    uniq = {}
    for (_d, e), keys in cited.items():
        if len(keys) == 1:
            k = next(iter(keys))
            uniq[k] = uniq.get(k, 0) + 1
    out = {}
    for (mk, role), a in sorted(by.items()):
        usable = a["status"].get("VALID", 0) + a["status"].get("VALID_WITH_DOWNGRADES", 0)
        row = dict(model_key=mk, role=role, family=fam.get(mk), assessments=a["n"], status_counts=dict(sorted(a["status"].items())))
        if a["n"] < min_n:
            row["status"] = "INSUFFICIENT"
        else:
            sv = sorted(secs.get((mk, role), []))
            row.update(status="MEASURED", usable_rate=round(usable / a["n"], 4), truncation_rate=round(a["status"].get("TRUNCATED", 0) / a["n"], 4), format_failure_rate=round(a["status"].get("FORMAT_FAILURE", 0) / a["n"], 4),
                       downgraded_claims=a["down"], fabricated_references=a["fab"], claims=a["claims"], late_assessments=a["late"], median_seconds=None if not sv else sv[len(sv) // 2],
                       unique_evidence_ids=uniq.get(mk, 0))
        row["value_added"] = "NOT_MEASURED"
        out[f"{mk}|{role}"] = row
    return out


# ---- what JEV does not know -------------------------------------------------------------------------------------------------------------------------------------
def open_questions(db, *, version=BR.VERSION, top=10):
    """Aggregate the questions reflection could not answer, by question and missing input. This is the research agenda the record itself implies ('I cannot tell whether leverage helped because
    I have no usable 1x counterfactual for N of my M resolved decisions'). It proposes no experiment and runs nothing; turning an item into an experiment is the existing registry's job."""
    total = db.execute("SELECT count(*) FROM brain_reflections WHERE version=?", (version,)).fetchone()[0]
    agg = {}
    for r in db.execute("SELECT questions FROM brain_reflections WHERE version=?", (version,)):
        for q in json.loads(r["questions"]):
            if q["status"] == "OPEN":
                k = (q["question"], q.get("open_reason", ""))
                agg[k] = agg.get(k, 0) + 1
    rows = [dict(question=q, missing=why, count=n, share_of_reflections=round(n / total, 4)) for (q, why), n in sorted(agg.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
    return dict(reflections=total, open=rows, note="derived from recorded reflections only; each item is a gap in the record, not a hypothesis")


# ---- excessive abstention: investigated from counterfactuals alone ---------------------------------------------------------------------------------------------------------
def abstention_report(db, portfolio_id, *, version=BR.VERSION, min_n=30, alpha=0.05, min_effect=0.02):
    """Is Fusion abstaining too much, and where? Works with ZERO completed trades: it reads only rejected opportunities and their counterfactuals, through the same evidence gate as everything else.
    Per rejection reason: how many were rejected, how many have a reliable counterfactual, the 1x return on margin they would have earned, and whether the stored expectation was positive at the
    time (a threshold-constrained miss) or not (a correct abstention that happened to be profitable). A reason is an EXCESSIVE_ABSTENTION_CANDIDATE only if its confirmed rejections earned
    reliably more than `min_effect` of margin, the result survives correction across the reasons examined, and most of them had a positive ex-ante expectation. A candidate is a question for the
    existing research pipeline, never a change: nothing here lowers a threshold. Rejections without reliable counterfactuals are counted and named as the evidence gap, not guessed."""
    import math
    n_trade = db.execute("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=? AND action='TRADE'", (portfolio_id,)).fetchone()[0]
    n_no = db.execute("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=? AND action='NO_TRADE'", (portfolio_id,)).fetchone()[0]
    completed = db.execute("""SELECT count(*) FROM fusion_decisions d JOIN fusion_positions p ON p.decision_id=d.decision_id JOIN fusion_position_results x ON x.position_id=p.position_id
                              WHERE d.portfolio_id=? AND x.status IN ('SETTLED','LIQUIDATED')""", (portfolio_id,)).fetchone()[0]
    reasons = {}
    for r in db.execute("SELECT no_trade_reason,count(*) n FROM fusion_decisions WHERE portfolio_id=? AND action='NO_TRADE' GROUP BY no_trade_reason", (portfolio_id,)):
        reasons[r["no_trade_reason"] or "UNRECORDED"] = dict(rejected=r["n"], reflected=0, confirmed=0, unconfirmed=0, y=[], ev_nonpositive=0, ev_known=0)
    for r in db.execute("""SELECT d.no_trade_reason,f.kind,f.evidence_confirmed,f.measures FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id
                           WHERE d.portfolio_id=? AND d.action='NO_TRADE' AND f.version=?""", (portfolio_id, version)):
        a = reasons.setdefault(r["no_trade_reason"] or "UNRECORDED", dict(rejected=0, reflected=0, confirmed=0, unconfirmed=0, y=[], ev_nonpositive=0, ev_known=0))
        a["reflected"] += 1
        m = json.loads(r["measures"])
        y = m.get("alternative_return_on_margin")
        if r["evidence_confirmed"] and y is not None:
            a["confirmed"] += 1
            a["y"].append(y)
            ev = m.get("expected_value_unit")
            if ev is not None:
                a["ev_known"] += 1
                a["ev_nonpositive"] += int(ev <= 0)
        else:
            a["unconfirmed"] += 1
    testable = [k for k, a in reasons.items() if len(a["y"]) >= min_n]
    k = max(1, len(testable))
    out = {}
    for reason, a in sorted(reasons.items()):
        y, n = a["y"], len(a["y"])
        row = dict(rejected=a["rejected"], reflected=a["reflected"], confirmed=n, unreliable_counterfactual=a["unconfirmed"], unreflected=max(0, a["rejected"] - a["reflected"]))
        if n < min_n:
            row.update(verdict="INSUFFICIENT_EVIDENCE", needed=min_n)
        else:
            mean = sum(y) / n
            var = sum((v - mean) ** 2 for v in y) / (n - 1)
            z = mean / math.sqrt(var / n) if var > 0 else (math.inf if mean > 0 else -math.inf if mean < 0 else 0.0)
            p_pos, p_neg = 0.5 * math.erfc(z / math.sqrt(2)), 0.5 * math.erfc(-z / math.sqrt(2))
            pos_ev = (1 - a["ev_nonpositive"] / a["ev_known"]) if a["ev_known"] else None
            row.update(mean_return_on_margin=round(mean, 6), share_profitable=round(sum(1 for v in y if v > 0) / n, 4), positive_ev_share=None if pos_ev is None else round(pos_ev, 4),
                       p_corrected=round(min(1.0, min(p_pos, p_neg) * k), 6))
            if mean >= min_effect and p_pos * k <= alpha and pos_ev is not None and pos_ev >= 0.5:
                row["verdict"] = "EXCESSIVE_ABSTENTION_CANDIDATE"
            elif mean >= min_effect and p_pos * k <= alpha:
                row["verdict"] = "PROFITABLE_BUT_NEGATIVE_EXPECTATION_AT_THE_TIME"      # the abstention was right ex ante; it needs a forecast-bias argument, not a threshold change
            elif mean <= -min_effect and p_neg * k <= alpha:
                row["verdict"] = "ABSTENTION_JUSTIFIED"
            else:
                row["verdict"] = "NO_DETECTABLE_COST"
        out[reason] = row
    unreliable = sum(a["unconfirmed"] for a in reasons.values()) + sum(max(0, a["rejected"] - a["reflected"]) for a in reasons.values())
    return dict(decisions=n_trade + n_no, completed_trades=completed, abstentions=n_no, abstention_rate=None if not (n_trade + n_no) else round(n_no / (n_trade + n_no), 4), by_reason=out,
                evidence_gap=dict(rejections_without_reliable_counterfactual=unreliable, share=None if not n_no else round(unreliable / n_no, 4),
                                  note="these cannot be learned from; the replay budget or the missing market evidence is the constraint, not the forecasts"),
                note="a candidate is a research question for the existing pipeline; this report changes no threshold and needs no executed trade")
