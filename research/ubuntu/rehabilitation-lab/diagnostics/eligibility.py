"""Model classification and rehabilitation eligibility.

Existing evaluation decisions keep their meaning: an existing 'rejected' (engine kept the training-frequency baseline) is
reported as REJECTED, never overwritten. INSUFFICIENT_EVIDENCE is never treated as failure and never leads to a cycle."""
from configuration import (HEALTHY, INSUFFICIENT_EVIDENCE, DECLINING, UNDERPERFORMING, REJECTED, REHABILITATION_ELIGIBLE,
                           REHABILITATION_IN_PROGRESS, WAITING_FOR_DATA, BLOCKED, UNSUPPORTED, DAY)
from stats import block_bootstrap, flat_mean, mean, digest, brier


def skill_gains(opps):
    """Per-opportunity gain of the model over the same version's baseline: baseline loss - model loss (positive is better)."""
    return [brier(o.base, o.y) - brier(o.p, o.y) for o in opps if o.y is not None]


def chunk(xs, size):
    return [xs[i:i + size] for i in range(0, len(xs), size) if len(xs[i:i + size]) >= max(2, size // 2)]


def assess(stream, proto, now_ms, ctx):
    ev = proto["eligibility"]
    labeled = stream.labeled
    n = len(labeled)
    evidence = dict(model_id=stream.model_id, version=stream.version, labeled=n, opportunities=len(stream.opps),
                    latest_slot=labeled[-1].slot if labeled else None,
                    existing_decision=stream.decision, existing_verdict=stream.existing_verdict, protocol=proto["version"])

    def done(cls, reason, base=None, **extra):
        evidence.update(extra)
        evidence["base_classification"] = base or cls
        evidence["digest_inputs"] = [stream.model_id, stream.version, n, evidence["latest_slot"], cls]
        return dict(classification=cls, base_classification=base or cls, reason=reason, evidence=evidence,
                    digest=digest(evidence["digest_inputs"]), eligible=cls == REHABILITATION_ELIGIBLE)

    if not stream.supported:
        return done(UNSUPPORTED, stream.unsupported_reason or "model family has no supported evaluation adapter")
    if ctx.get("source_problems"):
        return done(BLOCKED, "data-quality problem recorded by the source: " + "; ".join(ctx["source_problems"][:3]))
    if ctx.get("source_stale"):
        return done(WAITING_FOR_DATA, "source evaluation data is stale; deferring until it is fresh")
    if not stream.opps:
        return done(WAITING_FOR_DATA, "no forecast opportunities have been registered yet")

    gains = skill_gains(labeled)
    rejected = bool(stream.decision and stream.decision.get("rejected"))

    def gate(base, reason, mode):
        """Apply the shared rehabilitation gates to an already-classified weakness."""
        evidence["evidence_mode"] = mode
        if ctx.get("open_cycle"):
            return done(REHABILITATION_IN_PROGRESS, "a rehabilitation cycle is open for this model", base)
        if mode == "FORWARD" and n < ev["min_labeled_for_diagnosis"]:
            return done(base, reason + f"; diagnosis needs {ev['min_labeled_for_diagnosis']} labeled opportunities", base)
        if ctx.get("pause"):
            pz = ctx["pause"]
            need = f"{pz['observations_still_needed']} more labeled observations or " if pz.get("observations_still_needed") else ""
            return done(base, reason + f"; research paused ({pz['reason_class']}): {pz['reason']}. Reconsidered after {need}{pz['days_remaining']:.0f} days "
                        f"or a comparable change in market condition", base, paused=True, pause=pz)
        if ctx.get("failed_cycles", 0) >= ev["max_failed_cycles_before_pause"] or \
                ctx.get("total_cycles", 0) >= proto["candidate_budget"]["max_cycles_per_parent"]:
            return done(base, reason + "; rehabilitation paused after repeated unsuccessful cycles", base, paused=True)
        if ctx.get("cooling_until_ms") and now_ms < ctx["cooling_until_ms"]:
            return done(base, reason + f"; cooling down for {(ctx['cooling_until_ms'] - now_ms) / DAY:.1f} more days", base,
                        cooling_until_ms=ctx["cooling_until_ms"])
        if not ctx.get("strategies"):
            return done(base, reason + "; no approved improvement strategy is supported for this model", base)
        return done(REHABILITATION_ELIGIBLE, reason, base)

    if n < ev["min_labeled"]:
        if rejected:
            reason = f"existing engine rejected this model ({','.join(stream.decision['flags'])}); preserved as REJECTED"
            if ctx.get("replay_available"):
                return gate(REJECTED, reason + f"; only {n} forward labels, so diagnosis uses verified historical replay", "HISTORICAL_REPLAY")
            return done(REJECTED, reason + f"; only {n} labeled forward opportunities and historical replay is not verified", REJECTED,
                        evidence_short=True)
        return done(INSUFFICIENT_EVIDENCE, f"{n} labeled opportunities; at least {ev['min_labeled']} are needed to classify")

    blocks = chunk(gains, ev["block_opportunities"])
    overall = mean(gains)
    ci = block_bootstrap(blocks, flat_mean, proto["diagnosis"]["bootstrap_resamples"], f"elig:{stream.model_id}:{stream.version}:{n}",
                         proto["diagnosis"]["confidence"])
    recent = gains[-ev["recent_opportunities"]:]
    recent_gain = mean(recent)
    evidence.update(skill_vs_baseline=overall, skill_ci=ci, recent_skill=recent_gain, recent_n=len(recent), blocks=len(blocks))

    margin = proto["margin"]
    significantly_worse = ci is not None and ci[1] < 0 and overall < -margin
    existing_bad = bool(stream.existing_verdict and (stream.existing_verdict.get("verdict") == "Deteriorating"))
    if rejected:
        base, reason = REJECTED, f"existing engine rejected this model ({','.join(stream.decision['flags'])}); preserved as REJECTED"
    elif significantly_worse or existing_bad:
        base = UNDERPERFORMING
        reason = (f"Brier is {-overall:.4f} worse than the training-frequency baseline (95% interval "
                  f"{ci[0]:.4f}..{ci[1]:.4f})" if significantly_worse else "independent evaluator reports Deteriorating")
    elif len(recent) >= ev["recent_opportunities"] // 2 and recent_gain < 0 and recent_gain < overall - ev["decline_margin"]:
        base, reason = DECLINING, f"recent {len(recent)} opportunities are {overall - recent_gain:.4f} worse than the long-run skill"
    else:
        base, reason = HEALTHY, "no statistically supported weakness relative to the training-frequency baseline"

    if ctx.get("open_cycle"):
        return done(REHABILITATION_IN_PROGRESS, "a rehabilitation cycle is open for this model", base)
    if base in (UNDERPERFORMING, REJECTED):
        return gate(base, reason, "FORWARD")
    return done(base, reason, base)
