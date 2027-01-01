"""Mistake memory and the bounded, evidence-driven challenger lifecycle (heavy task).

A mistake is a comparison between the decision that was made and a settled, position-specific alternative with its evidence class. Regret is not a mistake: one loss never changes a policy.
A pattern becomes actionable only after `min_recurring_mistakes` independent recurrences in the same context. A challenger is a small, clamped numeric change of the approved policy family
(no code, no leverage ceiling, no protocol change). Lifecycle: candidate -> historical replay -> walk-forward folds -> prospective shadow portfolio -> independent evaluator -> promote or
reject -> monitor -> rollback. The frozen champion never changes; promotion and rollback act only inside this engine's isolated research portfolios."""
import json

import database as D
import evaluator as EV
import learn as LN
import portfolios as PF
import sources as SRC
from configuration import canonical, digest

MATERIAL = 0.001          # 0.1% of reference equity: smaller differences are noise, not mistakes


def _grid(cells):
    g = {}
    for k, (x, liq, sid) in cells.items():
        if k.startswith("G:"):
            _, lev, mg = k.split(":")
            g[(int(lev), int(mg))] = (x, liq)
    return g


def _nearest_margin(grid, m):
    ms = sorted({k[1] for k in grid})
    return min(ms, key=lambda x: abs(x - m)) if ms else None


def detect(eng, now):
    """Mistakes for each opportunity with a settled learning example whose original decision is known. Idempotent (UNIQUE(opportunity, kind))."""
    db, ref = eng.db, eng.proto["account"]["reference_equity_usd"]
    rows = db.execute("""SELECT o.opportunity_id,o.original_action,o.original_leverage,o.original_margin_usd,o.source_refs,o.asset,o.target_ms,e.cells,c.vol_bucket,c.regime_bucket
                         FROM leverage_opportunities o JOIN leverage_learning_examples e ON e.opportunity_id=o.opportunity_id JOIN leverage_context c ON c.opportunity_id=o.opportunity_id
                         WHERE o.original_action IS NOT NULL ORDER BY o.decided_ms""").fetchall()
    fusion_ids = {}
    for r in rows:
        refs = json.loads(r["source_refs"])
        if refs.get("fusion_decision"):
            fusion_ids[r["opportunity_id"]] = refs["fusion_decision"]
    results = SRC.fusion_results(eng.paths.fusion_db, list(fusion_ids.values()))
    n = 0
    min_rec = eng.proto["learning"]["min_recurring_mistakes"]
    for r in rows:
        grid = _grid(json.loads(r["cells"]))
        if not grid:
            continue
        action, lev, mg0 = r["original_action"], r["original_leverage"], r["original_margin_usd"]
        found = []
        allx = [v[0] for v in grid.values()]
        if action == "TRADE" and lev and mg0:
            res = results.get(fusion_ids.get(r["opportunity_id"]))
            if not res or res["net_pnl_usd"] is None:
                continue
            actual, liquidated = res["net_pnl_usd"] / ref, res["status"] == "LIQUIDATED"
            mg = _nearest_margin(grid, mg0)
            here = grid.get((lev, mg))
            if here is None:
                continue
            if actual > 0:
                alts = [(grid[(l, mg)][0], l) for l in range(lev + 1, 21) if (l, mg) in grid and not grid[(l, mg)][1]]
                best = max(alts, default=None)
                if best and best[0] - here[0] >= MATERIAL:
                    found.append(("UNDERLEVERAGE", best[1], mg, best[0], best[0] - here[0]))
                bm = max(((grid[(lev, m)][0], m) for m in {k[1] for k in grid} if m > mg and (lev, m) in grid and not grid[(lev, m)][1]), default=None)
                if bm and bm[0] - here[0] >= MATERIAL:
                    found.append(("MARGIN_TOO_SMALL", lev, bm[1], bm[0], bm[0] - here[0]))
            else:
                alts = [(grid[(l, mg)][0], l) for l in range(1, lev) if (l, mg) in grid]
                best = max(alts, default=None)
                if best and best[0] - here[0] >= MATERIAL:
                    kind = "AVOIDABLE_LIQUIDATION" if liquidated and not grid[(best[1], mg)][1] else "OVERLEVERAGE"
                    found.append((kind, best[1], mg, best[0], best[0] - here[0]))
                bm = max(((grid[(lev, m)][0], m) for m in {k[1] for k in grid} if m < mg and (lev, m) in grid), default=None)
                if bm and bm[0] - here[0] >= MATERIAL:
                    found.append(("MARGIN_TOO_LARGE", lev, bm[1], bm[0], bm[0] - here[0]))
                if sum(1 for x in allx if x < 0) / len(allx) >= 0.9:
                    found.append(("UNNECESSARY_TRADE", None, None, 0.0, -actual))
        elif action == "NO_TRADE":
            low = [grid[(l, m)][0] for (l, m) in grid if l <= 5]
            if low and sum(1 for x in low if x > 0) / len(low) >= 0.8 and sorted(low)[len(low) // 2] >= MATERIAL:
                bl = max(((grid[k][0], k) for k in grid if k[0] <= 5), default=None)
                found.append(("MISSED_TRADE", bl[1][0], bl[1][1], bl[0], bl[0]))
            actual = 0.0
        else:
            continue
        for kind, alt_l, alt_m, alt_x, regret in found:
            pattern = f"{kind}|{r['asset']}|{r['vol_bucket']}|{r['regime_bucket']}"
            rec = db.execute("SELECT COUNT(*) FROM leverage_mistakes WHERE pattern=?", (pattern,)).fetchone()[0] + 1
            status = "RECURRING_NEEDS_VALIDATION" if rec >= min_rec else "RETROSPECTIVE_REGRET_ONLY"
            risk_diff = None
            with D.tx(db):
                c = db.execute("""INSERT OR IGNORE INTO leverage_mistakes(opportunity_id,kind,original_leverage,original_margin_usd,original_exposure_usd,original_expected_value,realized_net_pnl,
                                  alternative_leverage,alternative_margin_usd,alternative_net_pnl,estimated_regret,risk_difference,evidence_quality,market_context,pattern,recurrence_count,
                                  proposed_correction,validation_status,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (r["opportunity_id"], kind, lev, mg0, (lev or 0) * (mg0 or 0), None, actual * ref, alt_l, alt_m, alt_x * ref, regret * ref, risk_diff, "POSITION_SPECIFIC_SIMULATION (settled alternative)",
                                 canonical(dict(asset=r["asset"], vol=r["vol_bucket"], regime=r["regime_bucket"])), pattern, rec,
                                 "lower leverage / smaller margin in this context" if kind in ("OVERLEVERAGE", "AVOIDABLE_LIQUIDATION", "MARGIN_TOO_LARGE", "UNNECESSARY_TRADE") else "higher leverage / larger margin or trade in this context",
                                 status, now))
                n += c.rowcount
    return n


def recurring(db, min_rec):
    return [dict(r) for r in db.execute("SELECT pattern,kind,COUNT(*) n,SUM(estimated_regret) regret FROM leverage_mistakes GROUP BY pattern HAVING COUNT(*)>=? ORDER BY n DESC,pattern", (min_rec,))]


def clamp(proto, name, v):
    lo, hi = proto["learning"]["bounds"][name]
    return min(hi, max(lo, v))


def mutate(proto, base, kind):
    s = proto["learning"]["max_step_fraction"]
    p = dict(base)
    if kind in ("OVERLEVERAGE", "AVOIDABLE_LIQUIDATION", "MARGIN_TOO_LARGE", "UNNECESSARY_TRADE"):
        for k in ("lambda_liq", "lambda_dd", "lambda_unc"):
            p[k] = clamp(proto, k, base[k] * (1 + s))
    elif kind in ("UNDERLEVERAGE", "MARGIN_TOO_SMALL", "MISSED_TRADE"):
        for k in ("lambda_liq", "lambda_dd"):
            p[k] = clamp(proto, k, base[k] * (1 - s))
        p["kappa"] = clamp(proto, "kappa", base["kappa"] * (1 - s))
    return p


def propose(eng, now):
    """Create challengers for recurring mistake patterns, within the cap and without duplicates. Returns the number created."""
    db, proto = eng.db, eng.proto
    lrn = proto["learning"]
    active = db.execute("SELECT COUNT(*) FROM leverage_challengers WHERE status='ACTIVE'").fetchone()[0]
    base_id = eng.meta("adaptive_policy", "adaptive_champion@1")
    base = PF.policy_params(eng, base_id)
    made = 0
    for rec in recurring(db, lrn["min_recurring_mistakes"]):
        if active + made >= lrn["max_challengers"]:
            break
        if db.execute("SELECT 1 FROM leverage_challengers WHERE hypothesis LIKE ?", (f"%{rec['pattern']}%",)).fetchone():
            continue
        params = mutate(proto, base, rec["kind"])
        if params == base:
            continue
        cid = "C-" + digest(dict(base=base_id, params=params), 12)
        pol = f"challenger-{cid[2:]}@1"
        exists = db.execute("SELECT 1 FROM leverage_policy_versions WHERE params=?", (canonical(params),)).fetchone()
        if exists or db.execute("SELECT 1 FROM leverage_challengers WHERE candidate_id=?", (cid,)).fetchone():
            continue
        with D.tx(db):
            PF.register_policy(eng, pol, params, parent=base_id, reason=f"recurring {rec['kind']} pattern {rec['pattern']} ({rec['n']} occurrences)", expected="lower regret for this pattern without extra liquidations",
                               validation="historical replay -> walk-forward -> prospective shadow -> independent evaluation", promo="VALIDATED_IMPROVEMENT versus the adaptive champion", rollback="UNDERPERFORMING versus the frozen champion")
            db.execute("INSERT INTO leverage_challengers VALUES(?,?,?,?,?,?,?,?,?)", (cid, pol, base_id, canonical(dict(kind=rec["kind"], pattern=rec["pattern"], from_params=base, to_params=params)),
                                                                                       f"reduces {rec['pattern']}", now, "HISTORICAL_RESEARCH", "ACTIVE", None))
            db.execute("INSERT INTO leverage_challenger_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "CREATED", "PROPOSED", "RETROSPECTIVE", canonical(rec)))
        made += 1
    return made


def replay(eng, params, base_params=None):
    """Leakage-free sequential replay of a policy over every ready opportunity (no capital accounting): per-opportunity net PnL in USD of the alternative it would have chosen."""
    db, ref = eng.db, eng.proto["account"]["reference_equity_usd"]
    t_ref = eng.meta("epoch_ms", 0)
    L = LN.Learner(params["halflife_days"], t_ref)
    ex = PF.learning_events(db)                                         # usable examples and recovered outcomes only: an empty example is not evidence
    usable = {e["oid"]: e["key"] for e in ex}
    opps = [o for o in db.execute("SELECT o.opportunity_id,o.asset,o.decided_ms FROM leverage_opportunities o JOIN leverage_learning_examples e ON e.opportunity_id=o.opportunity_id ORDER BY o.decided_ms,o.opportunity_id").fetchall()
            if o["opportunity_id"] in usable]
    out, i = [], 0
    for o in opps:
        while i < len(ex) and ex[i]["known"] <= o["decided_ms"]:
            e = ex[i]
            i += 1
            L.add(LN.ctx_keys(e["key"]["asset"], e["key"]["side"], e["key"]["vol"], e["key"]["regime"]), e["known"], {k: (v[0], v[1]) for k, v in e["cells"].items()}, e["oid"])
        mine = dict(key=usable[o["opportunity_id"]], cells=PF.effective_cells(db, o["opportunity_id"]))
        view = dict(asset=mine["key"]["asset"], side=mine["key"]["side"], vol=mine["key"]["vol"], regime=mine["key"]["regime"],
                    cells={k: dict(scenario_id=v[2], leverage=int(k.split(":")[1]) if k.startswith("G:") else int(k.split(":")[-1]), margin_usd=(float(k.split(":")[2]) if k.startswith("G:") else (float(k.split(":")[1]) / int(k.split(":")[2]) if k.startswith("N:") else 0.0)),
                                   notional_usd=(float(k.split(":")[2]) * int(k.split(":")[1])) if k.startswith("G:") else float(k.split(":")[1]) if k.startswith("N:") else 0.0) for k, v in mine["cells"].items()})
        ch = LN.decide(L, params, {**view, "cells": {k: v for k, v in view["cells"].items() if k.startswith("G:") or k.startswith("N:") or k.startswith("R:")}}, ref)
        pnl, liq = 0.0, 0
        if ch["action"] == "TRADE":
            c = mine["cells"].get(ch["cell"])
            if c:
                pnl, liq = c[0] * ref, c[1]
        out.append(dict(oid=o["opportunity_id"], decided_ms=o["decided_ms"], pnl=pnl, liq=liq, traded=ch["action"] == "TRADE"))
    return out


def advance(eng, now):
    """Move each active challenger one lifecycle step, based only on recorded evidence."""
    db, proto = eng.db, eng.proto
    lrn = proto["learning"]
    events = []
    for c in db.execute("SELECT * FROM leverage_challengers WHERE status='ACTIVE' ORDER BY created_ms").fetchall():
        cid, stage = c["candidate_id"], c["stage"]
        params = PF.policy_params(eng, c["policy_id"])
        champ = PF.policy_params(eng, c["parent_policy"])
        if stage in ("HISTORICAL_RESEARCH", "WALK_FORWARD"):
            a, b = replay(eng, params), replay(eng, champ)
            if len(a) < lrn["historical_min_opportunities"]:
                continue                                     # not enough settled history yet: wait, do not guess
            diffs = [x["pnl"] - y["pnl"] for x, y in zip(a, b)]
            extra_liq = sum(x["liq"] for x in a) - sum(y["liq"] for y in b)
            if stage == "HISTORICAL_RESEARCH":
                ok = sum(diffs) > 0 and extra_liq <= 0
                _event(db, cid, now, "HISTORICAL_RESEARCH", "PASS" if ok else "FAIL", "HISTORICAL_RECONSTRUCTION", dict(n=len(a), total_diff_usd=round(sum(diffs), 4), extra_liquidations=extra_liq))
                _move(db, cid, "WALK_FORWARD" if ok else "HISTORICAL_RESEARCH", "ACTIVE" if ok else "REJECTED")
                events.append((cid, "HISTORICAL_RESEARCH", ok))
            else:
                k = lrn["walk_forward_folds"]
                size = max(1, len(diffs) // k)
                folds = [sum(diffs[i * size:(i + 1) * size if i < k - 1 else len(diffs)]) for i in range(k)]
                ok = sum(1 for f in folds if f >= 0) >= k - 1 and sum(diffs) > 0
                _event(db, cid, now, "WALK_FORWARD", "PASS" if ok else "FAIL", "HISTORICAL_RECONSTRUCTION", dict(folds=[round(f, 4) for f in folds]))
                if ok:
                    pid = "lev-challenger-" + cid[2:]
                    with D.tx(db):
                        PF.add_portfolio(eng, pid, "CHALLENGER", c["policy_id"], dict(type="policy", policy_id=c["policy_id"]), f"challenger of {c['parent_policy']}")
                        db.execute("UPDATE leverage_challengers SET stage='PROSPECTIVE_SHADOW',portfolio_id=? WHERE candidate_id=?", (pid, cid))
                else:
                    _move(db, cid, "WALK_FORWARD", "REJECTED")
                events.append((cid, "WALK_FORWARD", ok))
        elif stage == "PROSPECTIVE_SHADOW":
            rep = EV.latest(db, c["portfolio_id"], "lev-adaptive-champion")
            if not rep:
                continue
            if rep["conclusion"] == "VALIDATED_IMPROVEMENT" and rep["matched"] >= lrn["promotion_min_matched"] and rep["weeks"] >= lrn["promotion_min_weeks"]:
                prev = eng.meta("adaptive_policy", "adaptive_champion@1")
                with D.tx(db):
                    db.execute("INSERT INTO leverage_promotions(at_ms,candidate_id,from_policy,to_policy,evidence) VALUES(?,?,?,?,?)", (now, cid, prev, c["policy_id"], canonical(rep)))
                    eng.set_meta("adaptive_policy", c["policy_id"])
                    eng.set_meta("adaptive_promoted_ms", now)
                    db.execute("UPDATE leverage_challengers SET stage='INDEPENDENTLY_VALIDATED',status='PROMOTED' WHERE candidate_id=?", (cid,))
                    db.execute("INSERT INTO leverage_challenger_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "PROMOTION", "PROMOTED", "PROSPECTIVE_SHADOW", canonical(rep)))
                events.append((cid, "PROMOTED", True))
            elif rep["conclusion"] == "UNDERPERFORMING" and rep["matched"] >= lrn["shadow_min_matched"]:
                _event(db, cid, now, "PROSPECTIVE_SHADOW", "REJECTED", "PROSPECTIVE_SHADOW", rep)
                _move(db, cid, "PROSPECTIVE_SHADOW", "REJECTED")
                events.append((cid, "REJECTED", False))
    return events


def monitor(eng, now):
    """Rollback: a promoted policy that proves to underperform the frozen champion is replaced by the policy it succeeded."""
    db, lrn = eng.db, eng.proto["learning"]
    cur = eng.meta("adaptive_policy", "adaptive_champion@1")
    if cur == "adaptive_champion@1":
        return None
    since = eng.meta("adaptive_promoted_ms", 0)
    a, b = EV.series(db, "lev-adaptive-champion"), EV.series(db, "lev-frozen-champion")
    after = {k for k, v in a.items() if v["decided_ms"] >= since}
    rep = EV.compare(db, "lev-adaptive-champion", "lev-frozen-champion", eng.proto, {k: a[k] for k in after}, {k: b[k] for k in after if k in b})
    # Asymmetric on purpose: removing a promoted policy needs less evidence than promoting one. A confidence interval entirely below zero at the rollback minimum is enough.
    provisional = rep.get("ci") is not None and rep["ci"][1] < 0
    if (rep["conclusion"] == "UNDERPERFORMING" or provisional) and rep["matched"] >= lrn["rollback_min_matched"]:
        prom = db.execute("SELECT from_policy FROM leverage_promotions WHERE to_policy=? ORDER BY promotion_id DESC LIMIT 1", (cur,)).fetchone()
        to = prom["from_policy"] if prom else "adaptive_champion@1"
        with D.tx(db):
            db.execute("INSERT INTO leverage_rollbacks(at_ms,from_policy,to_policy,reason,evidence) VALUES(?,?,?,?,?)", (now, cur, to, "promoted policy underperforms the frozen champion", canonical(rep)))
            eng.set_meta("adaptive_policy", to)
            db.execute("UPDATE leverage_challengers SET status='ROLLED_BACK' WHERE policy_id=?", (cur,))
        return dict(rolled_back=cur, to=to)
    return None


def _event(db, cid, now, stage, verdict, ev, body):
    with D.tx(db):
        db.execute("INSERT INTO leverage_challenger_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, stage, verdict, ev, canonical(body)))


def _move(db, cid, stage, status):
    with D.tx(db):
        db.execute("UPDATE leverage_challengers SET stage=?,status=? WHERE candidate_id=?", (stage, status, cid))


def run(eng, now):
    eng.db.execute("SELECT 1")
    out = dict(examples=PF.build_examples(eng, now))
    out["mistakes"] = detect(eng, now)
    out["challengers_created"] = propose(eng, now)
    out["lifecycle"] = advance(eng, now)
    out["rollback"] = monitor(eng, now)
    return out
