"""Historical screening of one candidate. Historical results are research evidence only; they are never recorded as prospective."""
from backtesting import splits
from candidates import library
from configuration import ML_TRAIN
from diagnostics.regimes import tag
from evaluation import pairs
from validation import walk_forward as wf


def _rows(spec, fitted, opps):
    out = []
    for o in opps:
        q, ab = library.predict(spec, fitted, o)
        out.append(wf._row(o, q, ab))
    return out


def screen_posthoc(db, stream, spec, proto, cycle_id, now, seed):
    """Fit parameters on the training segment only; judge on later development/selection segments; walk-forward on the series."""
    h = proto["historical"]
    opps = tag(stream.labeled, asset=stream.asset)
    seg = splits.split(opps, h["fractions"], h["purge_slots"], h["embargo_slots"])
    if len(seg["train"]) < 100 or len(seg["selection"]) < h["min_selection"]:
        return dict(status="INSUFFICIENT_DATA", passed=None,
                    reasons=[f"train {len(seg['train'])} / selection {len(seg['selection'])} labeled opportunities; "
                             f"selection needs {h['min_selection']}"])
    try:
        fitted = library.fit(spec, seg["train"])
    except library.CandidateError as err:
        return dict(status="FIT_FAILED", passed=False, reasons=[str(err)])
    summaries = {}
    for name in ("development", "selection"):
        if seg[name]:
            summaries[name] = pairs.summarize(_rows(spec, fitted, seg[name]), proto, f"{seed}:{name}", block_n=21)
    for name in ("development", "selection"):
        if seg[name]:
            splits.record_exposure(db, now, stream.model_id, seg[name][0].slot, seg[name][-1].slot, "selection", cycle_id)
    ok, blockers = (False, [])
    if seg["holdout"]:
        ok, blockers = splits.holdout_available(db, stream.model_id, seg["holdout"][0].slot, seg["holdout"][-1].slot, cycle_id)
    holdout = dict(available=False, reason="the monitoring period that triggered this cycle already exposed every labeled "
                                           "opportunity; independent evidence must come from prospective shadow testing",
                   blockers=blockers)
    if ok and len(seg["holdout"]) >= h["min_holdout"]:
        holdout = dict(available=True, **pairs.summarize(_rows(spec, fitted, seg["holdout"]), proto, seed + ":holdout", block_n=21))
        splits.record_exposure(db, now, stream.model_id, seg["holdout"][0].slot, seg["holdout"][-1].slot, "holdout", cycle_id)
    sel = summaries["selection"]
    reasons = []
    if sel["gain"] < h["min_screen_gain"]:
        reasons.append(f"selection-period paired Brier gain {sel['gain']:+.5f} is below {h['min_screen_gain']}")
    if not sel["interval"] or sel["interval"][0] <= 0:
        reasons.append("selection-period gain interval does not exclude zero")
    if sel["coverage"] < proto["shadow"]["min_coverage"]:
        reasons.append(f"coverage {sel['coverage']:.2f} below {proto['shadow']['min_coverage']}")
    reasons += ["protected metric worsened: " + x for x in pairs.protected_failures(sel, proto)]
    if holdout.get("available") and holdout["gain"] < 0:
        reasons.append(f"independent historical holdout deteriorated ({holdout['gain']:+.5f})")
    final = library.fit(spec, [o for o in opps if o.slot + h["purge_slots"] + h["embargo_slots"] <= opps[-1].slot])
    return dict(status="COMPLETED", passed=not reasons, reasons=reasons, periods=summaries, holdout=holdout,
                fractions=h["fractions"], final_fitted=final,
                segments={k: dict(n=len(v), first=v[0].slot if v else None, last=v[-1].slot if v else None) for k, v in seg.items()})


def screen_refit(db, stream, spec, source, proto, cycle_id, now, seed, cut_slot):
    """Rolling-origin comparison against the production-configured fit, strictly before the monitored period."""
    h = proto["historical"]
    key = stream.key
    samples = source.samples(stream.asset, cut_slot)
    region_end = stream.opps[0].slot if stream.opps else cut_slot
    folds, hold, reason = wf.refit_folds(spec, key, samples, proto, region_end)
    if folds is None:
        return dict(status="INSUFFICIENT_DATA", passed=None, reasons=[reason])
    pooled = pairs.summarize([r for f in folds for r in f["rows"]], proto, seed + ":dev", block_n=21)
    for f in folds:
        splits.record_exposure(db, now, stream.model_id, f["first_slot"], f["last_slot"], "selection", cycle_id)
    ok, blockers = splits.holdout_available(db, stream.model_id, hold["first_slot"], hold["last_slot"], cycle_id)
    holdout = dict(available=False, reason="the final historical block was already exposed by an earlier cycle", blockers=blockers)
    if ok:
        holdout = dict(available=True, **pairs.summarize(hold["rows"], proto, seed + ":holdout", block_n=21))
        splits.record_exposure(db, now, stream.model_id, hold["first_slot"], hold["last_slot"], "holdout", cycle_id)
    reasons = []
    if pooled["gain"] < h["min_screen_gain"]:
        reasons.append(f"pooled paired Brier gain {pooled['gain']:+.5f} is below {h['min_screen_gain']}")
    if not pooled["interval"] or pooled["interval"][0] <= 0:
        reasons.append("pooled gain interval does not exclude zero")
    reasons += ["protected metric worsened: " + x for x in pairs.protected_failures(pooled, proto)]
    if holdout.get("available") and holdout["gain"] < 0:
        reasons.append(f"independent historical holdout deteriorated ({holdout['gain']:+.5f})")
    final = library.fit(spec, None, rows=samples[-ML_TRAIN:], key=key)
    return dict(status="COMPLETED", passed=not reasons, reasons=reasons, periods={"development": pooled}, holdout=holdout,
                final_fitted=final, segments={"historical_region_end_slot": region_end, "samples": len(samples)})
