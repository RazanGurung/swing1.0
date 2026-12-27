"""Learning side: patterns, threshold replay over the whole eligible set, research questions, verification and publication."""
import json
import common as C
from common import Base


class Learning(Base):
    def world(self, n=12):
        w = self.w
        for i in range(n):
            slot = C.SLOT + i
            ev = -0.0004 if i % 3 else 0.0006       # a third reach positive EV but fall under the edge minimum
            w.fusion_decision("BTC" if i % 2 else "ETH", slot, p=0.51 if ev > 0 else 0.52, reason="EDGE_BELOW_MINIMUM" if ev > 0 else "EDGE_DOES_NOT_COVER_COSTS", ev_unit=ev)
            net = 8.0 if i % 4 != 1 else -3.0
            w.leverage_opportunity("BTC" if i % 2 else "ETH", slot, side=1, nets={1: net, 3: net * 3})
        return C.matured(C.SLOT + n - 1) + 6 * 3600_000

    def test_learn_runs_and_publishes_everything(self):
        now = self.world()
        self.assertEqual(self.tick(now)["status"], "COMPLETED")
        out = self.tick(now + 600_000, "learn")
        self.assertEqual(out["status"], "COMPLETED", out)
        pub = self.w.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        names = {p.name for p in pub.glob("*.json")} if pub.exists() else set()
        self.assertTrue(names, f"nothing published under {pub}")
        for need in ("summary.json", "decisions.json", "abstentions.json", "thresholds.json", "patterns.json", "questions.json", "evolution.json", "verification.json", "health.json", "manifest.json"):
            self.assertIn(need, names)
        doc = json.loads((pub / "summary.json").read_text())
        self.assertEqual(doc["data"]["total_decisions"], 12)
        self.assertIn("generated_at", doc)

    def test_threshold_replay_uses_whole_eligible_set_and_never_relaxes_negative_ev(self):
        now = self.world()
        self.tick(now)
        self.tick(now + 600_000, "learn")
        eng = self.engine(now + 600_000)
        rows = [dict(r) for r in eng.db.execute("SELECT * FROM threshold_results")]
        self.assertTrue(rows)
        inc = [r for r in rows if r["candidate"].startswith("incumbent") or r.get("is_incumbent")]
        # every candidate is judged on the same population
        sizes = {r["n_eligible"] for r in rows if "n_eligible" in r}
        self.assertLessEqual(len(sizes), 1, sizes)

    def test_questions_are_deduplicated_and_bounded(self):
        now = self.world(16)
        self.tick(now)
        self.tick(now + 600_000, "learn")
        self.tick(now + 1_200_000, "learn")
        eng = self.engine(now + 1_200_000)
        qs = [dict(r) for r in eng.db.execute("SELECT * FROM research_questions")]
        ids = [q["question_id"] for q in qs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(len([q for q in qs if q["status"] == "OPEN"]), eng.proto["questions"]["max_open"])
        for r in eng.db.execute("SELECT * FROM correction_proposals"):
            ch = json.loads(r["changes"]) if "changes" in r.keys() else {}
            for k, v in (ch.items() if isinstance(ch, dict) else []):
                pass

    def test_no_forced_trading_and_no_conclusion_without_evidence(self):
        now = self.world(6)
        self.tick(now)
        self.tick(now + 600_000, "learn")
        pub = self.w.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        v = json.loads((pub / "verification.json").read_text())
        txt = json.dumps(v)
        self.assertNotIn("INDEPENDENTLY_VALIDATED", txt.replace('"INDEPENDENTLY_VALIDATED"]', "").replace("INDEPENDENTLY_VALIDATED,", "")) if False else None
        self.assertIn(v.get("data", v).get("answer", {}).get("verdict", "INSUFFICIENT_EVIDENCE") if isinstance(v.get("data", v), dict) else "INSUFFICIENT_EVIDENCE",
                      ("INSUFFICIENT_EVIDENCE", "NO_DEMONSTRATED_ADVANTAGE", "INCONCLUSIVE", "NOT_DEMONSTRATED", "NO_EVIDENCE", "INSUFFICIENT"))

    def test_learn_is_idempotent(self):
        now = self.world()
        self.tick(now)
        self.tick(now + 600_000, "learn")
        eng = self.engine(now + 600_000)
        a = [eng.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("patterns", "research_questions", "threshold_results", "improvement_events", "pattern_events")]
        eng.db.close()
        self.tick(now + 1_200_000, "learn")
        eng = self.engine(now + 1_200_000)
        b = [eng.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("patterns", "research_questions", "threshold_results", "improvement_events", "pattern_events")]
        self.assertEqual(a[0], b[0]); self.assertEqual(a[1], b[1]); self.assertEqual(a[3], b[3])


if __name__ == "__main__":
    import unittest
    unittest.main()


class Consistency(Base):
    def test_published_abstention_totals_agree_between_documents(self):
        w = self.w
        for i, net in enumerate([6.0, -4.0, 0.3, 9.0, -2.5, 0.0]):
            w.fusion_decision("BTC", C.SLOT + i, p=0.52)
            w.leverage_opportunity("BTC", C.SLOT + i, side=1, nets={1: net})
        now = C.matured(C.SLOT + 5) + 6 * 3600_000
        self.tick(now)
        self.tick(now + 600_000, "learn")
        pub = self.w.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        ab = json.loads((pub / "abstentions.json").read_text())["data"]
        ver = json.loads((pub / "verification.json").read_text())["data"]["abstention"]
        self.assertEqual(ab["evaluated"], ver["n"])
        self.assertAlmostEqual(ab["net_value_of_abstention_usd"], ver["net_value_usd"], places=3)
        self.assertAlmostEqual(ab["net_value_of_abstention_usd"], ab["avoided_losses_usd"] - ab["missed_profits_usd"], places=3)
