import hashlib
import json
import unittest

from harness import FUSION, LAB, Lab

from economicslab import bias as BIAS
from economicslab import config as CFG
from economicslab import economics_core as EC
from economicslab import errors as ERR
from economicslab import model as M
from economicslab import opportunities as OPP
from economicslab import research as RES


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Identity(unittest.TestCase):
    def test_core_is_byte_identical_in_fusion_and_economics(self):
        self.assertEqual(sha(FUSION / "economics_core.py"), sha(LAB / "economicslab" / "economics_core.py"))

    def test_defaults_reproduce_incumbent_exactly(self):
        base = EC.economics_ev_unit(0.5088, 1, 0.01119, 0.0012816, 0.8, {})
        dflt = EC.economics_ev_unit(0.5088, 1, 0.01119, 0.0012816, 0.8, dict(EC.DEFAULTS))
        self.assertAlmostEqual(base["ev_unit"], dflt["ev_unit"], places=12)

    def test_floors_and_ceiling_cannot_be_weakened(self):
        proto, _ = CFG.load_protocol()
        bad = json.loads(json.dumps(proto))
        bad["evaluation"]["promotion_min_matched"] = 50
        import tempfile, pathlib
        f = pathlib.Path(tempfile.mkdtemp()) / "p.json"
        f.write_text(json.dumps(bad))
        with self.assertRaises(CFG.ProtocolError):
            CFG.load_protocol(f)
        bad = json.loads(json.dumps(proto)); bad["hard_limits"]["max_leverage"] = 25
        f.write_text(json.dumps(bad))
        with self.assertRaises(CFG.ProtocolError):
            CFG.load_protocol(f)


class Scenarios(unittest.TestCase):
    def test_A_audit_rejection_is_reproduced(self):
        ev = EC.economics_ev_unit(0.5088, 1, 0.01119, 0.0012816, 0.8, {})
        self.assertLess(ev["ev_unit"], 0)                       # edge cannot cover costs

    def test_B_ineffective_challenger_is_rejected_before_shadow(self):
        recs = [dict(action="NO_TRADE", no_trade_reason="EDGE_DOES_NOT_COVER_COSTS", p_adjusted=0.5088, sigma_8h=0.01119, cost=0.0012816, edge=0.0176, min_edge=0.02, side=1, move_per_sigma=0.8,
                     p_fused=0.5088, uncertainty=0.0) for _ in range(6)]
        dep = RES.dependency_check(recs, dict(min_edge=[0.02, 0.015], hurdle_usd=[0.5, 0.375]))
        self.assertEqual(dep["verdict"], RES.INEFFECTIVE)

    def test_D_selection_bias_blocks_profitability_claim(self):
        opps = [dict(id=f"w{i}", matured=True, complete=True, pnl_usd=(43.02 / 10 if i < 10 else -0.01), direction_correct=i < 10, asset="BTC") for i in range(12)]
        opps += [dict(id=f"m{i}", matured=True, complete=False, pnl_usd=None, direction_correct=False, asset="BTC") for i in range(6)]
        proto, _ = CFG.load_protocol()
        a = BIAS.assess(opps, proto["bias"])
        self.assertEqual(a["verdict"], "INCONCLUSIVE_DUE_TO_MISSING_EVIDENCE")
        self.assertFalse(a["profitability_claim_allowed"])

    def test_E_scenarios_collapse_to_independent_opportunities(self):
        rows = [dict(opportunity=f"o{i % 7}", complete=(i % 7) < 4) for i in range(2458)]
        acc = OPP.independent_accounting(rows)
        self.assertEqual(acc["independent"], 7)
        self.assertEqual(acc["independent_complete"], 4)

    def test_I_20x_ceiling(self):
        from economicslab import actions as ACT
        self.assertEqual(CFG.MAX_LEVERAGE, 20)


if __name__ == "__main__":
    unittest.main()
