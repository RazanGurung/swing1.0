"""The promotion gate. A list of named requirements, every one re-evaluated from records immediately before an authorisation is issued. The controller never produces evidence and then certifies it:
the verdict it consumes is the independent evaluator's stored comparison, and nothing here can lower a number the protocol or Fusion already requires."""
from . import bundles as BUN


def req(name, ok, detail):
    return dict(requirement=name, passed=bool(ok), detail=detail)


def evaluate(protocol, *, candidate, fusion_state, report, bundle, finding_permission, mode_allows, pending_requests, cooldown_until_ms, attempts, now_ms, protocol_sha_ok, receiver_ok, integrity):
    """Returns (eligible, [requirement results]). `report` is the evaluator's latest candidate-vs-champion comparison or None."""
    pr = protocol["promotion"]
    r = []
    pol = fusion_state["policies"].get(candidate["policy_id"]) if candidate else None
    r.append(req("CANDIDATE_IDENTITY", bool(candidate and pol and candidate["status"] in ("ACTIVE", "PROMOTION_ELIGIBLE")), "the candidate exists in Fusion with a stored policy and is still running or awaiting authorisation"))
    try:
        parent = fusion_state["policies"][candidate["parent_policy"]]["params"]
        BUN.validate(protocol, bundle, parent, pol["params"])
        r.append(req("FROZEN_BUNDLE", True, "the bundle matches the stored parameters, stays inside the predeclared bounds and the 20x ceiling"))
    except (BUN.BundleError, KeyError, TypeError) as e:
        r.append(req("FROZEN_BUNDLE", False, f"bundle check failed: {e}"))
    r.append(req("PROTOCOL_FROZEN", protocol_sha_ok, "the promotion protocol is the frozen file recorded on first run"))
    r.append(req("RECEIVER_AVAILABLE", receiver_ok, "Fusion's policy receiver exists in its database"))
    r.append(req("MODE_PERMITS_AUTHORISATION", mode_allows, "the controller mode allows authorisation"))
    r.append(req("INDEPENDENT_VERDICT_PRESENT", report is not None, "the independent evaluator has a stored comparison of this challenger against the current champion"))
    body = (report or {}).get("body", {})
    r.append(req("INDEPENDENT_CONCLUSION", (report or {}).get("conclusion") == pr["required_conclusion"], f"conclusion is {(report or {}).get('conclusion')!r}, {pr['required_conclusion']} required"))
    r.append(req("MIN_MATCHED", (body.get("matched") or 0) >= pr["min_matched"], f"{body.get('matched') or 0} matched opportunities, at least {pr['min_matched']} required"))
    r.append(req("MIN_PROSPECTIVE_WEEKS", (body.get("prospective_weeks") or 0) >= pr["min_prospective_weeks"], f"{body.get('prospective_weeks') or 0} prospective weeks, at least {pr['min_prospective_weeks']} required"))
    iv = body.get("interval") or [None, None]
    r.append(req("POSITIVE_NET_IMPROVEMENT", isinstance(iv[0], (int, float)) and iv[0] > 0 and (body.get("mean_difference") or 0) > 0, f"net difference {body.get('mean_difference')}, confidence interval {iv}"))
    r.append(req("EVIDENCE_PERMITS_PROMOTION", finding_permission == "YES", f"evidence screen permission for paper promotion is {finding_permission}"))
    r.append(req("CHAMPION_UNCHANGED", bool(report) and report.get("versus") == fusion_state["primary"], "the comparison was made against the champion that is active now (a stale comparison cannot promote)"))
    r.append(req("NO_CONFLICTING_PROMOTION", not pending_requests, "no other authorisation for this scope is outstanding"))
    r.append(req("NOT_IN_COOLDOWN", now_ms >= (cooldown_until_ms or 0), "the post-rollback cooldown has elapsed"))
    r.append(req("RETRY_BUDGET", attempts < pr["max_attempts_per_mutation_family"] + 1, f"{attempts} earlier attempts in this mutation family"))
    r.append(req("LEVERAGE_CEILING", pol is not None and pol["params"].get("fixed_leverage") == (fusion_state["policies"].get(candidate["parent_policy"], {}).get("params", {}).get("fixed_leverage") if candidate else None), "fixed_leverage is untouched; the 20x ceiling is enforced independently"))
    r.extend(integrity or [dict(requirement="EVIDENCE_INTEGRITY_CLEAR", passed=False, detail="evidence integrity was not assessed")])   # mandatory: no integrity assessment is a failed requirement
    return all(x["passed"] for x in r), r
