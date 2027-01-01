"""The historical replay runner: the real Fusion decision pipeline driven by a deterministic virtual clock over point-in-time candles, in an ISOLATED Fusion database per experiment.

What is reused unmodified: Fusion's `decide` (22 stages), its `Engine.record`, `portfolio` ledger and position manager, the six forecast members (Track B ML and structure engines, via
members.py), the position-specific simulator and Central's pinned mechanics where marks and books exist. What the runner adds is only the historical plumbing: the clock, the point-in-time
view, evidence-level selection and the LEVEL_1 bounded settlement for periods that have candles only.

Evidence is never upgraded: a decision made from candle-derived market evidence is LEVEL_1_CANDLE, its outcome is an interval (bounded.py) and can never confirm a correction. Engine
recommendations that have no point-in-time record for a historical slot are reported MISSING and Fusion takes its documented fallbacks; nothing is back-filled from today's state.
Frozen Central's historical decisions are not reproducible without Central's own state: they are UNAVAILABLE unless recorded inputs exist (Mode B parity), never approximated."""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from . import bounded as BD
from . import config as C
from . import db as DB
from .access import PointInTime
from .clock import VirtualClock

B = C.BAR_MS
DECIDE_OFFSET_MS = 40 * 60_000                 # Fusion's observer runs inside the 30 minute window that opens when the forecasts are issued (close + 30 min)
ENGINES = ("regime", "weighting", "risk", "execution", "rehabilitation")
L1, L3 = "LEVEL_1_CANDLE", "LEVEL_3_EXECUTION"
CONFIRMABLE = ("ACTUAL_CENTRAL_EXECUTION", "HISTORICAL_POSITION_REPLAY", "POSITION_SPECIFIC_SIMULATION")      # never PROSPECTIVE_SHADOW_EXECUTION: a replay is not prospective
BLOCKING = ("GAP", "MISSING", "STALE", "UNAVAILABLE", "AMBIGUOUS", "APPROXIMATE", "BOUNDED", "PENDING", "UNRESOLVED", "INCOMPLETE", "UNKNOWN", "UNVERIFIED")


class ReplayError(Exception):
    pass


class _Result:
    """Duck-typed settlement result for PF.settle (the fields the simulator's result exposes)."""

    def __init__(self, status, net, bounds, entry_ms, exit_ms, entry_px, exit_px, flags, evidence):
        self.status, self.net_pnl_usd, self.gross_pnl_usd = status, net, net
        self.fees_usd = self.funding_usd = self.slippage_usd = None
        self.entry_px, self.exit_px, self.entry_ms, self.exit_ms = entry_px, exit_px, entry_ms, exit_ms
        self.exit_reason, self.mfe_usd, self.mae_usd = "HORIZON_CLOSE_BOUNDED", None, None
        self.liquidated = status == "LIQUIDATED"
        self.evidence, self.flags, self.bounds = evidence, flags, bounds

    def to_dict(self):
        return dict(status=self.status, net_pnl_usd=self.net_pnl_usd, bounds=self.bounds, evidence=self.evidence, flags=self.flags)


class Experiment:
    def __init__(self, paths, sources, protocol, proto_sha, kit, replay_db, exp_id, root, forecast_provider, assets=("BTC", "ETH"), portfolios=None, seed=0, kind="BASELINE"):
        self.paths, self.sources, self.proto, self.proto_sha, self.kit = paths, sources, protocol, proto_sha, kit
        self.rdb, self.exp_id, self.root, self.provider, self.assets, self.seed, self.kind = replay_db, exp_id, Path(root), forecast_provider, tuple(assets), seed, kind
        self.now = 0
        self.fc, self.level = {}, {}
        self.eng = kit.engine.Engine(self.root, paths.home, clock=lambda: self.now)
        self.portfolio_ids = portfolios
        self.delay = protocol["availability"]["candle_available_delay_ms"]
        self.horizon_bars = self.eng.proto["decision"]["horizon_bars"]
        self.stats = dict(decisions=0, trades=0, settled=0, forecasts_unavailable=0, level1=0, level3=0)
        self._register()

    # ---- bookkeeping --------------------------------------------------------------------------------------------------------------
    def _register(self):
        gen = getattr(self.sources.candles, "generation", None) or (self.sources.candles.pin() if hasattr(self.sources.candles, "pin") else {})
        self.generation = gen
        body = dict(kind=self.kind, assets=self.assets, seed=self.seed, generation=gen.get("id"), fusion_protocol=self.eng.proto_sha, decide_offset_ms=DECIDE_OFFSET_MS)
        row = self.rdb.execute("SELECT config_digest FROM rp_experiments WHERE experiment_id=?", (self.exp_id,)).fetchone()
        if row is None:
            with DB.tx(self.rdb):
                self.rdb.execute("INSERT INTO rp_experiments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (self.exp_id, None, self.kind, None, None, None, None, None, C.digest(body), "[]", None, None, None, None, None, None, None, None, self.seed,
                                  "HISTORICAL_REPLAY", self.proto_sha, 0, C.dump(body)))
        elif row[0] != C.digest(body):
            raise ReplayError("this experiment id already exists with a different configuration or input generation; use a new id (an experiment is immutable)")

    def _event(self, state, detail=None):
        seq = (self.rdb.execute("SELECT coalesce(max(seq),0) FROM rp_experiment_events WHERE experiment_id=?", (self.exp_id,)).fetchone()[0]) + 1
        self.rdb.execute("INSERT INTO rp_experiment_events VALUES(?,?,?,?,?)", (self.exp_id, seq, self.now, state, C.dump(detail) if detail is not None else None))

    # ---- evidence -----------------------------------------------------------------------------------------------------------------
    def _market(self, pit, asset, now):
        """(market dict, evidence level). LEVEL_3 only when marks and an order-book quote exist at `now`; otherwise a candle-derived estimate that says so."""
        mk = None
        if self.paths.feed_db.is_file() and self.paths.events_db.is_file():
            try:
                with self.sim.feeds(self.paths.feed_db, self.paths.events_db) as (feed, books):
                    mk = self.kit.cv.market(feed, books, self.sim.mech, asset, now, self.eng.proto)
            except (sqlite3.Error, OSError):                # a store that is missing or unreadable means no execution-grade evidence, which is a legitimate LEVEL_1 state
                mk = None
        if mk and mk.get("sigma_1h") and mk.get("bid") and mk.get("ask") and mk.get("maximum"):
            return mk, L3
        bars = pit.candles(asset, "4h")[-61:]
        closes = [b["c"] for b in bars]
        rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
        out = dict(samples=len(rets), sigma_1h=None, mark=None, maximum=None, mark_ms=None, funding_rate=None, bid=None, ask=None, capacity=None,
                   reason="candle-derived estimate: no marks or order-book quote at the decision time", source="CANDLE_ESTIMATE")
        if len(rets) >= self.eng.proto["decision"]["min_market_samples"]:
            m = sum(rets) / len(rets)
            sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
            slip = self.proto["candle_outcome"]["slippage"]
            out.update(sigma_1h=sd / 2.0, mark=closes[-1], maximum=C.MAX_LEVERAGE, bid=closes[-1] * (1 - slip), ask=closes[-1] * (1 + slip), reason=None,
                       maximum_source="PROTOCOL_CEILING (the venue's historical maximum leverage is not recorded)")
        return out, L1

    def _inputs(self, asset):
        A = self.kit.adapters
        why = "no point-in-time recommendation exists for this historical decision"
        out = {n: A.Input(n, A.MISSING, why) for n in ENGINES}
        out["rehabilitation"].data = dict(levels={m: "UNAVAILABLE" for m in self.eng.proto["decision"]["model_members"]})
        return out

    # ---- events -------------------------------------------------------------------------------------------------------------------
    def _on_forecast(self, clk, e):
        slot = int(e["key"])
        self.now = clk.now
        pit = PointInTime(self.sources, (slot + 1) * B + self.delay, self.proto, self.exp_id)
        self.fc[(e["asset"], slot)] = self.provider.forecast(pit, e["asset"], slot)

    def _on_decide(self, clk, e):
        asset, slot = e["asset"], int(e["key"])
        now = self.now = clk.now
        pit = PointInTime(self.sources, now, self.proto, self.exp_id)
        fc = self.fc.get((asset, slot)) or {}
        forecasts = fc.get("p")
        if forecasts is None:
            self.stats["forecasts_unavailable"] += 1
        market, level = self._market(pit, asset, now)
        self.level[(asset, slot)] = level
        self.stats["level1" if level == L1 else "level3"] += 1
        target = (slot + 2) * B
        ctx = dict(asset=asset, slot=slot, target_ms=target, now=now, issued_ms=None, forecasts=forecasts, central=None, inputs=self._inputs(asset), market=market, knowledge=None)
        corr, skill = {}, {}
        for p in self.eng.active_portfolios():
            if self.portfolio_ids and p["portfolio_id"] not in self.portfolio_ids:
                continue
            if self.eng.db.execute("SELECT 1 FROM fusion_decisions WHERE portfolio_id=? AND asset=? AND slot=?", (p["portfolio_id"], asset, slot)).fetchone():
                continue                                                         # resume: a decision is made once
            params = self.eng.params(p["policy_id"])
            with self.kit.database.tx(self.eng.db):
                c2 = dict(ctx, portfolio=self.kit.PF.portfolio_state(self.sim, self.eng.db, p["portfolio_id"], p["initial_equity_usd"], self.eng.proto["account"]["base_margin_usd"]), correlation=corr, regime_skill=skill)
                rec = self.kit.pipeline.decide(c2, p["policy_id"], params, self.eng.proto, p["portfolio_id"])
                if rec["leverage"] > C.MAX_LEVERAGE:
                    raise ReplayError("a decision exceeded the 20x ceiling; refusing to record it")
                self.eng.record(rec, now)
                pid = self.kit.PF.open_position(self.sim, self.eng.db, rec, dict(initial=p["initial_equity_usd"]), now, self.eng.proto) if rec["action"] == "TRADE" else None
            self.stats["decisions"] += 1
            self.stats["trades"] += pid is not None
            maturity = target + self.horizon_bars * B
            with DB.tx(self.rdb):
                self.rdb.execute("INSERT OR IGNORE INTO rp_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (self.exp_id, p["portfolio_id"], rec["decision_id"], asset, slot, now, slot * B, (slot + 1) * B + self.delay, now, (slot + 1) * B, maturity + self.delay,
                                  json.dumps(fc.get("versions") or {}, sort_keys=True), None, rec["action"], rec["side"], int(rec["leverage"]), rec["margin_usd"], level, rec["no_trade_reason"],
                                  C.dump(dict(p_fused=rec["p_fused"], regime=rec["regime"], provenance="HISTORICAL_REPLAY", forecast_status=fc.get("status"), member_versions=fc.get("versions")))))

    def _on_maturity(self, clk, e):
        asset, slot = e["asset"], int(e["key"])
        now = self.now = clk.now
        self._settle_level1(asset, slot, now)
        if self._level(asset, slot) == L3 or self._any_level3():
            try:
                with self.sim.feeds(self.paths.feed_db, self.paths.events_db) as (feed, books):
                    market = self.sim.market(feed, books)
                    for p in self.eng.active_portfolios():
                        with self.kit.database.tx(self.eng.db):
                            unreal = self._manage_level3(p["portfolio_id"], now, market)
                            self.kit.PF.equity_point(self.sim, self.eng.db, p["portfolio_id"], p["initial_equity_usd"], now, unreal)
                        self._record_level3_outcomes(p["portfolio_id"], now)
            except Exception as ex:
                DB.incident(self.rdb, now, "LEVEL3_SETTLEMENT_FAULT", f"{asset}:{slot}", f"{type(ex).__name__}: {ex}", self.exp_id)

    def _manage_level3(self, portfolio_id, now, market):
        """Fusion's position manager (`portfolio.manage`) with ONE difference: the simulator is called with a HISTORICAL provenance, so a replayed position can never be labelled a
        prospective shadow execution. Everything else (re-simulate from the frozen spec, settle exactly once, keep unresolved positions open through the grace period) is the same
        logic, and Level-1 positions are left to the bounded settlement."""
        PF = self.kit.PF
        unreal, have = 0.0, True
        for row in PF.open_positions(self.eng.db, portfolio_id):
            if now < row["opened_ms"] or self.level.get((row["asset"], int(row["decision_id"].rsplit("-", 1)[1]))) != L3:
                continue
            try:
                r = PF.simulate_position(self.sim, row, market, now, provenance="HISTORICAL_RECONSTRUCTION")
            except Exception as ex:                                              # an infrastructure fault is an incident, never a settlement
                DB.incident(self.rdb, now, "POSITION_SIMULATION_FAULT", row["position_id"], f"{type(ex).__name__}: {ex}", self.exp_id)
                continue
            if r.status == "OPEN":
                if r.unrealized_gross_usd is None:
                    have = have and "ENTRY_PENDING" in r.flags
                else:
                    unreal += r.unrealized_gross_usd
            elif r.status == "UNRESOLVED":
                if now > row["horizon_ms"] + 86_400_000:
                    PF.settle(self.sim, self.eng.db, row, r, now)
            else:
                PF.settle(self.sim, self.eng.db, row, r, now)
        return unreal if have else None

    def _settle_level1(self, asset, slot, now):
        PF = self.kit.PF
        for p in self.eng.active_portfolios():
            for row in PF.open_positions(self.eng.db, p["portfolio_id"]):
                if row["asset"] != asset or self._level(asset, int(row["decision_id"].rsplit("-", 1)[1])) != L1:
                    continue
                if now < row["horizon_ms"] + self.delay:
                    continue
                bars = list(self.sources.candles.rows(asset, "4h", row["entry_ms"], row["horizon_ms"] - 1))
                est = BD.estimate(row["side"], row["leverage"], row["margin_usd"], C.MAX_LEVERAGE, bars, self.proto, self.horizon_bars)
                if not est.resolved:
                    continue                                                          # stays open; settled UNRESOLVED only after the grace period (never guessed)
                status = "LIQUIDATED" if est.liquidated_conservative else "SETTLED"
                res = _Result(status, est.conservative, dict(conservative=est.conservative, optimistic=est.optimistic), row["entry_ms"], row["horizon_ms"], est.entry_px, est.exit_px,
                              list(est.flags) + [f"OPTIMISTIC_PNL={est.optimistic}"], est.evidence)
                with self.kit.database.tx(self.eng.db):
                    PF.settle(self.sim, self.eng.db, row, res, now)
                    PF.equity_point(self.sim, self.eng.db, p["portfolio_id"], p["initial_equity_usd"], now, None)
                self._outcome(p["portfolio_id"], row["decision_id"], now, "SETTLED_BOUNDED", L1, None, est.conservative, est.optimistic, "CONSERVATIVE_BOUNDED_ESTIMATE", est.flags)
                self.stats["settled"] += 1

    def _record_level3_outcomes(self, portfolio_id, now):
        for r in self.eng.db.execute("SELECT p.decision_id,x.status,x.net_pnl_usd,x.evidence,x.flags FROM fusion_position_results x JOIN fusion_positions p USING(position_id) WHERE p.portfolio_id=?", (portfolio_id,)).fetchall():
            if self.rdb.execute("SELECT 1 FROM rp_outcomes WHERE experiment_id=? AND portfolio_id=? AND decision_id=?", (self.exp_id, portfolio_id, r["decision_id"])).fetchone():
                continue
            lv = self.rdb.execute("SELECT evidence_level FROM rp_decisions WHERE experiment_id=? AND portfolio_id=? AND decision_id=?", (self.exp_id, portfolio_id, r["decision_id"])).fetchone()
            if not lv or lv[0] != L3:
                continue
            ok = r["status"] in ("SETTLED", "LIQUIDATED", "NOT_FILLED")
            flags = json.loads(r["flags"] or "[]")
            confirmed = ok and r["evidence"] in CONFIRMABLE and not any(any(w in f for w in BLOCKING) for f in flags)
            self._outcome(portfolio_id, r["decision_id"], now, r["status"], L3, r["net_pnl_usd"] if confirmed else None, r["net_pnl_usd"] if ok else None, r["net_pnl_usd"] if ok else None,
                          r["evidence"] or "UNCLASSIFIED", flags)
            self.stats["settled"] += ok

    def _outcome(self, portfolio_id, decision_id, now, klass, level, confirmed, cons, opt, financial, flags):
        with DB.tx(self.rdb):
            self.rdb.execute("INSERT OR IGNORE INTO rp_outcomes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (self.exp_id, portfolio_id, decision_id, now, klass, level, confirmed, cons, opt, financial, "NOT_EVALUATED", C.dump(list(flags)), C.dump(dict(level=level))))

    # ---- driving ------------------------------------------------------------------------------------------------------------------
    def run(self, first_slot, last_slot, budget_events=1_000_000, should_yield=None, drain=True):
        """Replay decision slots [first_slot, last_slot]. Idempotent: re-running a finished range changes nothing (decisions and outcomes are written once).

        drain=True (the default, unchanged) runs the clock past the last slot until every outcome of the range has matured. drain=False stops right after the last slot's decision, so the
        positions still open then stay open in the account, and the NEXT range settles them at their own maturity times: this is what makes a range boundary invisible to the account, the
        exposure rule and the drawdown history (see stateful.py). Maturities of earlier slots that fall inside the new range are scheduled by it."""
        self.sim = self.eng.sim
        if self.sim is None:
            raise ReplayError(f"the shared simulation library is unavailable: {self.eng.sim_error}")
        clk = VirtualClock((first_slot + 1) * B, self.seed)
        clk.on("FORECAST", self._on_forecast)
        clk.on("DECISION_CUTOFF", self._on_decide)
        clk.on("OUTCOME_MATURITY", self._on_maturity)
        start = (first_slot + 1) * B
        end = (last_slot + 3 + self.horizon_bars) * B if drain else (last_slot + 1) * B + DECIDE_OFFSET_MS + 1
        for s in range(first_slot - (self.horizon_bars + 3), last_slot + 1):                 # earlier slots are only visited for outcomes that mature inside this range
            in_range = s >= first_slot
            maturity = (s + 2 + self.horizon_bars) * B + self.delay
            for a in self.assets:
                if in_range:
                    clk.schedule((s + 1) * B + self.delay, "FORECAST", a, key=str(s))
                    clk.schedule((s + 1) * B + DECIDE_OFFSET_MS, "DECISION_CUTOFF", a, key=str(s))
                if maturity < start or maturity > end:
                    continue                                                                    # settled by an earlier range, or by a later one (drain=False)
                if in_range or self._decided(a, s):
                    clk.schedule(maturity, "OUTCOME_MATURITY", a, key=str(s))
        clk.start()
        out = clk.run_accelerated(end, budget_events, should_yield)
        self.now = clk.now
        self.sources.candles.check_generation() if hasattr(self.sources.candles, "check_generation") else None
        with DB.tx(self.rdb):
            self._event("RUN_FINISHED" if out["finished"] else "RUN_PAUSED", dict(slots=[first_slot, last_slot], events=out["events"], chain=clk.chain, stats=self.stats))
        return dict(out, chain=clk.chain, stats=dict(self.stats))

    def _level(self, asset, slot):
        """Evidence level of a decision. The in-memory map is only a cache: after a restart the persisted record is the authority (a resumed run must settle what the interrupted run opened)."""
        v = self.level.get((asset, slot))
        if v is None:
            r = self.rdb.execute("SELECT evidence_level FROM rp_decisions WHERE experiment_id=? AND asset=? AND slot=? LIMIT 1", (self.exp_id, asset, slot)).fetchone()
            v = r[0] if r else None
            if v is not None:
                self.level[(asset, slot)] = v
        return v

    def _any_level3(self):
        return any(l == L3 for l in self.level.values()) or self.rdb.execute("SELECT 1 FROM rp_decisions WHERE experiment_id=? AND evidence_level=? LIMIT 1", (self.exp_id, L3)).fetchone() is not None

    def _decided(self, asset, slot):
        return self.eng.db.execute("SELECT 1 FROM fusion_decisions WHERE asset=? AND slot=? LIMIT 1", (asset, slot)).fetchone() is not None

    def summary(self):
        res = {}
        for p in self.eng.active_portfolios():
            pid = p["portfolio_id"]
            acct = self.kit.PF.replay(self.sim, self.eng.db, pid, p["initial_equity_usd"])
            n = self.eng.db.execute("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=?", (pid,)).fetchone()[0]
            t = self.eng.db.execute("SELECT count(*) FROM fusion_decisions WHERE portfolio_id=? AND action='TRADE'", (pid,)).fetchone()[0]
            rows = self.rdb.execute("SELECT evidence_level,count(*),sum(pnl_conservative),sum(pnl_optimistic),sum(pnl_confirmed) FROM rp_outcomes WHERE experiment_id=? AND portfolio_id=? GROUP BY evidence_level", (self.exp_id, pid)).fetchall()
            res[pid] = dict(decisions=n, trades=t, equity_conservative_usd=round(acct.equity(), 4), realized_conservative_usd=round(acct.realized, 4),
                            by_level={r[0]: dict(settled=r[1], pnl_conservative=r[2], pnl_optimistic=r[3], pnl_confirmed=r[4]) for r in rows})
        return res
