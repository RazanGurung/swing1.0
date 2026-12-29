"""One bounded, idempotent economics tick. Reads producers read-only; writes only this lab's own database, reports and publication directory.

Causality: an opportunity's stored estimate is created when it is first seen, from models fitted ONLY on opportunities that had already matured; a decision's own outcome never reaches its own estimate.
Proposal files are written only in modes that allow requests, and only into this lab's own inbox directory (Fusion reads it; nothing here writes Fusion's database)."""
import hashlib
import json
import re
import time
from pathlib import Path

from . import accounting as ACC
from . import actions as ACT
from . import adapters as AD
from . import bias as BIAS
from . import calibration as CAL
from . import config as CFG
from . import costs as COST
from . import db as DB
from . import economics_core as EC
from . import errors as ERR
from . import evaluate as EVAL
from . import model as M
from . import opportunities as OPP
from . import payoff as PAY
from . import research as RES
from . import snapshots as SNAP

CONFIRMABLE = frozenset({"ACTUAL_CENTRAL_EXECUTION", "PROSPECTIVE_SHADOW_EXECUTION", "HISTORICAL_POSITION_REPLAY", "POSITION_SPECIFIC_SIMULATION", "CONFIRMED_SIMULATION"})
BLOCKING = re.compile(r"(GAP|MISSING|STALE|UNAVAILABLE|AMBIGUOUS|APPROXIMATE|BOUNDED|PENDING|UNRESOLVED|INCOMPLETE|UNKNOWN|UNVERIFIED)")
MARGIN_USD = 500.0


def confirmable(evidence, flags=None, pnl=None):
    """Mirrors fusion-lab correction.evidence_gate (a test asserts the sets stay equal): only confirmable evidence classes without a missing/stale/approximate flag count as execution-equivalent."""
    if pnl is None or evidence not in CONFIRMABLE:
        return False
    return not any(BLOCKING.search(str(f)) for f in (flags or []))


def timely(d,since,at):
    return d.get("provenance")=="PROSPECTIVE_SHADOW" and since <= d["registered_ms"] <= at < d["target_ms"]

class Engine:
    def __init__(self, root, home=None, clock=None, candles=None):
        self.paths = CFG.Paths(root, home)
        self.paths.ensure()
        self.clock = clock or (lambda: int(time.time() * 1000))
        self.candles = candles
        self.proto, self.proto_sha = CFG.load_protocol()
        self.db = DB.open_db(self.paths.db)
        self._freeze()

    # ---- protocol, mode -----------------------------------------------------------------------------------------------------------------------
    def _freeze(self):
        r = self.db.execute("SELECT sha256 FROM eco_protocols WHERE version=?", (self.proto["version"],)).fetchone()
        if r is None:
            with DB.tx(self.db):
                self.db.execute("INSERT INTO eco_protocols VALUES(?,?,?,?)", (self.proto["version"], self.proto_sha, DB.dump(self.proto), self.clock()))
        elif r[0] != self.proto_sha:
            raise CFG.ProtocolError("the frozen economics protocol was changed after its first use; refusing to run")

    def mode(self):
        m = DB.meta(self.db, "mode", "OBSERVE_ONLY")
        return m if m in self.proto["modes"] else "OBSERVE_ONLY"           # an unknown or corrupted mode value is treated as the safest one

    def set_mode(self, mode, actor, reason, track_a_verified=False, deployment_verified=False):
        if mode not in self.proto["modes"]:
            raise ValueError(f"unknown mode {mode}")
        if mode in ("CANARY_PAPER", "APPROVED_PAPER"):
            if self.clock() < CFG.TRACK_A_END_MS:
                raise PermissionError("Track A is still inside its protected observation window; paper influence cannot be enabled yet")
            if not (track_a_verified and deployment_verified):
                raise PermissionError("paper influence needs explicit Track A and deployment verification; the date alone is not authorisation")
        with DB.tx(self.db):
            DB.set_meta(self.db, "mode", mode)
            self.db.execute("INSERT INTO eco_mode_log VALUES(?,?,?,?)", (self.clock(), mode, actor, reason))
        return mode

    def incident(self, kind, ref, detail):
        with DB.tx(self.db):
            self.db.execute("INSERT INTO eco_incidents(at_ms,kind,ref,detail) VALUES(?,?,?,?)", (self.clock(), kind, ref, str(detail)[:500]))

    # ---- one tick ------------------------------------------------------------------------------------------------------------------------------
    def tick(self):
        now, mode = self.clock(), self.mode()
        with DB.tx(self.db):
            run_id = self.db.execute("INSERT INTO eco_runs(started_ms,mode,status) VALUES(?,?,?)", (now, mode, "RUNNING")).lastrowid
        out = dict(mode=mode, fusion="UNAVAILABLE", candles="UNAVAILABLE")
        try:
            try:
                state = AD.fusion_state(self.paths)
                decisions = AD.fusion_decisions(self.paths)
                outcomes = AD.fusion_outcomes(self.paths)
                out["fusion"] = "OK"
            except (AD.SourceUnavailable, Exception) as e:
                if not isinstance(e, AD.SourceUnavailable) and "sqlite3" not in type(e).__module__:
                    raise
                self.incident("FUSION_UNAVAILABLE", None, f"{type(e).__name__}: {e}")
                decisions, outcomes, state = [], {}, None
            if self.candles is None:
                try:
                    self.candles = AD.ReplayCandles(self.paths)
                except AD.SourceUnavailable as e:
                    self.incident("CANDLES_UNAVAILABLE", None, e)
            out["candles"] = "OK" if self.candles is not None else "UNAVAILABLE"
            if state is not None:
                out.update(self._register(decisions, state, now))
                out.update(self._mature(decisions, outcomes, state, now))
                out.update(self._learn(decisions, outcomes, state, now))
            out.update(self._health_summary())
            status = "OK"
        except Exception as e:                                                  # a failed tick records the failure and changes nothing else
            status = "FAILED"
            out["error"] = f"{type(e).__name__}: {e}"
            self.incident("TICK_FAILED", str(run_id), out["error"])
        with DB.tx(self.db):
            self.db.execute("UPDATE eco_runs SET finished_ms=?, status=?, detail=? WHERE run_id=?", (self.clock(), status, DB.dump(out), run_id))
        try:
            from . import publish as PUB
            PUB.publish(self)
        except Exception as e:
            self.incident("PUBLISH_FAILED", None, e)
            out["publish_error"] = str(e)
        out["status"] = status
        return out

    # ---- 1. opportunity registry and decision-time snapshots ---------------------------------------------------------------------------------
    def _register(self, decisions, state, now):
        new_opp = new_snap = 0
        with DB.tx(self.db):
            for d in decisions:
                oid = OPP.opportunity_id(d["asset"], d["slot"], self.proto["incumbent"]["horizon_bars"])
                prov = OPP.provenance_class(dict(provenance=d["provenance"], registered_ms=d["registered_ms"], decision_cutoff_ms=d["target_ms"]))
                if not self.db.execute("SELECT 1 FROM eco_opportunities WHERE opp_id=?", (oid,)).fetchone():
                    self.db.execute("INSERT INTO eco_opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (oid, d["asset"], d["slot"], d["target_ms"], self.proto["incumbent"]["horizon_bars"], now, OPP.classify_state(d), prov,
                                                                                                         d["decision_id"], d["portfolio_id"], d["policy_id"], "fusion-v1"))
                    new_opp += 1
                if d["portfolio_id"] != state["primary"]:
                    continue
                snap = SNAP.build(d, d["inputs"], d["usage"], proto_digest=state["protocol_sha"], policy_digest=hashlib.sha256(DB.dump(state["policies"].get(d["policy_id"], {})).encode()).hexdigest())
                if not self.db.execute("SELECT 1 FROM eco_snapshots WHERE digest=?", (snap["digest"],)).fetchone():
                    self.db.execute("INSERT INTO eco_snapshots VALUES(?,?,?,?,?,?,?,?)", (snap["digest"], oid, d["decision_id"], now, snap["replay_class"], int(snap["complete"]), DB.dump(snap["missing"]), DB.dump(snap["body"])))
                    new_snap += 1
                for kind, val in (("p_fused", d.get("p_fused")), ("p_adjusted", d.get("p_adjusted")), ("central_p", d.get("central_p"))):
                    if val is not None:
                        self.db.execute("INSERT OR IGNORE INTO eco_forecasts VALUES(?,?,?,?,?)", (oid, kind, val, "fusion", now))
                for m, p in (d.get("originals") or {}).items():
                    self.db.execute("INSERT OR IGNORE INTO eco_forecasts VALUES(?,?,?,?,?)", (oid, "member", p, m, now))
        return dict(opportunities_new=new_opp, snapshots_new=new_snap)

    # ---- 2. outcomes ---------------------------------------------------------------------------------------------------------------------------
    def _primary(self, decisions, state):
        seen = {}
        for d in decisions:
            if d["portfolio_id"] == state["primary"] and d.get("p_adjusted") is not None and d.get("sigma_8h"):
                seen.setdefault(OPP.opportunity_id(d["asset"], d["slot"], self.proto["incumbent"]["horizon_bars"]), d)
        return seen

    def _mature(self, decisions, outcomes, state, now):
        bar, h = self.proto["incumbent"]["bar_ms"], self.proto["incumbent"]["horizon_bars"]
        matured = 0
        prim = self._primary(decisions, state)
        with DB.tx(self.db):
            for oid, d in prim.items():
                if self.db.execute("SELECT 1 FROM eco_outcomes WHERE opp_id=?", (oid,)).fetchone() or d["target_ms"] + h * bar + 60_000 > now:
                    continue
                side = 1 if d["p_adjusted"] > 0.5 else -1 if d["p_adjusted"] < 0.5 else 0
                co = AD.candle_outcome(self.candles, d["asset"], d["target_ms"], h, bar) if (self.candles is not None and side) else None
                oc = outcomes.get(d["decision_id"], {})
                ex = oc.get("EXECUTED") or oc.get("NO_TRADE_ALT")
                pnl, ev, flags = (ex["pnl"], ex["evidence"], (ex.get("flags") or (ex.get("body") or {}).get("flags") or [])) if ex else (None, None, [])
                complete = confirmable(ev, flags, pnl)
                if co is None and not ex:
                    continue                                                         # nothing observable yet; try again next tick (never imputed)
                r_dir = (side * co["ret"]) if co else None
                self.db.execute("INSERT INTO eco_outcomes VALUES(?,?,?,?,?,?,?,?,?)", (oid, now, r_dir, (None if r_dir is None else int(r_dir > 0)), pnl if complete else None, int(complete),
                                                                                         ev or ("LEVEL_1_CANDLE" if co else "NONE"), DB.dump(flags), DB.dump(dict(candle=co, execution_pnl_unconfirmed=(None if complete else pnl),
                                                                                                                      execution_cost=(dict(fees_usd=ex.get("fees_usd"), slippage_usd=ex.get("slippage_usd"), margin_usd=ex.get("margin_usd"), leverage=ex.get("leverage"))
                                                                                                                                      if complete and oc.get("EXECUTED") is ex and ex.get("status") == "SETTLED" else None)))))
                matured += 1
        return dict(matured_new=matured)

    # ---- 3. learning ---------------------------------------------------------------------------------------------------------------------------
    def _samples(self, decisions, state):
        """Independent matured samples (one per opportunity) in time order, with the decision-time estimate inputs."""
        prim = self._primary(decisions, state)
        rows = []
        for r in self.db.execute("SELECT o.opp_id,o.r_dir,o.complete,o.realized_net_usd,o.direction_correct,o.body FROM eco_outcomes o WHERE o.r_dir IS NOT NULL"):
            d = prim.get(r["opp_id"])
            if d is None:
                continue
            side = 1 if d["p_adjusted"] > 0.5 else -1
            rows.append(dict(opp=r["opp_id"], time=d["target_ms"], asset=d["asset"], regime=d.get("regime"), p_adj=d["p_adjusted"], side=side, sigma_8h=d["sigma_8h"], cost=d["cost"], r_dir=r["r_dir"],
                             complete=bool(r["complete"]), pnl=r["realized_net_usd"], body=(json.loads(r["body"]) if r["body"] else {}), direction_correct=bool(r["direction_correct"]), decision=d))
        return sorted(rows, key=lambda s: s["time"])

    def _learn(self, decisions, outcomes, state, now):
        samples = self._samples(decisions, state)
        cal_p, pay_p = self.proto["calibration"], self.proto["payoff"]
        mps = self.proto["incumbent"]["move_per_sigma"]
        cal = CAL.select([(s["time"], (s["p_adj"] if s["side"] == 1 else 1 - s["p_adj"]), 1 if s["r_dir"] > 0 else 0) for s in samples], cal_p, self.proto["incumbent"]["bar_ms"])
        last = self.db.execute("SELECT params,n,method FROM eco_calibration ORDER BY model_id DESC LIMIT 1").fetchone()
        if last is None or last["n"] != cal["model"]["n"] or last["method"] != cal["model"]["method"]:
            with DB.tx(self.db):
                self.db.execute("INSERT INTO eco_calibration(created_ms,method,status,n,params,evidence) VALUES(?,?,?,?,?,?)", (now, cal["model"]["method"], cal["status"], cal["model"]["n"], DB.dump(cal["model"]["params"]), DB.dump(cal["evidence"])))
        obs = [dict(asset=s["asset"], regime=s["regime"], direction=s["side"], z=s["r_dir"] / (mps * s["sigma_8h"])) for s in samples]
        pooled = PAY.estimate(obs, dict(asset="*", regime=None, direction=1), pay_p)
        params, notes = EVAL.params_from_models(cal["model"], pooled)
        pairs = []
        for s in samples:
            ec = (s["body"] or {}).get("execution_cost")
            if ec:
                pr = COST.pair(s["cost"], s["decision"].get("spread"), ec.get("fees_usd"), ec.get("slippage_usd"), ec.get("margin_usd"), ec.get("leverage"))
                if pr:
                    pairs.append(pr)
                    s["cost_pair"] = pr
        cost_est = COST.estimate(pairs, self.proto)
        if cost_est["status"] == "COST_BIAS_DETECTED":
            params = dict(params, cost_scale=cost_est["scale"])
        last_c = self.db.execute("SELECT status,n FROM eco_costs ORDER BY est_id DESC LIMIT 1").fetchone()
        if last_c is None or (last_c["status"], last_c["n"]) != (cost_est["status"], cost_est["n"]):
            with DB.tx(self.db):
                self.db.execute("INSERT INTO eco_costs(at_ms,status,n,body) VALUES(?,?,?,?)", (now, cost_est["status"], cost_est["n"], DB.dump(cost_est)))
        cal_rep = CAL.report([(s["time"], (s["p_adj"] if s["side"] == 1 else 1 - s["p_adj"]), 1 if s["r_dir"] > 0 else 0) for s in samples], None, cal_p)
        # causal per-opportunity estimates for every primary decision not yet estimated (incumbent reproduction + current economics params)
        est_new = 0
        prim = self._primary(decisions, state)
        matured_ids = {s["opp"] for s in samples}
        with DB.tx(self.db):
            for oid, d in prim.items():
                if self.db.execute("SELECT 1 FROM eco_estimates WHERE opp_id=? AND policy='incumbent'", (oid,)).fetchone():
                    continue
                side = 1 if d["p_adjusted"] > 0.5 else -1
                inc = EC.economics_ev_unit(d["p_adjusted"], side, d["sigma_8h"], d["cost"], mps, {})
                issued = max(now, int(time.time()*1000))
                live_estimate = oid not in matured_ids and timely(d,self.db.execute("SELECT min(started_ms) FROM eco_runs").fetchone()[0],issued)
                ec_params = params if live_estimate else dict(EC.DEFAULTS)         # never fit and score on the same opportunity: an already-matured one gets no 'prediction'
                eco = EC.economics_ev_unit(d["p_adjusted"], side, d["sigma_8h"], d["cost"], mps, ec_params)
                be = EC.break_even_probability(inc["win_return"], inc["loss_return"], d["cost"])
                ctxt = dict(support=cal["model"]["n"], calibration=cal["model"]["method"], payoff_level=pooled.get("level"), fallback="incumbent defaults" if ec_params == dict(EC.DEFAULTS) else None)
                self.db.execute("INSERT INTO eco_estimates(opp_id,policy,at_ms,body) VALUES(?,?,?,?)", (oid, "incumbent", now, DB.dump(dict(inc, break_even_p=be, units="return per unit notional", method="fusion-incumbent", evidence="DECISION_TIME", **ctxt))))
                self.db.execute("INSERT INTO eco_estimates(opp_id,policy,at_ms,body) VALUES(?,?,?,?)", (oid, "economics_calibrated", issued, DB.dump(dict(eco, params=ec_params, units="return per unit notional", method=EC.VERSION, evidence="DECISION_TIME" if live_estimate else "HISTORICAL_RECONSTRUCTION", **ctxt))))
                est_new += 1
        # error attribution + mistake memory + bias
        recs, opps = [], []
        for s in samples:
            e = self.db.execute("SELECT body FROM eco_estimates WHERE opp_id=? AND policy='incumbent'", (s["opp"],)).fetchone()
            if e is None:
                continue
            b = json.loads(e["body"])
            real_net = s["r_dir"] - s["cost"]
            cp = s.get("cost_pair")
            recs.append(ERR.error_record(dict(ev_unit=b["ev_unit"], p_dir=b["p_dir"], win_return=b["win_return"], loss_return=b["loss_return"], sigma_8h=s["sigma_8h"], cost=(cp["predicted_explicit"] if cp else None)),
                                         dict(net_unit=real_net, direction_correct=s["direction_correct"], win_return=(s["r_dir"] if s["r_dir"] > 0 else None), loss_return=(-s["r_dir"] if s["r_dir"] < 0 else None),
                                              cost=(cp["realised_explicit"] if cp else None))))
        for oid, d in prim.items():
            o = self.db.execute("SELECT * FROM eco_outcomes WHERE opp_id=?", (oid,)).fetchone()
            opps.append(dict(id=oid, matured=o is not None, complete=bool(o and o["complete"]), pnl_usd=(o["realized_net_usd"] if o and o["complete"] else None),
                             direction_correct=(None if not o or o["direction_correct"] is None else bool(o["direction_correct"])), asset=d["asset"]))
        bias = BIAS.assess(opps, self.proto["bias"])
        pats = ERR.detect_patterns(recs, self.proto["payoff"], cal_rep, pooled, bias["verdict"])
        mem = ERR.MistakeMemory(self._pattern_rows())
        with DB.tx(self.db):
            for p in pats:
                known = p["pattern"] in mem.patterns
                mem.observe(p, now)
                self.db.execute("INSERT INTO eco_pattern_events(pattern,at_ms,kind,body) VALUES(?,?,?,?)", (p["pattern"], now, "OBSERVED" if known else "FIRST_OBSERVED", DB.dump(p)))
        research = self._research(decisions, state, samples, cal, pooled, params, mem, pats, now, cost_est)
        research.update(self._actions(prim, params, state, now))
        research.update(self._compare(prim, samples, state, now))
        return dict(estimates_new=est_new, samples=len(samples), cost_pairs=len(pairs), cost_status=cost_est["status"], calibration=cal["status"], patterns=len(pats), bias=bias["verdict"], **research)

    # ---- 3b. joint action evaluation at decision time ------------------------------------------------------------------------------------------
    def _actions(self, prim, params, state, now):
        """For every primary decision seen, the best joint action (no trade / long / short x leverage x margin, 20x ceiling) under the CURRENT economics parameters, stored once with the decision-time
        inputs. It is research evidence about what the economics layer would prefer; it changes no portfolio and is never executed. Capital is Fusion's declared initial equity (an assumption, recorded)."""
        capital = float((state.get("protocol") or {}).get("account", {}).get("initial_equity_usd") or 10_000.0)
        mps = self.proto["incumbent"]["move_per_sigma"]
        done = 0
        with DB.tx(self.db):
            for oid, d in prim.items():
                if self.db.execute("SELECT 1 FROM eco_actions WHERE opp_id=?", (oid,)).fetchone():
                    continue
                opp = dict(p_adj=d["p_adjusted"], sigma_8h=d["sigma_8h"], cost=d["cost"], move_per_sigma=mps)
                r = ACT.best(opp, capital, params)
                body = dict(best=r["best"], no_trade=r["no_trade"], considered=r["considered"], any_positive_ev=r["any_positive_ev"], top=r["top"], params=params, capital_usd=capital, capital_basis="initial equity declared by the Fusion protocol",
                            fusion_action=d["action"], max_leverage=ACT.MAX_LEVERAGE)
                self.db.execute("INSERT INTO eco_actions VALUES(?,?,?)", (oid, now, DB.dump(body)))
                done += 1
        return dict(actions_new=done)

    # ---- 3c. matched comparisons (Level-1, unit notional, predicted cost; never VALIDATED) ---------------------------------------------------------
    def _compare(self, prim, samples, state, now):
        """The economics-calibrated policy and each challenger against the unchanged incumbent on the SAME matured opportunities, split into opportunities first seen before and after the subject existed
        (retrospective vs prospective-shadow). Both use candle evidence at a fixed unit notional net of the predicted cost, so the best verdict is PRELIMINARY_IMPROVEMENT by construction."""
        matured = {s["opp"]: s["r_dir"] for s in samples}
        edge = lambda d: d["edge"] if d.get("edge") is not None else abs(d["p_adjusted"] - 0.5)
        min_edge = lambda d: d["min_edge"] if d.get("min_edge") is not None else state["policies"].get(d["policy_id"], {}).get("min_edge", 0.02)
        first = {r["opp_id"]: r["first_seen_ms"] for r in self.db.execute("SELECT opp_id,first_seen_ms FROM eco_opportunities")}
        subjects = []
        t0 = self.db.execute("SELECT min(started_ms) FROM eco_runs").fetchone()[0] or now
        est_eco = {r["opp_id"]: json.loads(r["body"]) for r in self.db.execute("SELECT opp_id,body FROM eco_estimates WHERE policy='economics_calibrated'")}
        subjects.append(("economics_calibrated", t0, lambda oid, d: est_eco.get(oid, {}).get("ev_unit", -1) > 0 and edge(d) >= min_edge(d)))
        for c in self.db.execute("SELECT challenger_id,created_ms,body FROM eco_candidates"):
            ch = json.loads(c["body"])["changes"]
            new = {k: v[1] for k, v in ch.items()}

            def trade(oid, d, new=new):
                p = {k: v for k, v in new.items() if k in EC.DEFAULTS}
                ev = EC.economics_ev_unit(d["p_adjusted"], d.get("side") or (1 if d["p_adjusted"] > 0.5 else -1), d["sigma_8h"], d["cost"], self.proto["incumbent"]["move_per_sigma"], p)["ev_unit"]
                return ev > 0 and abs(d["p_adjusted"] - 0.5) >= new.get("min_edge", min_edge(d))
            subjects.append((c["challenger_id"], c["created_ms"], trade))
        out = 0
        issued_at = dict(self.db.execute("SELECT opp_id,at_ms FROM eco_estimates WHERE policy='economics_calibrated'"))
        for name, since, trade_of in subjects:
            def prospective(oid):
                return name == "economics_calibrated" and est_eco.get(oid,{}).get("evidence") == "DECISION_TIME" and timely(prim[oid],since,issued_at[oid])
            for cls, pick in (("HISTORICAL_RECONSTRUCTION", lambda oid: not prospective(oid)), ("PROSPECTIVE_SHADOW_LEVEL1", lambda oid: prospective(oid))):
                sub = {k: v for k, v in prim.items() if pick(k)}
                inc, chal = {}, {}
                for oid, d in sub.items():
                    r = matured.get(oid)
                    if r is None:
                        continue
                    inc_trade = d["ev_unit"] is not None and d["ev_unit"] > 0 and edge(d) >= min_edge(d)
                    inc[oid] = ACC.policy_row(d["target_ms"], inc_trade, r, d["cost"])
                    chal[oid] = ACC.policy_row(d["target_ms"], bool(trade_of(oid, d)), r, d["cost"])
                weeks = max(0.0, (now - since) / (7 * 86_400_000))
                rep = EVAL.compare(inc, chal, self.proto, cls, prospective_weeks=weeks, comparisons=len(subjects))
                rep["basis"] = "Level-1 candle evidence, fixed unit notional at 1x, net of the predicted cost; cannot be VALIDATED"
                try:
                    with DB.tx(self.db):
                        cur = self.db.execute("INSERT OR IGNORE INTO eco_comparisons(at_ms,subject,versus,evidence_class,matched,verdict,body) VALUES(?,?,?,?,?,?,?)",
                                              (now, name, "incumbent", cls, rep["matched"], rep["verdict"], DB.dump(rep)))
                        out += cur.rowcount
                except Exception as e:                                             # a comparison problem is an incident, never a silent change
                    self.incident("COMPARISON_FAILED", name, e)
        return dict(comparisons_new=out)

    def _pattern_rows(self):
        rows = {}
        for r in self.db.execute("SELECT pattern,at_ms,kind,body FROM eco_pattern_events ORDER BY event_id"):
            b = json.loads(r["body"])
            cur = rows.setdefault(r["pattern"], dict(pattern=r["pattern"], first_ms=r["at_ms"], latest_ms=r["at_ms"], independent=0, statistic=None, attempts=[], resolved=False))
            if r["kind"] in ("OBSERVED", "FIRST_OBSERVED"):
                cur.update(latest_ms=r["at_ms"], independent=max(cur["independent"], b.get("independent", 0)), statistic=b.get("statistic"))
            elif r["kind"] == "ATTEMPT":
                cur["attempts"].append(b)
        return list(rows.values())

    # ---- 4. research: hypotheses, dependency check, challengers, evaluation, proposals -------------------------------------------------------
    def _research(self, decisions, state, samples, cal, pooled, params, mem, pats, now, cost_est=None):
        ch = self.proto["challengers"]
        active = self.db.execute("""SELECT count(*) FROM eco_candidates c WHERE NOT EXISTS(SELECT 1 FROM eco_candidate_events e WHERE e.challenger_id=c.challenger_id AND e.state IN ('REJECTED_INEFFECTIVE','REJECTED','RETIRED','EXPIRED'))""").fetchone()[0]
        primary_params = state["policies"].get(next((p["policy_id"] for p in state["portfolios"] if p["portfolio_id"] == state["primary"]), ""), {})
        current = EC.economics_params(primary_params)
        current["shrink_k"] = primary_params.get("shrink_k", 1.0)
        hyps = RES.hypotheses_from(pats, cal["model"], pooled, (cost_est["bias"] if cost_est and cost_est["status"] == "COST_BIAS_DETECTED" else None), current)
        recs = [self._dep_record(d) for d in decisions if d["portfolio_id"] == state["primary"] and d.get("p_adjusted") is not None]
        made = rejected = 0
        mode = self.mode()
        for h in hyps:
            if self.db.execute("SELECT 1 FROM eco_candidates WHERE digest=?", (self._spec(h, state, primary_params, now)["digest"],)).fetchone():
                continue
            spec = self._spec(h, state, primary_params, now)
            fam_attempts = self.db.execute("SELECT count(*) FROM eco_candidates WHERE family=?", (spec["family"],)).fetchone()[0]
            if fam_attempts >= ch["max_attempts_per_family"] or active >= ch["max_active"]:
                continue
            dep = RES.dependency_check(recs, h["changes"])
            with DB.tx(self.db):
                self.db.execute("INSERT INTO eco_candidates VALUES(?,?,?,?,?)", (spec["challenger_id"], spec["digest"], spec["family"], now, DB.dump(spec)))
                self.db.execute("INSERT INTO eco_pattern_events(pattern,at_ms,kind,body) VALUES(?,?,?,?)", (h["pattern"], now, "ATTEMPT", DB.dump(dict(family=spec["family"], changes=h["changes"], result=("INEFFECTIVE" if dep["verdict"] == RES.INEFFECTIVE else "REGISTERED")))))
                self.db.execute("INSERT INTO eco_candidate_events(challenger_id,at_ms,state,reason,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, "HYPOTHESIS", spec["hypothesis"], None))
                self.db.execute("INSERT INTO eco_experiments(challenger_id,at_ms,kind,evidence_class,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, "DEPENDENCY_CHECK", "RECORDED_DECISIONS", DB.dump(dep)))
                if dep["verdict"] == RES.INEFFECTIVE:
                    self.db.execute("INSERT INTO eco_candidate_events(challenger_id,at_ms,state,reason,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, "REJECTED_INEFFECTIVE", "; ".join(r for r, _ in dep["reasons"])[:400], DB.dump(dep)))
                    rejected += 1
                    continue
            made += 1
            active += 1
            wf = EVAL.walk_forward([dict(time=s["time"], asset=s["asset"], regime=s["regime"], p_adj=s["p_adj"], side=s["side"], sigma_8h=s["sigma_8h"], cost=s["cost"], r_dir=s["r_dir"]) for s in samples], self.proto)
            with DB.tx(self.db):
                self.db.execute("INSERT INTO eco_experiments(challenger_id,at_ms,kind,evidence_class,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, "WALK_FORWARD", "HISTORICAL_RECONSTRUCTION", DB.dump(wf)))
                verdict = (wf.get("comparison") or {}).get("verdict", wf.get("status"))
                nxt = "WALK_FORWARD_PASSED" if verdict in ("PRELIMINARY_IMPROVEMENT",) else ("AWAITING_EVIDENCE" if verdict in ("INSUFFICIENT_EVIDENCE", "NO_MEASURABLE_CHANGE", "INCONCLUSIVE") else "WALK_FORWARD_FAILED")
                self.db.execute("INSERT INTO eco_candidate_events(challenger_id,at_ms,state,reason,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, nxt, f"walk-forward verdict {verdict}", None))
            if mode in ("PROSPECTIVE_CHALLENGER", "CANARY_PAPER", "APPROVED_PAPER") and nxt == "WALK_FORWARD_PASSED" and self.proto["modes"][mode]["writes_requests"]:
                self._write_proposal(spec, len(samples), now)
        return dict(hypotheses=len(hyps), challengers_new=made, challengers_rejected_ineffective=rejected)

    def _spec(self, h, state, primary_params, now):
        parent = next((p["policy_id"] for p in state["portfolios"] if p["portfolio_id"] == state["primary"]), "primary@1")
        digest = hashlib.sha256(DB.dump(primary_params).encode()).hexdigest()
        return RES.challenger_spec(h, parent, digest, dict(pattern=h["pattern"]), now, self.proto)

    def _write_proposal(self, spec, independent, now):
        doc = RES.proposal_document(spec, independent, now)
        d = self.paths.publish / "research-inbox"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{doc['proposal_id']}.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(f)
        with DB.tx(self.db):
            self.db.execute("INSERT OR IGNORE INTO eco_promotion_refs(challenger_id,proposal_id,state,at_ms,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], doc["proposal_id"], "PROPOSED", now, None))
            self.db.execute("INSERT OR IGNORE INTO eco_candidate_events(challenger_id,at_ms,state,reason,body) VALUES(?,?,?,?,?)", (spec["challenger_id"], now, "PROPOSAL_WRITTEN", doc["proposal_id"], None))

    @staticmethod
    def _dep_record(d):
        return dict(action=d["action"], no_trade_reason=d.get("no_trade_reason"), p_fused=d.get("p_fused"), uncertainty=d.get("uncertainty"), p_adjusted=d.get("p_adjusted"), sigma_8h=d.get("sigma_8h"),
                    cost=d.get("cost"), edge=d.get("edge"), min_edge=d.get("min_edge"), side=d.get("side"), move_per_sigma=0.8)

    def _health_summary(self):
        return dict(incidents=self.db.execute("SELECT count(*) FROM eco_incidents").fetchone()[0])
