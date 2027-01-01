"""The bounded executor: how a registered historical experiment request is actually run by the EXISTING replay engine, with no person launching a command.

It adds no market data, no settlement and no decision logic. It builds an isolated replay experiment (the real Fusion pipeline, point-in-time candles, candle-bounded settlement, the stateful chunked
driver), runs the incumbent and what the request names, and turns the two ledgers into the response the experiment contract defines. Three kinds of request:

  REPLICATION             the incumbent alone over a window the discovery never saw: does the association that was found recur? (a group of decisions against the rest, by the return of FOLLOWING
                          the forecast, a directional proxy, never a financial result)
  CORRECTION              the incumbent against a challenger policy whose parameter changes were named by the request, matched decision by decision, account against account
  FORECAST_CONFIGURATION  the incumbent against a different forecast configuration (replay-lab variants) through the same unchanged pipeline

Bounds: a request larger than `max_slots` is refused before anything runs; a wall-clock budget stops a run between chunks and the next attempt resumes where it stopped (finished chunks are never redone);
the number of attempts is bounded by the caller. The account is reconciled with Fusion's own ledger check and the chunk boundaries are verified, and both are reported with the result.
Every number is a candle-bounded estimate; nothing here can promote anything."""
import math
import time
from collections import defaultdict

B = 14_400_000
HOUR = 3_600_000
LIMITS = dict(max_slots=168, chunk=42, max_seconds=240, block=6, resamples=300, confidence=0.95, min_independent=20, min_group=12)
PRIMARY = "fusion-primary"
# dimensions of a discovery that can be recomputed from a replay decision, with the same level names as Decision Evaluation's discovery (a test compares the source)
EVALUABLE = ("asset", "forecast_direction", "utc_block", "day_type")


class Budget(Exception):
    """The wall-clock budget ended a run between chunks. Finished chunks are kept; the next attempt resumes."""


class TooLarge(Exception):
    pass


def level_of(dim, asset, p_fused, target_ms):
    if dim == "asset":
        return asset
    if dim == "forecast_direction":
        return None if p_fused is None else "LONG_FORECAST" if p_fused > 0.5 else "SHORT_FORECAST" if p_fused < 0.5 else "NEUTRAL_FORECAST"
    if dim == "utc_block":
        h = (target_ms // HOUR) % 24
        return "00-07" if h < 8 else "08-15" if h < 16 else "16-23"
    if dim == "day_type":
        return "WEEKEND" if (target_ms // 86_400_000 + 4) % 7 in (5, 6) else "WEEKDAY"
    return None


def capability(cell):
    """(ok, missing dimensions). A dimension the replay cannot recompute is reported, never approximated."""
    missing = sorted({d for d, _ in cell if d not in EVALUABLE})
    return (not missing), missing


class Environment:
    """What the executor needs from the replay engine. `provider_factory()` returns the member provider (production: the six real members; tests: a stand-in)."""

    def __init__(self, kit, home, work_root, provider_factory, fusion_dir=None, clock=time.time):
        self.kit, self.home, self.work, self.factory, self.fusion_dir, self.clock = kit, home, work_root, provider_factory, fusion_dir, clock

    def mods(self):
        k = self.kit
        return {n: k.replay(n) for n in ("config", "db", "sources", "runner", "stateful", "fusionkit", "variants")}

    def open(self, exp_id, provider):
        m = self.mods()
        from pathlib import Path
        root = Path(self.work) / exp_id
        root.mkdir(parents=True, exist_ok=True)
        proto, sha = m["config"].load_protocol()
        paths = m["config"].Paths(root / "lab", self.home)
        sources = m["sources"].Sources(paths)
        sources.candles.pin()
        rdb = m["db"].open_db(root / "replay.db")
        m["db"].migrate(rdb, int(self.clock() * 1000))
        fk = m["fusionkit"].load(self.fusion_dir or m["fusionkit"].locate(self.home, self.home))
        exp = m["runner"].Experiment(paths, sources, proto, sha, fk, rdb, exp_id, root / "fusion", provider)
        exp.portfolio_ids = [PRIMARY]
        return exp

    def decisions(self, exp_id, portfolio=PRIMARY):
        """The incumbent's recorded decisions of one finished experiment (rows with their stage traces), read-only, for Fusion's own decision-path analysis."""
        import sqlite3
        from pathlib import Path
        f = Path(self.work) / exp_id / "fusion" / "state" / "fusion.db"
        db = sqlite3.connect(f.resolve().as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute("SELECT * FROM fusion_decisions WHERE portfolio_id=? ORDER BY slot,asset", (portfolio,))]
        finally:
            db.close()

    @staticmethod
    def add_challenger(exp, name, changes):
        """A challenger portfolio whose policy is the incumbent's own parameters (read from the isolated Fusion) with the named changes. Idempotent."""
        params = dict(exp.eng.params("primary@1"), **{k: v[1] for k, v in changes.items()})
        with exp.kit.database.tx(exp.eng.db):
            exp.eng.register_policy(name + "@1", params, parent="primary@1", note="historical experiment challenger")
            exp.eng.add_portfolio("fusion-" + name, "CHALLENGER", name + "@1", "historical experiment challenger")
        if "fusion-" + name not in exp.portfolio_ids:
            exp.portfolio_ids.append("fusion-" + name)
        return "fusion-" + name


def _guard(env, req):
    pop = req["historical_population"]
    n = pop["last_slot"] - pop["first_slot"] + 1
    cap = req["compute_budget"].get("max_slots", LIMITS["max_slots"])
    if n > cap:
        raise TooLarge(f"{n} slots exceed the request's own bound of {cap}")
    return pop["first_slot"], pop["last_slot"]


def _run(env, exp, first, last, started, limits):
    SF = env.mods()["stateful"]

    def refit(a):                                                                     # called before each NEW chunk: the only place a run may stop
        if env.clock() - started > limits["max_seconds"]:
            raise Budget(f"the run reached its {limits['max_seconds']}s budget before the chunk starting at slot {a}")
    return SF.run_continuous(exp, first, last, size=limits["chunk"], refit=refit)


def _pnl(exp, portfolio):
    """{(asset, slot): conservative PnL, or None when unresolved}; an opportunity with no trade is 0 by definition."""
    out = {}
    rows = exp.rdb.execute("SELECT d.asset,d.slot,d.action,d.side,d.leverage,o.pnl_conservative FROM rp_decisions d LEFT JOIN rp_outcomes o ON o.experiment_id=d.experiment_id AND o.portfolio_id=d.portfolio_id "
                           "AND o.decision_id=d.decision_id WHERE d.experiment_id=? AND d.portfolio_id=?", (exp.exp_id, portfolio)).fetchall()
    for r in rows:
        out[(r["asset"], r["slot"])] = dict(action=r["action"], key=(r["action"], r["side"], r["leverage"]), pnl=0.0 if r["action"] != "TRADE" else r["pnl_conservative"])
    return out


def _integrity(exp, rep):
    PF = exp.kit.PF
    problems = []
    for p in exp.eng.active_portfolios():
        if exp.portfolio_ids and p["portfolio_id"] not in exp.portfolio_ids:
            continue
        r = PF.reconcile(exp.sim, exp.eng.db, p["portfolio_id"], p["initial_equity_usd"])
        problems += [f"{p['portfolio_id']}: {x}" for x in r["problems"]]
    checks = rep.get("boundary_checks", [])
    return dict(ledger_reconciled=not problems, problems=problems, chunk_boundaries_checked=len(checks), chunk_boundaries_continuous=all(c["state_matches_previous_end"] for c in checks))


def _compare(env, kit, a_exp, a_pid, b_exp, b_pid, limits, first, last):
    A, Bk = _pnl(a_exp, a_pid), _pnl(b_exp, b_pid)
    keys = sorted(set(A) & set(Bk), key=lambda k: (k[1], k[0]))
    matched = [k for k in keys if A[k]["pnl"] is not None and Bk[k]["pnl"] is not None]
    differ = [k for k in matched if A[k]["key"] != Bk[k]["key"]]
    per_slot = defaultdict(float)
    for k in matched:
        per_slot[k[1]] += Bk[k]["pnl"] - A[k]["pnl"]
    series = [per_slot[s] for s in sorted(per_slot)]
    ci = kit.stats.block_bootstrap_mean(series, limits["block"], limits["resamples"], limits["confidence"], seed=("experiment", a_exp.exp_id, b_exp.exp_id, first, last)) if series else None
    gap = a_exp.horizon_bars + 2
    indep, last_s = 0, None
    for s in sorted({k[1] for k in differ}):
        if last_s is None or s - last_s >= gap:
            indep, last_s = indep + 1, s
    net = sum(series)
    return dict(keys=len(keys), matched=len(matched), unresolved=len(keys) - len(matched), differing=len(differ), independent=indep, net=net, mean_slot=(net / len(series)) if series else None, interval=ci,
                slots=len(series))


def _equity(exp, pid):
    p = next(p for p in exp.eng.active_portfolios() if p["portfolio_id"] == pid)
    acct = exp.kit.PF.replay(exp.eng.sim, exp.eng.db, pid, p["initial_equity_usd"])
    eq = [r[0] for r in exp.eng.db.execute("SELECT equity_usd FROM fusion_equity WHERE portfolio_id=? ORDER BY at_ms", (pid,))]
    peak, dd = None, 0.0
    for v in eq:
        peak = v if peak is None else max(peak, v)
        dd = max(dd, (peak - v) / peak if peak else 0.0)
    return dict(final_equity_usd=round(acct.equity(), 6), realized_usd=round(acct.realized, 6), max_drawdown_fraction=dd)


def _verdict_action(cmp_, limits):
    if cmp_["differing"] == 0:
        return "INVESTIGATE_BINDING_BLOCKER"
    ci = cmp_["interval"]
    if ci is not None and ci[0] > 0 and cmp_["independent"] >= limits["min_independent"] and cmp_["net"] > 0:
        return "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION"
    if cmp_["net"] > 0:
        return "COLLECT_MORE_EVIDENCE"
    return "TRY_ALTERNATIVE_EXPLANATION"


def _response(cmp_, integrity, eqa, eqb, limits, extra_limits=()):
    return dict(experiment_status="COMPLETED" if integrity["ledger_reconciled"] and integrity["chunk_boundaries_continuous"] else "INTEGRITY_FAILURE",
                eligible_opportunity_count=cmp_["keys"], matched_opportunity_count=cmp_["matched"], independent_opportunity_count=cmp_["independent"], excluded_opportunity_count=cmp_["unresolved"],
                exclusion_reasons=(["outcome not yet resolved at the end of the window"] if cmp_["unresolved"] else []), prediction_metrics={},
                decision_metrics=dict(changed_decisions=cmp_["differing"], matched=cmp_["matched"]), behavioral_effect="NO_BEHAVIORAL_EFFECT" if cmp_["differing"] == 0 else "CHANGED_DECISIONS",
                financial_metrics=dict(net_vs_incumbent=cmp_["net"], mean_per_slot=cmp_["mean_slot"], incumbent=eqa, challenger=eqb, basis="conservative candle-bounded estimate, matched decision by decision"),
                risk_metrics=dict(max_drawdown_incumbent=eqa["max_drawdown_fraction"], max_drawdown_challenger=eqb["max_drawdown_fraction"]),
                statistical_uncertainty=dict(interval=cmp_["interval"], confidence=limits["confidence"], block=limits["block"], method="moving-block bootstrap of the per-slot net difference"),
                limitations=list(extra_limits), integrity=integrity,
                next_eligible_action=_verdict_action(cmp_, limits) if integrity["ledger_reconciled"] and integrity["chunk_boundaries_continuous"] else "RECORD_FAILURE_AND_CHOOSE_ALTERNATIVE")


def group_effect(rows, cell, dim_of, limits=LIMITS, kit=None):
    """rows: dict(asset, slot, p_fused, target_ms, ret). The return of following the forecast, group against the rest. Each side's standard error comes from the existing moving-block bootstrap (fusion-lab
    `stats`, blocks keep the overlap between neighbouring slots); the difference is judged from the two. Reports INSUFFICIENT_EVIDENCE rather than a number when either side is small."""
    def member(r):
        return all(dim_of(d, r) == v for d, v in cell)
    ordered = sorted((r for r in rows if r["ret"] is not None), key=lambda r: (r["slot"], r["asset"]))
    grp = [r for r in ordered if member(r)]
    rest = [r for r in ordered if not member(r)]
    out = dict(n_group=len(grp), n_rest=len(rest))
    if len(grp) < limits["min_group"] or len(rest) < limits["min_group"]:
        return dict(out, status="INSUFFICIENT_EVIDENCE", effect=None, interval=None)
    mean = lambda xs: sum(xs) / len(xs)
    xs, ys = [r["ret"] for r in grp], [r["ret"] for r in rest]
    z = 1.96
    se = []
    for tag, v in (("group", xs), ("rest", ys)):
        ci = kit.stats.block_bootstrap_mean(v, limits["block"], limits["resamples"], limits["confidence"], seed=("group-effect", tag, len(v), round(sum(v), 9))) if kit is not None else None
        if ci is None:                                                                 # too few observations for two blocks: no interval is claimed
            return dict(out, status="INSUFFICIENT_EVIDENCE", effect=None, interval=None)
        se.append((ci[1] - ci[0]) / (2 * z))
    eff = mean(xs) - mean(ys)
    half = z * math.sqrt(se[0] ** 2 + se[1] ** 2)
    return dict(out, status="OK", effect=eff, interval=[eff - half, eff + half], mean_group=mean(xs), mean_rest=mean(ys))


class ReplayExecutor:
    """Callable(request) -> raw response, bounded by `limits`. One instance per tick."""

    def __init__(self, env, limits=None):
        self.env, self.limits = env, dict(LIMITS, **(limits or {}))

    def __call__(self, req):
        kind = (req["decision_parameters"] or {}).get("kind")
        first, last = _guard(self.env, req)
        started = self.env.clock()
        kit = self.env.kit
        if kind == "REPLICATION":
            return self._replication(req, first, last, started)
        if kind == "CORRECTION":
            return self._correction(req, first, last, started)
        if kind == "FORECAST_CONFIGURATION":
            return self._configuration(req, first, last, started)
        return dict(experiment_status="UNSUPPORTED_REQUEST", limitations=[f"no executor for request kind {kind!r}"], next_eligible_action="RECORD_FAILURE_AND_CHOOSE_ALTERNATIVE")

    def _base(self):
        return self.env.mods()["variants"].Shared(self.env.factory())

    def _replication(self, req, first, last, started):
        dp = req["decision_parameters"]
        cell = [tuple(c) for c in dp["cell"]]
        ok, missing = capability(cell)
        if not ok:
            return dict(experiment_status="REQUIRES_NEW_CAPABILITY", limitations=[f"the replay cannot recompute: {', '.join(missing)}"], exclusion_reasons=missing, next_eligible_action="COLLECT_MORE_EVIDENCE")
        exp = self.env.open(req["experiment_id"], self.env.factory())
        rep = _run(self.env, exp, first, last, started, self.limits)
        integrity = _integrity(exp, rep)
        rows = []
        for r in exp.eng.db.execute("SELECT asset,slot,target_ms,p_fused FROM fusion_decisions WHERE portfolio_id=? ORDER BY slot,asset", (PRIMARY,)):
            bars = {b["open_ms"] // B: b for b in exp.sources.candles.rows(r["asset"], "4h", (r["slot"] + 2) * B, (r["slot"] + 4) * B - 1)}
            a, b = bars.get(r["slot"] + 2), bars.get(r["slot"] + 3)
            sign = None if r["p_fused"] is None or r["p_fused"] == 0.5 else (1 if r["p_fused"] > 0.5 else -1)
            ret = None if a is None or b is None or sign is None else sign * (b["c"] / a["o"] - 1)
            rows.append(dict(asset=r["asset"], slot=r["slot"], target_ms=r["target_ms"], p_fused=r["p_fused"], ret=ret))
        eff = group_effect(rows, cell, lambda d, r: level_of(d, r["asset"], r["p_fused"], r["target_ms"]), self.limits, kit=self.env.kit)
        want = dp.get("discovery_effect")
        replicates = bool(eff["status"] == "OK" and want not in (None, 0) and eff["effect"] * want > 0 and (eff["interval"][0] > 0 or eff["interval"][1] < 0))
        action = "PROCEED_TO_CORRECTION" if replicates else "COLLECT_MORE_EVIDENCE" if eff["status"] != "OK" else "CLOSE_NOT_REPLICATED"
        return dict(experiment_status="COMPLETED" if integrity["ledger_reconciled"] and integrity["chunk_boundaries_continuous"] else "INTEGRITY_FAILURE",
                    eligible_opportunity_count=len(rows), matched_opportunity_count=eff["n_group"] + eff["n_rest"], independent_opportunity_count=min(eff["n_group"], eff["n_rest"]),
                    decision_metrics=dict(replicates=replicates, group_effect=eff, discovery_effect=want, outcome="the return of following the forecast over the forecast horizon (a directional proxy, not a financial result)"),
                    statistical_uncertainty=dict(interval=eff.get("interval"), confidence=0.95, method="difference of two means, standard errors from the moving-block bootstrap"),
                    limitations=["a replication of an association on a window the discovery did not see; it says whether the association recurs, never why"], integrity=integrity, next_eligible_action=action)

    def _correction(self, req, first, last, started):
        exp = self.env.open(req["experiment_id"], self.env.factory())
        pid = self.env.add_challenger(exp, "challenger-" + req["experiment_id"][3:15], req["decision_parameters"]["changes"])
        rep = _run(self.env, exp, first, last, started, self.limits)
        cmp_ = _compare(self.env, self.env.kit, exp, PRIMARY, exp, pid, self.limits, first, last)
        return _response(cmp_, _integrity(exp, rep), _equity(exp, PRIMARY), _equity(exp, pid), self.limits, ["selection-exposed unless the window was unseen by the discovery; a historical comparison never promotes a change"])

    def _configuration(self, req, first, last, started):
        cfg = req["decision_parameters"]["configuration"]
        V = self.env.mods()["variants"]
        shared = V.Shared(self.env.factory())
        a = self.env.open(req["experiment_id"] + "-inc", V.Variant(shared, "RAW_MEMBERS"))
        ra = _run(self.env, a, first, last, started, self.limits)
        b = self.env.open(req["experiment_id"] + "-alt", V.Variant(shared, cfg))
        rb = _run(self.env, b, first, last, started, self.limits)
        integrity = _integrity(a, ra)
        ib = _integrity(b, rb)
        integrity = dict(ledger_reconciled=integrity["ledger_reconciled"] and ib["ledger_reconciled"], problems=integrity["problems"] + ib["problems"],
                         chunk_boundaries_checked=integrity["chunk_boundaries_checked"] + ib["chunk_boundaries_checked"], chunk_boundaries_continuous=integrity["chunk_boundaries_continuous"] and ib["chunk_boundaries_continuous"])
        cmp_ = _compare(self.env, self.env.kit, a, PRIMARY, b, PRIMARY, self.limits, first, last)
        return _response(cmp_, integrity, _equity(a, PRIMARY), _equity(b, PRIMARY), self.limits,
                         [f"configuration {cfg} against the raw members through the same unchanged pipeline; no configuration is chosen from this result"])
