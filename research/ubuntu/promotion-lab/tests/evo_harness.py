"""Fixtures for the closed-loop evolution tests: the controller and a REAL Fusion engine (its own migrations, receiver and decision-path code) in a temporary Ubuntu home, plus synthetic recorded decisions,
settled outcomes and judged proposals that reproduce the audited situation. Everything here is synthetic and labelled so; the code under test is the production code."""
import json
import math
import random
import sys
from pathlib import Path

from harness import FUSION, UBUNTU, H, Lab, FD  # noqa: F401

ECON = UBUNTU / "economics-lab"
MIN_EDGE0 = 0.02


class EvoLab(Lab):
    def __init__(self):
        super().__init__(with_candidates=0)
        p = self.ctl.paths
        p.fusion_code, p.economics_code = FUSION, ECON
        self.proto = self.fusion.proto
        self.mps = self.proto["decision"]["move_per_sigma"]
        self.inbox = self.home / "jev-lab" / "research" / "runtime" / "decision-evaluation" / "research-inbox"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.n_dec = 0

    # ---- recorded decisions ------------------------------------------------------------------------------------------------------------------------------------
    def decision(self, i, p_adj, sigma=0.010, cost=0.0017, asset="BTC", regime="UNKNOWN", settled_win=None, evidence="POSITION_SPECIFIC_SIMULATION", pnl=None):
        """One recorded Fusion decision that stopped at the expected-value test, written exactly as Fusion's own pipeline records its stages."""
        edge = abs(p_adj - 0.5)
        ev_unit = 2 * edge * self.mps * sigma - cost
        stages = [dict(n=13, stage="EXPECTED_VALUE", status="OK", summary="x", data=dict(p_adjusted=p_adj, edge_win=2 * edge, sigma_8h=sigma, cost=cost, spread=0.0001, funding_known=True, ev_unit=ev_unit)),
                  dict(n=14, stage="NO_TRADE_ASSESSMENT", status="NO_TRADE", summary="x", data=dict(edge=edge, min_edge=MIN_EDGE0, ev_unit=ev_unit))]
        did = f"D-fusion-primary-{asset}-{200000 + i}"
        reason = "EDGE_DOES_NOT_COVER_COSTS" if ev_unit <= 0 else "EDGE_BELOW_MINIMUM"
        slot = 200000 + i
        with FD.tx(self.fusion.db):
            self.fusion.db.execute("INSERT INTO fusion_decisions(decision_id,portfolio_id,policy_id,asset,slot,target_ms,decided_ms,registered_ms,provenance,action,side,leverage,margin_usd,risk_budget_usd,"
                                   "p_fused,uncertainty,ev_usd,score_usd,regime,regime_fallback,central_p,central_decision,central_leverage,no_trade_reason,stages,body) "
                                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (did, "fusion-primary", "primary@1", asset, slot, slot * 14_400_000, slot * 14_400_000 - 600_000, slot * 14_400_000 - 500_000, "PROSPECTIVE_SHADOW", "NO_TRADE", None, 0,
                                    None, None, p_adj, 0.1, 0.0, None, regime, None, None, None, None, reason, json.dumps(stages), "{}"))
            if settled_win is not None:
                pnl = (12.0 if settled_win else -11.0) if pnl is None else pnl
                self.fusion.db.execute("INSERT INTO fusion_counterfactuals(decision_id,kind,leverage,net_pnl_usd,evidence,at_ms,body) VALUES(?,?,?,?,?,?,?)",
                                       (did, "NO_TRADE_ALT", 1, pnl, evidence, slot * 14_400_000 + 28_800_000, json.dumps(dict(flags=[]))))
        self.n_dec += 1
        return did

    def calibrated_world(self, n, true_slope=3.5, seed=7, settled=True):
        """n decisions whose stated probability is UNDER-confident: the realised win rate is sigmoid(true_slope*logit(p)), so a slope above 1 is the truth. Reproducible."""
        rnd = random.Random(seed)
        ids = []
        for i in range(n):
            p_dir = 0.505 + rnd.random() * 0.095
            win_p = 1 / (1 + math.exp(-true_slope * math.log(p_dir / (1 - p_dir))))
            ids.append(self.decision(i, p_dir, asset="BTC" if i % 2 else "ETH", settled_win=(rnd.random() < win_p) if settled else None))
        return ids

    # ---- judged proposals (what the audit found) ---------------------------------------------------------------------------------------------------------------------
    def rejected_proposals(self, spec=((("min_edge", 0.02, 0.015), 5), (("hurdle_usd", 0.5, 0.375), 4), (("disagreement_penalty", 1.0, 0.75), 3))):
        """12 correction proposals that Fusion judged and rejected as having no behavioural effect: three distinct changes, repeated. Returns the proposal ids."""
        ids, k = [], 0
        for (param, cur, new), count in spec:
            for _ in range(count):
                pid = "C-" + f"{0xabc000 + k * 7919:016x}"
                k += 1
                doc = dict(inbox_version=1, proposal_id=pid, target_engine="fusion", source_engine="REGIME=UNKNOWN", changes={param: [cur, new]}, created_ms=self.clock(), expires_ms=self.clock() + 30 * 86_400_000,
                           diagnosis="EXCESSIVE_RESTRICTION", question_id=f"Q-{k:016x}", independent_opportunities=8, expected_mechanism="x", status="PROPOSED")
                (self.inbox / f"{pid}.json").write_text(json.dumps(doc), encoding="utf-8")
                effect = dict(verdict="INEFFECTIVE", decisions=26, by_classification={"NO_DECISION_EFFECT": 21, "PARTIAL_DECISION_EFFECT": 5}, examples=[dict(asset="BTC", classification="PARTIAL_DECISION_EFFECT",
                              decision_id="D-x", explanation="the change clears the minimum-edge condition, but the expected net return stays non-positive", reason="EDGE_DOES_NOT_COVER_COSTS")], change={param: [cur, new]})
                canon = dict(proposal_id=pid, changes={param: [cur, new]})
                with FD.tx(self.fusion.db):
                    for st, body, why in (("DISCOVERED", dict(canonical=canon), None), ("UNDER_REVIEW", None, None),
                                          ("REJECTED_WITH_REASON", dict(canonical=canon, evidence=dict(effect=effect)), "the change would not alter any of Fusion's 26 recorded decisions")):
                        self.fusion.db.execute("INSERT OR IGNORE INTO fusion_proposal_events(proposal_id,state,at_ms,reason,body,source_ref) VALUES(?,?,?,?,?,?)",
                                               (pid, st, self.clock(), why, json.dumps(body) if body is not None else None, f"{pid}.json"))
                ids.append(pid)
        return ids

    def tick_until_failures(self, n=1):
        out = None
        for _ in range(n):
            out = self.tick()
        return out

    def set_mode(self, mode):
        self.ctl.set_mode(mode, "test", "evolution test")

    def resolutions(self):
        return [dict(r) for r in self.ctl.db.execute("SELECT * FROM ev_resolutions ORDER BY resolution_id")]

    def latest(self):
        out = {}
        for r in self.resolutions():
            out[r["failure_id"]] = r
        return out
