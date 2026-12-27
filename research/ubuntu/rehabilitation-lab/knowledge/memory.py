"""Persistent research memory: what was tried, in which conditions, with how much evidence, and what happened.

Conclusions are generated from recorded numbers only. A failed approach is skipped for the same weakness/regime unless
materially new evidence justifies retesting; the justification is recorded when that happens."""
from configuration import DAY
from stats import digest

SUCCESS = "CONFIRMED_IMPROVEMENT"
FAIL = "CONFIRMED_NO_BENEFIT"
AWAIT = "AWAITING_CONFIRMATION"
INCONCL = "INCONCLUSIVE"

OUTCOME_STATUS = {
    "REHABILITATION_SUCCESSFUL": SUCCESS, "IMPROVED": SUCCESS,
    "REHABILITATION_REJECTED": FAIL, "NO_MEASURABLE_IMPROVEMENT": FAIL, "DEGRADED": FAIL,
    "HISTORICAL_SCREEN_FAILED": FAIL, "WALK_FORWARD_FAILED": FAIL,
    "INTEGRITY_FAILURE": INCONCL, "INCONCLUSIVE": INCONCL, "INSUFFICIENT_EVIDENCE": AWAIT, "SHADOW_TESTING": AWAIT}

RETEST_AFTER_DAYS = 90
RETEST_EVIDENCE_GROWTH = 1.5
RETEST_MIN_NEW_OPPS = 120


def conclusion_text(strategy, weakness, outcome, evidence_n, numbers):
    """Plain description built only from recorded figures."""
    bits = []
    if numbers.get("gain") is not None:
        bits.append(f"paired Brier gain {numbers['gain']:+.5f}")
    if numbers.get("interval"):
        lo, hi = numbers["interval"]
        bits.append(f"interval {lo:+.5f}..{hi:+.5f}")
    if numbers.get("failed_stage"):
        bits.append(f"stopped at {numbers['failed_stage']}")
    detail = "; ".join(bits) if bits else "no measured figures recorded"
    return f"{strategy} for {weakness}: {outcome} on {evidence_n} observations ({detail})."


def record(db, now, *, candidate_id, model_id, family, asset, weakness, intervention, regime, outcome, evidence_n, numbers,
           config_hash=None, labeled_total=None, last_slot=None, context=None, evidence_digest=None, policy="correction-policy-v1"):
    """`regime` stays the legacy flat column. `context` (evolution.context) is the structured, immutable record of the market condition
    the diagnosis was made in; it is written once with the first record of a candidate and never overwritten by later outcomes."""
    status = OUTCOME_STATUS.get(outcome, INCONCL)
    mid = digest([candidate_id, intervention])[:20]
    text = conclusion_text(intervention, weakness, outcome, evidence_n, numbers)
    db.execute("""INSERT INTO research_memory(memory_id,family,asset,weakness,intervention,regime,outcome,evidence_n,conclusion,status,
                  candidate_id,model_id,created_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(memory_id) DO UPDATE SET outcome=excluded.outcome,evidence_n=excluded.evidence_n,
                  conclusion=excluded.conclusion,status=excluded.status""",
               (mid, family, asset, weakness, intervention, regime, outcome, evidence_n, text, status, candidate_id, model_id, now))
    if context is not None or labeled_total is not None:
        from evolution import context as ctxmod
        db.execute("INSERT OR IGNORE INTO memory_context(memory_id,config_hash,labeled_total,last_slot,evidence_digest,regime_context,policy,recorded_ms) "
                   "VALUES(?,?,?,?,?,?,?,?)", (mid, config_hash, labeled_total, last_slot, evidence_digest, ctxmod.dumps(context or {}), policy, now))
    return mid


def consult(db, now, family, asset, weakness, intervention, regime, evidence_n, config_hash=None, labeled_total=None, context=None,
            model_id=None, parent_version=None):
    """Return dict(allowed, score, reason, reconsidered, notes). Higher score is tried first.

    config_hash: when given, only attempts of that exact configuration count; a different configuration of the same intervention is a
    different experiment (it must still be justified elsewhere, see evolution.followup).
    labeled_total: total labeled observations now. When given, evidence growth is measured against the total recorded by the earlier
    attempt (memory_context); if the earlier attempt did not record it, growth is NOT assumed.
    context: structured regime context of the current diagnosis; compared only within one vocabulary.
    model_id/parent_version: when the same model has since been retrained (a new parent version) the earlier failure was about a different
    parent, which is a recorded reason to retest."""
    from evolution import context as ctxmod
    rows = db.execute("""SELECT m.*, mc.labeled_total AS ctx_labeled, mc.regime_context AS ctx_json, c.config_hash AS cfg, c.model_id AS cand_model, c.parent_version AS cand_parent
                         FROM research_memory m LEFT JOIN memory_context mc ON mc.memory_id=m.memory_id
                         LEFT JOIN candidates c ON c.candidate_id=m.candidate_id
                         WHERE m.family=? AND m.weakness=? AND m.intervention=? ORDER BY m.created_ms""",
                      (family, weakness, intervention)).fetchall()
    if config_hash is not None:
        rows = [r for r in rows if r["cfg"] == config_hash]
    if not rows:
        return dict(allowed=True, score=0.0, reason="no prior evidence for this intervention", reconsidered=None, notes=[])
    wins = [r for r in rows if r["status"] == SUCCESS]
    fails = [r for r in rows if r["status"] == FAIL]
    pend = [r for r in rows if r["status"] in (AWAIT, INCONCL)]
    if config_hash is not None:
        # The same exact configuration that ended inconclusively is not a fresh experiment: it needs the same changed evidence as a failure.
        # An integrity/infrastructure stop never says anything about the idea, so it stays eligible.
        done = [r for r in pend if r["status"] == INCONCL and r["outcome"] != "INTEGRITY_FAILURE"]
        fails = sorted(fails + done, key=lambda r: r["created_ms"])
        pend = [r for r in pend if r not in done]
    if wins:
        return dict(allowed=True, score=2.0 + len(wins) - .5 * len(fails),
                    reason=f"previously confirmed to help in {len(wins)} case(s)", reconsidered=None, notes=[])
    if fails and not pend:
        last = fails[-1]
        why, notes = [], []
        if labeled_total is not None:
            base = last["ctx_labeled"]
            if base is None:
                notes.append("evidence growth cannot be established: the earlier attempt did not record its total labeled count")
            elif labeled_total >= RETEST_EVIDENCE_GROWTH * base and labeled_total - base >= RETEST_MIN_NEW_OPPS:
                why.append(f"evidence grew from {base} to {labeled_total} labeled observations")
        elif evidence_n >= RETEST_EVIDENCE_GROWTH * last["evidence_n"] and evidence_n - last["evidence_n"] >= RETEST_MIN_NEW_OPPS:
            why.append(f"evidence grew from {last['evidence_n']} to {evidence_n} observations")
        if now - last["created_ms"] >= RETEST_AFTER_DAYS * DAY:
            why.append(f"{RETEST_AFTER_DAYS}+ days elapsed since the last failure")
        if context is not None:
            cmp = ctxmod.compare(ctxmod.loads(last["ctx_json"]), context)
            if cmp["status"] == ctxmod.CHANGED:
                why.append(f"different market condition ({cmp['detail']})")
            elif cmp["status"] == ctxmod.NOT_COMPARABLE:
                notes.append("market-condition change not established: " + cmp["detail"])
        elif regime and last["regime"] is not None and last["regime"] != regime:
            why.append(f"different market condition ({last['regime']} -> {regime})")
        if model_id is not None and parent_version is not None and last["cand_model"] == model_id and last["cand_parent"] is not None \
                and last["cand_parent"] != parent_version:
            why.append(f"the parent model was retrained (version {last['cand_parent']} -> {parent_version})")
        if last["asset"] != asset:
            why.append(f"different asset ({last['asset']} -> {asset})")
        if why:
            return dict(allowed=True, score=-1.0 + .1 * len(why), reason="retesting: " + "; ".join(why),
                        reconsidered="; ".join(why), notes=notes)
        return dict(allowed=False, score=-9.0, reason=f"already failed under the same conditions ({last['conclusion']})",
                    reconsidered=None, notes=notes)
    return dict(allowed=True, score=0.5 if pend else 0.0, reason="prior attempt still awaiting confirmation or inconclusive", reconsidered=None, notes=[])


def mark_reconsidered(db, now, family, weakness, intervention, reason):
    db.execute("UPDATE research_memory SET reconsidered_reason=?, reconsidered_ms=? WHERE family=? AND weakness=? AND intervention=? "
               "AND status=?", (reason, now, family, weakness, intervention, FAIL))
