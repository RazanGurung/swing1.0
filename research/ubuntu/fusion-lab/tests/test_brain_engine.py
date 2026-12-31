"""The Central Brain's hook into the real engine: off by default, shadow-only when on, never a change to a decision, a position, a result or the ledger."""
import hashlib
import json
import shutil
import sqlite3
import unittest
from pathlib import Path

import analysis as AN
import common as C
import fixtures as F
from common import B, H, SLOT, decision_time, engine, rows

NOW = decision_time()
TARGET = (SLOT + 2) * B
CORE = ("fusion_decisions", "fusion_decision_inputs", "fusion_alternatives", "fusion_engine_usage", "fusion_positions", "fusion_position_results", "fusion_ledger_events", "fusion_equity")


def dump(eng, tables=CORE):
    out = {t: [tuple(r) for r in eng.db.execute(f"SELECT * FROM {t} ORDER BY 1,2")] for t in tables}
    return hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()


class Hook(unittest.TestCase):
    def scenario(self, flag):
        tmp, w = C.make_world(drift=0.0)
        self.addCleanup(shutil.rmtree, tmp, True)
        w.put_forecasts(SLOT, F.strong_probs(True, 0.72))
        w.all_engines(NOW, SLOT)
        e = engine(tmp, NOW)
        e.set_meta("epoch_ms", 0)
        if flag:
            e.set_meta("brain_learning_enabled", True)
        e.observe()
        for t in (TARGET + 600_000, TARGET + 4 * H, TARGET + 8 * H + 900_000, TARGET + 9 * H):
            e = engine(tmp, t)
            e.positions(t)
        last = TARGET + 9 * H
        e = engine(tmp, last)
        out = AN.run(e, last)
        return e, out

    def test_off_by_default_the_brain_writes_nothing(self):
        e, out = self.scenario(False)
        self.assertNotIn("brain", out)
        for t in ("brain_reflections", "brain_specialist_outcomes", "brain_skills", "brain_skill_versions", "brain_skill_events", "brain_skill_applications"):
            self.assertEqual(rows(e, f"SELECT count(*) n FROM {t}")[0]["n"], 0, t)

    def test_switched_on_it_reflects_on_real_settled_positions_and_changes_nothing_else(self):
        off, _ = self.scenario(False)
        on, out = self.scenario(True)
        self.assertIn("brain", out)
        self.assertEqual(dump(off), dump(on), "decisions, positions, results, ledger and equity are identical with the brain on")
        settled = rows(on, "SELECT count(*) n FROM fusion_position_results x JOIN fusion_positions p ON p.position_id=x.position_id WHERE p.portfolio_id='fusion-primary' AND x.status IN ('SETTLED','LIQUIDATED')")[0]["n"]
        refl = rows(on, "SELECT count(*) n FROM brain_reflections")[0]["n"]
        self.assertGreater(settled, 0)
        self.assertEqual(refl, settled)
        self.assertEqual(out["brain"]["reflection"]["reflected"], settled)
        self.assertEqual(out["brain"]["discovery"], "SKIPPED_TOO_FEW_OBSERVATIONS")
        self.assertEqual(rows(on, "SELECT count(*) n FROM brain_reflections r JOIN fusion_decisions d ON d.decision_id=r.decision_id WHERE d.portfolio_id!='fusion-primary'")[0]["n"], 0)

    def test_switched_on_the_real_engine_records_real_evidence_classes_in_the_reflection(self):
        on, _ = self.scenario(True)
        r = rows(on, "SELECT * FROM brain_reflections")[0]
        m = json.loads(r["measures"])
        self.assertIn(r["kind"], ("PROFITABLE_TRADE", "LOSING_TRADE", "BREAKEVEN_TRADE"))
        self.assertIsNotNone(m["return_on_margin"])
        self.assertEqual(len(m["specialists"]["per_member"]), 6)

    def test_the_analysis_run_is_repeatable_with_the_brain_on(self):
        on, _ = self.scenario(True)
        before = rows(on, "SELECT count(*) n FROM brain_reflections")[0]["n"]
        AN.run(on, TARGET + 9 * H + 1000)
        self.assertEqual(rows(on, "SELECT count(*) n FROM brain_reflections")[0]["n"], before)

    def test_annotation_only_happens_for_the_primary_portfolio_and_only_when_on(self):
        src = (Path(__file__).resolve().parent.parent / "engine.py").read_text(encoding="utf-8")
        self.assertIn('self.meta("brain_learning_enabled", False) and rec["portfolio_id"] == self.meta("primary_portfolio_id", "fusion-primary")', src)


if __name__ == "__main__":
    unittest.main()
