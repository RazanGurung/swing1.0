import json
import common as C
from common import Base


class Smoke(Base):
    def test_one_rejection_is_registered_and_evaluated(self):
        w = self.w
        did = w.fusion_decision("BTC", C.SLOT, p=0.52, reason="EDGE_DOES_NOT_COVER_COSTS")
        w.f.commit() if hasattr(w.f, "commit") else None
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 4.0, 3: 12.0})
        out = self.tick(C.matured(C.SLOT) + 3600_000)
        self.assertEqual(out["status"], "COMPLETED", out)
        eng = self.engine(C.matured(C.SLOT) + 3600_000)
        e, s = self.eval_of(eng, did)
        self.assertEqual(s["status"], "EVALUATED", dict(s))
        self.assertEqual(e["financial_outcome"], "MISSED_PROFIT")
        self.assertEqual(e["alt_outcome"], "MISSED_PROFIT")
        self.assertAlmostEqual(e["alt_net_usd"], 4.0)


if __name__ == "__main__":
    import unittest
    unittest.main()
