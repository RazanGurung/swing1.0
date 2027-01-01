"""JEV-owned, persistent, evolving skills.

A skill is a declarative statement JEV discovered about ITS OWN decisions: "when these decision-time conditions hold, the realised return on committed margin has been reliably lower
(CAUTION) or higher (STRENGTH) than for comparable decisions". It is data, not code: a closed vocabulary of decision-time features, a fixed measure and nothing else. No model, prompt or
generated program can add to it; a reasoning model may suggest a hypothesis, but a skill exists only if the numbers earn it. Skills are independent of every model: replacing,
removing or disabling a reasoning model changes nothing in this file's tables.

Lifecycle (append-only; a skill's state is its last event):
  PROPOSED -> VALIDATED_SHADOW | REJECTED | INSUFFICIENT_EVIDENCE;  VALIDATED_SHADOW -> SUSPENDED | SUPERSEDED (by a validated refinement) | RETIRED.
Discovery uses an OLDER window; validation uses the NEXT matching observations only, once, at a size fixed in advance (no peeking, no optional stopping), after an embargo that keeps
neighbouring overlapping trades out of both. A rejected specification is remembered by digest and never proposed again. VALIDATED_SHADOW is the end of what this module can grant:
a skill only annotates decisions (recorded BEFORE the outcome, for prospective accounting) and never changes one; letting a skill influence trading requires the existing promotion
protocol, which this build neither implements nor bypasses.

Counting: the unit is one opportunity (asset, slot) in the PRIMARY portfolio. Frozen and ablation portfolios decide the same opportunities and are never counted as replication."""
import json
import math
import random

import brain_reflection as BR
from reasoning_models import canonical, sha

SKILL_SCHEMA = "brain-skill-v1"
FEATURES = ("asset", "regime", "side", "leverage_band", "families", "uncertainty", "reason")
POPULATIONS = ("EXECUTED", "ABSTAINED")
ABSTAINED_KINDS = ("REJECTED_PROFITABLE", "AVOIDED_LOSS", "REJECTED_NEUTRAL")
MEASURE = "return_on_margin"
B_MS = 4 * 3600 * 1000
PROTOCOL = dict(min_dev_n=20, min_rest_n=20, min_val_n=30, max_conditions=2, alpha=0.05, min_effect=0.05, resamples=600, block=3, confidence=0.95, embargo_ms=2 * B_MS,
                monitor_n=30, reversal_alpha=0.05, max_candidates_tested=400, max_proposals_per_run=3)
STATES = ("PROPOSED", "VALIDATED_SHADOW", "REJECTED", "INSUFFICIENT_EVIDENCE", "SUSPENDED", "RETIRED", "SUPERSEDED")


# ---- specification ----------------------------------------------------------------------------------------------------------------------------------------
class SkillError(ValueError):
    pass


def make_spec(kind, when, within=None, population="EXECUTED"):
    if kind not in ("CAUTION", "STRENGTH") or population not in POPULATIONS:
        raise SkillError("kind must be CAUTION or STRENGTH and population EXECUTED or ABSTAINED")
    for name, d in (("when", when), ("within", within or {})):
        if not isinstance(d, dict) or (name == "when" and not d):
            raise SkillError(f"{name} must be a non-empty mapping" if name == "when" else "within must be a mapping")
        for k, v in d.items():
            if k not in FEATURES or not isinstance(v, (str, int)) or isinstance(v, bool):
                raise SkillError(f"{k!r} is not an allowed decision-time feature")
    cond = " and ".join(f"{k}={v}" for k, v in sorted(when.items())) + ("" if not within else " (among decisions with " + " and ".join(f"{k}={v}" for k, v in sorted(within.items())) + ")")
    if population == "EXECUTED":
        stmt = ("realised return on margin has been lower than comparable decisions when " if kind == "CAUTION" else "realised return on margin has been higher than comparable decisions when ") + cond
    else:
        stmt = ("rejected opportunities were reliably LESS profitable at 1x than comparable rejections (abstention justified) when " if kind == "CAUTION"
                else "rejected opportunities were reliably MORE profitable at 1x than comparable rejections (missed edge) when ") + cond
    return dict(schema=SKILL_SCHEMA, kind=kind, population=population, when=dict(sorted(when.items())), within=dict(sorted((within or {}).items())), measure=MEASURE, statement=stmt, advisory_only=True)


def spec_digest(spec):
    body = dict(kind=spec["kind"], when=spec["when"], within=spec["within"], measure=spec["measure"])
    if spec.get("population", "EXECUTED") != "EXECUTED":
        body["population"] = spec["population"]                       # executed-population digests are unchanged, so existing skills keep their identity
    return sha(body)


def matches(spec_when, feats):
    return all(feats.get(k) == v for k, v in spec_when.items())


# ---- observations -------------------------------------------------------------------------------------------------------------------------------------------------
def observations(db, portfolio_id, *, version=BR.VERSION, after_ms=None, until_ms=None, population="EXECUTED"):
    """One row per resolved, evidence-confirmed decision of the requested population in the primary portfolio: decision-time features and the measured return. EXECUTED: realised return on margin of
    executed trades. ABSTAINED: the 1x return on margin the rejected opportunity would have earned, from a counterfactual that passed the same evidence gate; it needs no executed trade at all.
    The two populations never mix. Unconfirmed evidence is excluded (it can neither create nor support a skill). Deduplicated on (asset, slot)."""
    kinds = ("PROFITABLE_TRADE", "LOSING_TRADE", "BREAKEVEN_TRADE") if population == "EXECUTED" else ABSTAINED_KINDS
    key_y = "return_on_margin" if population == "EXECUTED" else "alternative_return_on_margin"
    q = ",".join("?" for _ in kinds)
    out, seen = [], set()
    for r in db.execute(f"""SELECT d.decision_id,d.asset,d.slot,d.target_ms,f.measures,f.evidence_confirmed FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id
                           WHERE d.portfolio_id=? AND f.version=? AND f.kind IN ({q}) ORDER BY d.target_ms, d.decision_id""", (portfolio_id, version, *kinds)):
        if not r["evidence_confirmed"] or (after_ms is not None and r["target_ms"] <= after_ms) or (until_ms is not None and r["target_ms"] > until_ms):
            continue
        key = (r["asset"], r["slot"])
        if key in seen:
            continue
        m = json.loads(r["measures"])
        y = m.get(key_y)
        if y is None or not math.isfinite(y):
            continue
        seen.add(key)
        out.append(dict(decision_id=r["decision_id"], target_ms=r["target_ms"], features=m["features"], y=y))
    return out


# ---- statistics (dependency-free, deterministic) ----------------------------------------------------------------------------------------------------------------
def _mean(x):
    return sum(x) / len(x)


def _var(x):
    m = _mean(x)
    return sum((v - m) ** 2 for v in x) / (len(x) - 1)


def welch_p(a, b):
    """Two-sided p for a difference in means (normal approximation; used only to screen, and every finalist must also pass the bootstrap interval)."""
    va, vb = _var(a) / len(a), _var(b) / len(b)
    se = math.sqrt(va + vb)
    if se == 0:
        return 1.0 if _mean(a) == _mean(b) else 0.0
    z = (_mean(a) - _mean(b)) / se
    return math.erfc(abs(z) / math.sqrt(2))


def holm(ps):
    idx = sorted(range(len(ps)), key=lambda i: ps[i])
    out, run = [None] * len(ps), 0.0
    for rank, i in enumerate(idx):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = run
    return out


def boot_diff(a, b, seed, resamples, block, confidence):
    """Moving-block bootstrap of mean(a) - mean(b), each group resampled separately and in time order (adjacent opportunities share market paths). Returns (low, high). Block sums come from
    prefix sums, so a resample costs one random draw per block."""
    rnd = random.Random(int(sha(str(seed))[:12], 16))
    rand = rnd.random

    def prep(x):
        cs = [0.0]
        for v in x:
            cs.append(cs[-1] + v)
        n = len(x)
        k = max(1, min(block, n))
        return cs, n, k, n - k + 1, -(-n // k)

    pa, pb = prep(a), prep(b)

    def one(pr):
        cs, n, k, starts, nb = pr
        tot = 0.0
        for _ in range(nb):
            st = int(rand() * starts)
            tot += cs[st + k] - cs[st]
        return tot / (nb * k)
    d = sorted(one(pa) - one(pb) for _ in range(resamples))
    t = (1 - confidence) / 2
    return d[int(t * (resamples - 1))], d[int((1 - t) * (resamples - 1))]


def _split(obs, spec):
    pop = [o for o in obs if matches(spec["within"], o["features"])]
    m = [o["y"] for o in pop if matches(spec["when"], o["features"])]
    r = [o["y"] for o in pop if not matches(spec["when"], o["features"])]
    return m, r


# ---- state ------------------------------------------------------------------------------------------------------------------------------------------------
def state_of(db, skill_id, version):
    r = db.execute("SELECT state FROM brain_skill_events WHERE skill_id=? AND version=? ORDER BY event_id DESC LIMIT 1", (skill_id, version)).fetchone()
    return r["state"] if r else None


def _event(db, skill_id, version, state, evidence, now):
    if state not in STATES:
        raise SkillError(state)
    db.execute("INSERT INTO brain_skill_events(skill_id,version,state,evidence,at_ms) VALUES(?,?,?,?,?)", (skill_id, version, state, canonical(evidence), int(now)))


def get_spec(db, skill_id, version):
    r = db.execute("SELECT spec FROM brain_skill_versions WHERE skill_id=? AND version=?", (skill_id, version)).fetchone()
    return json.loads(r["spec"]) if r else None


def known_digest(db, spec):
    """(skill_id, version, state) if this exact specification was ever proposed, else None. A rejected specification therefore is never proposed twice."""
    r = db.execute("SELECT skill_id,version FROM brain_skill_versions WHERE spec_digest=?", (spec_digest(spec),)).fetchone()
    return None if r is None else (r["skill_id"], r["version"], state_of(db, r["skill_id"], r["version"]))


def propose(db, spec, origin, now, evidence, *, parent=None):
    """Register a specification. Returns (skill_id, version) or None when the identical specification already exists (remembered, whatever became of it)."""
    if known_digest(db, spec):
        return None
    if parent is None:
        sid, ver = "SK-" + spec_digest(spec)[:12], 1
        db.execute("INSERT INTO brain_skills VALUES(?,?,?,?)", (sid, spec["kind"], origin, int(now)))
    else:
        sid = parent[0]
        ver = db.execute("SELECT max(version)+1 FROM brain_skill_versions WHERE skill_id=?", (sid,)).fetchone()[0]
    db.execute("INSERT INTO brain_skill_versions VALUES(?,?,?,?,?,?,?)", (sid, ver, canonical(spec), spec_digest(spec), None if parent is None else parent[1], origin, int(now)))
    _event(db, sid, ver, "PROPOSED", evidence, now)
    return sid, ver


def _live_specs(db, population="EXECUTED"):
    """Specifications currently proposed, awaiting evidence, or validated: what the system already believes. New discoveries are judged on what these do not explain."""
    out = []
    for r in db.execute("SELECT skill_id,version,spec FROM brain_skill_versions"):
        if state_of(db, r["skill_id"], r["version"]) in ("PROPOSED", "INSUFFICIENT_EVIDENCE", "VALIDATED_SHADOW"):
            sp = json.loads(r["spec"])
            if sp.get("population", "EXECUTED") == population:
                out.append(sp)
    return out


# ---- discovery --------------------------------------------------------------------------------------------------------------------------------------------------
def _candidates(obs, within, P):
    """Every conjunction of up to max_conditions feature=value pairs with enough support on BOTH sides, inside the `within` population."""
    pop = [o for o in obs if matches(within, o["features"])]
    pairs = {}
    for o in pop:
        for k in FEATURES:
            v = o["features"].get(k)
            if v is not None and k not in within:
                pairs.setdefault((k, v), 0)
                pairs[(k, v)] += 1
    singles = sorted(p for p, n in pairs.items() if n >= P["min_dev_n"])
    cands = [dict([p]) for p in singles]
    if P["max_conditions"] >= 2:
        for i, a in enumerate(singles):
            for b in singles[i + 1:]:
                if a[0] != b[0]:
                    cands.append(dict([a, b]))
    out = []
    for w in cands:
        n = sum(1 for o in pop if matches(w, o["features"]))
        if n >= P["min_dev_n"] and len(pop) - n >= P["min_rest_n"]:
            out.append(w)
    return out[: P["max_candidates_tested"]], len(pop)


def discover(db, portfolio_id, now, dev_cutoff_ms, *, protocol=None, version=BR.VERSION, within=None, parent=None, population="EXECUTED"):
    """Mine the discovery window [.., dev_cutoff] for decision-time conditions whose realised return differs reliably from comparable decisions. Every candidate tested counts toward the
    Holm correction, so searching more makes passing harder. Survivors must also have a bootstrap interval that excludes zero and an effect of at least `min_effect` of margin.
    Returns the proposals written. Nothing is told to the miner: it does not know which features matter, or whether any do."""
    P = dict(PROTOCOL, **(protocol or {}))
    within = dict(within or {})
    obs = observations(db, portfolio_id, version=version, until_ms=dev_cutoff_ms, population=population)
    cands, popn = _candidates(obs, within, P)
    rows = []
    for w in cands:
        spec = dict(when=w, within=within)
        m, r = _split(obs, dict(spec))
        if len(m) < P["min_dev_n"] or len(r) < P["min_rest_n"]:
            continue
        rows.append((w, m, r, welch_p(m, r), _mean(m) - _mean(r)))
    if not rows:
        return dict(tested=0, proposed=[], observations=len(obs))
    adj = holm([x[3] for x in rows])
    finalists = []
    for (w, m, r, p, eff), pa in zip(rows, adj):
        if pa > P["alpha"] or abs(eff) < P["min_effect"]:
            continue
        lo, hi = boot_diff(m, r, sha(canonical(w) + str(dev_cutoff_ms)), P["resamples"], P["block"], P["confidence"])
        if (lo > 0 and eff > 0) or (hi < 0 and eff < 0):
            finalists.append((abs(eff), w, m, r, p, pa, eff, lo, hi))
    finalists.sort(key=lambda t: (-t[0], canonical(t[1])))
    made = []
    taken = [dict(sp["within"], **sp["when"]) for sp in _live_specs(db, population)]          # decisions an existing skill already explains
    for _a, w, m, r, p, pa, eff, lo, hi in finalists:
        if len(made) >= P["max_proposals_per_run"]:
            break
        # conditional check: the pattern must still hold on decisions that no accepted or existing skill already explains. A diluted slice of a stronger skill fails here.
        rest_pool = [o for o in obs if not any(matches(t, o["features"]) for t in taken)]
        cm = [o["y"] for o in rest_pool if matches(w, o["features"]) and matches(within, o["features"])]
        cr = [o["y"] for o in rest_pool if not matches(w, o["features"]) and matches(within, o["features"])]
        if len(cm) < P["min_dev_n"] or len(cr) < P["min_rest_n"]:
            continue
        ceff = _mean(cm) - _mean(cr)
        clo, chi = boot_diff(cm, cr, sha(canonical(w) + "conditional" + str(dev_cutoff_ms)), P["resamples"], P["block"], P["confidence"])
        if (ceff < 0) != (eff < 0) or abs(ceff) < P["min_effect"] or not ((clo > 0) if ceff > 0 else (chi < 0)) or welch_p(cm, cr) > P["alpha"]:
            continue
        kind = "CAUTION" if eff < 0 else "STRENGTH"
        spec = make_spec(kind, w, within, population)
        ev = dict(window="DISCOVERY", population=population, dev_cutoff_ms=dev_cutoff_ms, n_match=len(m), n_rest=len(r), mean_match=round(_mean(m), 6), mean_rest=round(_mean(r), 6), effect=round(eff, 6),
                  ci=[round(lo, 6), round(hi, 6)], p_screen=p, p_holm=pa, candidates_tested=len(rows), conditional=dict(n_match=len(cm), n_rest=len(cr), effect=round(ceff, 6), ci=[round(clo, 6), round(chi, 6)]),
                  protocol=P, observations_used=len(obs))
        got = propose(db, spec, "AUTONOMOUS_MINING", now, ev, parent=parent)
        if got:
            made.append(dict(skill_id=got[0], version=got[1], spec=spec, evidence=ev))
            taken.append(dict(within, **w))
    return dict(tested=len(rows), proposed=made, observations=len(obs))


# ---- validation (once, on later data, at a fixed size) ---------------------------------------------------------------------------------------------------------
def validate(db, portfolio_id, now, *, protocol=None, version=BR.VERSION):
    """Validate every PROPOSED version on observations AFTER its discovery cutoff plus the embargo. The first `min_val_n` matching observations in time order are used, together with the
    comparison group up to the time of the last of them; the verdict is final. With fewer, the version is marked INSUFFICIENT_EVIDENCE (once) and re-examined as data accrues; there is no
    verdict before the pre-set size is reached, so there is no peeking. The p-threshold is corrected for the number of versions validated together."""
    P = dict(PROTOCOL, **(protocol or {}))
    pend = []
    for r in db.execute("SELECT skill_id,version FROM brain_skill_versions ORDER BY skill_id,version"):
        st = state_of(db, r["skill_id"], r["version"])
        if st in ("PROPOSED", "INSUFFICIENT_EVIDENCE"):
            pend.append((r["skill_id"], r["version"], st))
    verdicts = []
    k = max(1, len(pend))
    for sid, ver, st in pend:
        spec = get_spec(db, sid, ver)
        prop = json.loads(db.execute("SELECT evidence FROM brain_skill_events WHERE skill_id=? AND version=? AND state='PROPOSED' ORDER BY event_id LIMIT 1", (sid, ver)).fetchone()[0])
        cut = prop["dev_cutoff_ms"] + P["embargo_ms"]
        obs = observations(db, portfolio_id, version=version, after_ms=cut, population=spec.get("population", "EXECUTED"))
        pop = [o for o in obs if matches(spec["within"], o["features"])]
        hits = [o for o in pop if matches(spec["when"], o["features"])]
        if len(hits) < P["min_val_n"]:
            if st == "PROPOSED":
                _event(db, sid, ver, "INSUFFICIENT_EVIDENCE", dict(window="VALIDATION", matching_so_far=len(hits), needed=P["min_val_n"], validation_starts_after_ms=cut), now)
            verdicts.append((sid, ver, "INSUFFICIENT_EVIDENCE"))
            continue
        end = hits[P["min_val_n"] - 1]["target_ms"]
        m = [o["y"] for o in hits[: P["min_val_n"]]]
        rest = [o["y"] for o in pop if o["target_ms"] <= end and not matches(spec["when"], o["features"])]
        if len(rest) < P["min_rest_n"]:
            if st == "PROPOSED":
                _event(db, sid, ver, "INSUFFICIENT_EVIDENCE", dict(window="VALIDATION", matching=len(m), comparison_so_far=len(rest), needed_comparison=P["min_rest_n"]), now)
            verdicts.append((sid, ver, "INSUFFICIENT_EVIDENCE"))
            continue
        eff = _mean(m) - _mean(rest)
        p_two = welch_p(m, rest)
        p_one = p_two / 2 if (eff < 0) == (spec["kind"] == "CAUTION") else 1 - p_two / 2
        lo, hi = boot_diff(m, rest, sha(sid + str(ver) + "validation"), P["resamples"], P["block"], P["confidence"])
        same_sign = (eff < 0) == (spec["kind"] == "CAUTION") and eff != 0
        ci_ok = (hi < 0) if spec["kind"] == "CAUTION" else (lo > 0)
        ok = same_sign and p_one <= P["alpha"] / k and ci_ok
        ev = dict(window="VALIDATION", validation_starts_after_ms=cut, validation_end_ms=end, n_match=len(m), n_rest=len(rest), mean_match=round(_mean(m), 6), mean_rest=round(_mean(rest), 6),
                  effect=round(eff, 6), ci=[round(lo, 6), round(hi, 6)], p_one_sided=p_one, alpha_corrected=P["alpha"] / k, versions_validated_together=k, same_sign=same_sign, ci_excludes_zero_in_direction=ci_ok)
        state = "VALIDATED_SHADOW" if ok else "REJECTED"
        _event(db, sid, ver, state, ev, now)
        verdicts.append((sid, ver, state))
        if ok:
            parent_v = db.execute("SELECT parent_version FROM brain_skill_versions WHERE skill_id=? AND version=?", (sid, ver)).fetchone()[0]
            if parent_v is not None and state_of(db, sid, parent_v) == "VALIDATED_SHADOW":
                _event(db, sid, parent_v, "SUPERSEDED", dict(by_version=ver, reason="a more specific refinement passed independent validation"), now)
    return verdicts


# ---- evolution ------------------------------------------------------------------------------------------------------------------------------------------
def refine(db, portfolio_id, now, dev_cutoff_ms, *, protocol=None, version=BR.VERSION):
    """Try to make each validated skill more specific: inside the population where it holds, search for one further condition under which the effect is distinctly larger. A child is a
    new VERSION of the same skill (lineage kept) and is validated, on later data, against the rest of the parent's own population, so it must beat what the parent already captured. The
    parent stays active until the child validates; a failed child is rejected and remembered (its digest is never proposed again) and the parent is untouched. Depth is capped."""
    P = dict(PROTOCOL, **(protocol or {}))
    P["max_conditions"] = 1
    out = []
    for r in db.execute("SELECT skill_id,version FROM brain_skill_versions ORDER BY skill_id,version").fetchall():
        if state_of(db, r["skill_id"], r["version"]) != "VALIDATED_SHADOW":
            continue
        spec = get_spec(db, r["skill_id"], r["version"])
        if len(spec["within"]) + len(spec["when"]) >= 3:
            continue
        pop = dict(spec["within"], **spec["when"])
        obs = [o for o in observations(db, portfolio_id, version=version, until_ms=dev_cutoff_ms, population=spec.get("population", "EXECUTED")) if matches(pop, o["features"])]
        out.extend(discover_inside(db, obs, spec, pop, now, dev_cutoff_ms, P, (r["skill_id"], r["version"])))
    return out


def discover_inside(db, obs, parent_spec, population, now, dev_cutoff_ms, P, parent):
    out = []
    cands, _ = _candidates(obs, {}, P)
    rows = []
    for w in cands:
        if any(k in population for k in w):
            continue
        m = [o["y"] for o in obs if matches(w, o["features"])]
        r = [o["y"] for o in obs if not matches(w, o["features"])]
        if len(m) >= P["min_dev_n"] and len(r) >= P["min_rest_n"]:
            rows.append((w, m, r, welch_p(m, r), _mean(m) - _mean(r)))
    if not rows:
        return out
    adj = holm([x[3] for x in rows])
    best = []
    for (w, m, r, p, eff), pa in zip(rows, adj):
        grows = (eff < 0) == (parent_spec["kind"] == "CAUTION")          # a refinement must deepen the parent's own effect, not reverse it
        if pa <= P["alpha"] and abs(eff) >= P["min_effect"] and grows:
            lo, hi = boot_diff(m, r, sha(canonical(w) + "refine" + str(dev_cutoff_ms)), P["resamples"], P["block"], P["confidence"])
            if (lo > 0 and eff > 0) or (hi < 0 and eff < 0):
                best.append((abs(eff), w, m, r, eff, lo, hi, p, pa))
    best.sort(key=lambda t: (-t[0], canonical(t[1])))
    for _a, w, m, r, eff, lo, hi, p, pa in best[:1]:
        child = make_spec(parent_spec["kind"], w, population, parent_spec.get("population", "EXECUTED"))
        ev = dict(window="DISCOVERY", dev_cutoff_ms=dev_cutoff_ms, n_match=len(m), n_rest=len(r), mean_match=round(_mean(m), 6), mean_rest=round(_mean(r), 6), effect=round(eff, 6),
                  ci=[round(lo, 6), round(hi, 6)], p_screen=p, p_holm=pa, candidates_tested=len(rows), refines=dict(skill_id=parent[0], version=parent[1]), protocol=P)
        got = propose(db, child, "AUTONOMOUS_REFINEMENT", now, ev, parent=parent)
        if got:
            out.append(dict(skill_id=got[0], version=got[1], spec=child, evidence=ev))
    return out


# ---- monitoring -------------------------------------------------------------------------------------------------------------------------------------------
def monitor(db, portfolio_id, now, *, protocol=None, version=BR.VERSION):
    """Re-check validated skills on observations AFTER their validation window, once `monitor_n` matching ones exist. A skill is SUSPENDED (history kept) when the later evidence either
    REVERSES the validated direction significantly, or DECAYS: the whole confidence interval of the later effect sits on the weak side of half the validated effect, i.e. the data now
    contradict the claim that the effect is still at least half as large. A skill is never suspended on a small sample, and stable skills are left alone."""
    P = dict(PROTOCOL, **(protocol or {}))
    out = []
    for r in db.execute("SELECT skill_id,version FROM brain_skill_versions ORDER BY skill_id,version").fetchall():
        if state_of(db, r["skill_id"], r["version"]) != "VALIDATED_SHADOW":
            continue
        spec = get_spec(db, r["skill_id"], r["version"])
        ev = json.loads(db.execute("SELECT evidence FROM brain_skill_events WHERE skill_id=? AND version=? AND state='VALIDATED_SHADOW' ORDER BY event_id LIMIT 1", (r["skill_id"], r["version"])).fetchone()[0])
        obs = observations(db, portfolio_id, version=version, after_ms=ev["validation_end_ms"] + P["embargo_ms"], population=spec.get("population", "EXECUTED"))
        m, rest = _split(obs, spec)
        if len(m) < P["monitor_n"] or len(rest) < P["min_rest_n"]:
            continue
        eff = _mean(m) - _mean(rest)
        lo, hi = boot_diff(m, rest, sha(r["skill_id"] + str(r["version"]) + "monitor" + str(len(m))), P["resamples"], P["block"], P["confidence"])
        caution = spec["kind"] == "CAUTION"
        half = ev["effect"] / 2
        reversed_ = ((eff > 0) if caution else (eff < 0)) and welch_p(m, rest) / 2 <= P["reversal_alpha"]
        decayed = (lo > half) if caution else (hi < half)
        if reversed_ or decayed:
            _event(db, r["skill_id"], r["version"], "SUSPENDED", dict(window="MONITORING", reason="REVERSED" if reversed_ else "DECAYED", n_match=len(m), n_rest=len(rest), effect=round(eff, 6),
                                                                   ci=[round(lo, 6), round(hi, 6)], validated_effect=ev["effect"], threshold_half_effect=round(half, 6)), now)
            out.append((r["skill_id"], r["version"], "SUSPENDED"))
    return out


def retire(db, skill_id, version, now, reason):
    if state_of(db, skill_id, version) not in ("VALIDATED_SHADOW", "SUSPENDED"):
        raise SkillError("only a validated or suspended skill version can be retired")
    _event(db, skill_id, version, "RETIRED", dict(reason=str(reason)[:200]), now)


# ---- retrieval and prospective accounting --------------------------------------------------------------------------------------------------------------------------
def active(db):
    """Current VALIDATED_SHADOW versions (one per skill: a superseded parent is no longer current)."""
    out = []
    for r in db.execute("SELECT skill_id,version,spec FROM brain_skill_versions ORDER BY skill_id,version"):
        if state_of(db, r["skill_id"], r["version"]) == "VALIDATED_SHADOW":
            out.append(dict(skill_id=r["skill_id"], version=r["version"], spec=json.loads(r["spec"])))
    return out


def annotate(db, decision_id, now):
    """Record, at decision time and before any outcome exists, which active skills match this decision. This is what makes later evaluation prospective: the match was fixed before the
    result. It never alters the decision. Idempotent."""
    d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (decision_id,)).fetchone()
    f = BR.decision_features(d)
    n = 0
    for s in active(db):
        right_kind = (f["action"] == "TRADE") == (s["spec"].get("population", "EXECUTED") == "EXECUTED")
        within = right_kind and matches(s["spec"]["within"], f)
        hit = within and matches(s["spec"]["when"], f)
        n += db.execute("INSERT OR IGNORE INTO brain_skill_applications VALUES(?,?,?,?,?,?)", (decision_id, s["skill_id"], s["version"], int(bool(hit)), "VALIDATED_SHADOW", int(now))).rowcount
    return n


def prospective_report(db, portfolio_id, *, version=BR.VERSION):
    """For each skill version, outcomes of decisions annotated BEFORE their result existed: matched vs unmatched, in the skill's own population. Only this is prospective evidence; the validation
    window is not."""
    out = {}
    for s in db.execute("SELECT DISTINCT skill_id,version FROM brain_skill_applications").fetchall():
        spec = get_spec(db, s["skill_id"], s["version"])
        pop = spec.get("population", "EXECUTED")
        kinds = ("PROFITABLE_TRADE", "LOSING_TRADE", "BREAKEVEN_TRADE") if pop == "EXECUTED" else ABSTAINED_KINDS
        key_y = "return_on_margin" if pop == "EXECUTED" else "alternative_return_on_margin"
        m, u = [], []
        for r in db.execute(f"""SELECT a.matched,f.measures FROM brain_skill_applications a JOIN brain_reflections f ON f.decision_id=a.decision_id AND f.version=?
                               JOIN fusion_decisions d ON d.decision_id=a.decision_id WHERE a.skill_id=? AND a.version=? AND d.portfolio_id=? AND f.evidence_confirmed=1
                               AND f.kind IN ({",".join("?" for _ in kinds)}) AND a.at_ms <= f.at_ms""", (version, s["skill_id"], s["version"], portfolio_id, *kinds)):
            y = json.loads(r["measures"]).get(key_y)
            if y is not None:
                (m if r["matched"] else u).append(y)
        out[f"{s['skill_id']}.v{s['version']}"] = dict(population=pop, matched_n=len(m), unmatched_n=len(u), matched_mean=None if not m else round(_mean(m), 6), unmatched_mean=None if not u else round(_mean(u), 6),
                                                       status="PROSPECTIVE_EVIDENCE" if len(m) >= PROTOCOL["monitor_n"] and len(u) >= PROTOCOL["min_rest_n"] else "INSUFFICIENT_EVIDENCE")
    return out


def state_at(db, skill_id, version, ms):
    """The state a skill version was in at time `ms` (None before its first event). Point-in-time: later events are invisible."""
    r = db.execute("SELECT state FROM brain_skill_events WHERE skill_id=? AND version=? AND at_ms<=? ORDER BY event_id DESC LIMIT 1", (skill_id, version, int(ms))).fetchone()
    return r["state"] if r else None


def active_as_of(db, ms):
    """Skills that were VALIDATED_SHADOW at time `ms`: what JEV believed then, never what it learned afterwards."""
    return [dict(skill_id=r["skill_id"], version=r["version"], spec=json.loads(r["spec"])) for r in db.execute("SELECT skill_id,version,spec FROM brain_skill_versions ORDER BY skill_id,version")
            if state_at(db, r["skill_id"], r["version"], ms) == "VALIDATED_SHADOW"]


def packet_facts(db, now, as_of=None):
    """Active skills as evidence facts for a reasoning packet, labelled so a model cannot mistake them for market data or for validated trading rules. `as_of` makes the set point-in-time."""
    facts = []
    for s in (active(db) if as_of is None else active_as_of(db, as_of)):
        facts.append(dict(id=f"skill:{s['skill_id']}.v{s['version']}", source="jev_skill_library", source_ts_ms=int(now), available_ts_ms=int(now), evidence_class="KNOWN_BEFORE_DECISION",
                          quality="GOOD", text=f"ACTIVE_SKILL (advisory, shadow only) {s['spec']['kind']}: {s['spec']['statement']}", value=dict(kind=s["spec"]["kind"])))
    return facts


def library(db):
    """Everything for display and audit: every version, its lineage and its full event history."""
    out = []
    for r in db.execute("SELECT v.skill_id,v.version,v.spec,v.parent_version,v.origin,v.created_ms,s.kind FROM brain_skill_versions v JOIN brain_skills s ON s.skill_id=v.skill_id ORDER BY v.skill_id,v.version"):
        ev = [dict(state=e["state"], at_ms=e["at_ms"], evidence=json.loads(e["evidence"])) for e in db.execute("SELECT state,at_ms,evidence FROM brain_skill_events WHERE skill_id=? AND version=? ORDER BY event_id", (r["skill_id"], r["version"]))]
        out.append(dict(skill_id=r["skill_id"], version=r["version"], kind=r["kind"], spec=json.loads(r["spec"]), parent_version=r["parent_version"], origin=r["origin"], state=ev[-1]["state"] if ev else None, history=ev))
    return out
