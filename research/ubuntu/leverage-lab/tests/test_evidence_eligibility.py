"""An example with nothing usable is not evidence; recovered outcomes count once, at the time they became available, and reprocessing never inflates anything."""
import json
import unittest

import common as C
import database as D
import learn as LN
import portfolios as PF
from common import B


def settle(eng, oid, evidence, net, settled_ms, lev=3, margin=500.0):
    """Give an opportunity's (single) scenario a result row, as a late or depth-based settlement would."""
    sid = f"S-{oid}-{lev}-{int(margin)}"
    horizon = eng.db.execute("SELECT horizon_ms FROM leverage_opportunities WHERE opportunity_id=?", (oid,)).fetchone()[0]
    with D.tx(eng.db):
        eng.db.execute("INSERT INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (sid, "SETTLED", evidence, net, net, 0.0, 0.0, 0.0, 100.0, 101.0, horizon - 2 * B, horizon, "horizon", None, None, 0, "[]", settled_ms, 1, None))
        eng.db.execute("UPDATE leverage_settlement_queue SET state='DONE' WHERE scenario_id=?", (sid,))


def unsettled(eng, slot):
    """An opportunity whose only scenario left the queue without a result (it gave up)."""
    oid = C.add_opp(eng, slot, {})
    sid = f"S-{oid}-3-500"
    decided = eng.db.execute("SELECT decided_ms FROM leverage_opportunities WHERE opportunity_id=?", (oid,)).fetchone()[0]
    with D.tx(eng.db):
        eng.db.execute("INSERT INTO leverage_scenario_specs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, oid, 1, "ORIGINAL", 3, 500.0, 1500.0, json.dumps(["FIXED_MARGIN"]), "B", None, 1, None, decided, "{}"))
        eng.db.execute("INSERT INTO leverage_settlement_queue(scenario_id,due_ms,state) VALUES(?,?,'GAVE_UP')", (sid, decided))
    return oid


class Eligibility(C.Base):
    def population(self):
        """46 opportunities: 22 usable, 12 settled only as bounded estimates, 12 that gave up."""
        self.tmp, eng = C.fresh_engine()
        usable = [C.add_opp(eng, 100 + i, {(3, 500.0): (2.0 + i, 0)}) for i in range(22)]
        bounded = [C.add_opp(eng, 200 + i, {(3, 500.0): (1.0, 0)}, evidence="CONSERVATIVE_BOUNDED_ESTIMATE") for i in range(12)]
        gave_up = [unsettled(eng, 300 + i) for i in range(12)]
        PF.build_examples(eng, 10 ** 13)
        return eng, usable, bounded, gave_up

    def test_empty_examples_are_reported_as_empty_and_never_as_usable(self):
        eng, usable, bounded, gave_up = self.population()
        c = PF.census(eng.db)
        self.assertEqual((c["registered"], c["examples_recorded"], c["usable"], c["empty"], c["recovered"]), (46, 46, 22, 24, 0))
        L = LN.Learner(60, 0)
        for e in PF.learning_events(eng.db):
            L.add(LN.ctx_keys(e["key"]["asset"], e["key"]["side"], e["key"]["vol"], e["key"]["regime"]), e["known"], {a: (v[0], v[1]) for a, v in e["cells"].items()}, e["oid"])
        self.assertEqual(L.n_examples, 22)                                              # the learner's own count is usable opportunities only

    def test_an_empty_example_added_directly_to_the_learner_changes_nothing(self):
        L = LN.Learner(60, 0)
        L.add(["*"], 5 * B, {}, "O-empty")
        self.assertEqual((L.n_examples, L.n_empty, L.agg), (0, 1, {}))

    def test_recovered_outcomes_count_once_when_eligible_and_repeat_processing_adds_nothing(self):
        eng, usable, bounded, gave_up = self.population()
        horizon = eng.db.execute("SELECT horizon_ms FROM leverage_opportunities WHERE opportunity_id=?", (gave_up[0],)).fetchone()[0]
        for i, oid in enumerate(gave_up[:5]):
            settle(eng, oid, "CONFIRMED_SIMULATION", 5.0, horizon + 10 * B + i)
        for _ in range(5):                                                              # repeated scheduled runs
            PF.build_examples(eng, 10 ** 13)
        c = PF.census(eng.db)
        self.assertEqual((c["usable"], c["empty"], c["recovered"], c["recovered_supplements"]), (27, 19, 5, 5))
        self.assertEqual(len({e["oid"] for e in PF.learning_events(eng.db)}), 27)
        rec = [e for e in PF.learning_events(eng.db) if e["kind"] == "RECOVERED"]
        self.assertTrue(all(e["known"] > horizon + 9 * B for e in rec))                 # available only from the time it was actually settled

    def test_the_same_outcome_through_a_second_settlement_path_is_not_counted_twice(self):
        eng, usable, bounded, gave_up = self.population()
        base = PF.effective_cells(eng.db, usable[0])
        with D.tx(eng.db):                                                              # a depth-based path settles an equivalent scenario of an already usable opportunity
            sid = "S-depth-dup"
            eng.db.execute("INSERT INTO leverage_scenario_specs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, usable[0], 1, "ORIGINAL", 3, 500.0, 1500.0, json.dumps(["FIXED_MARGIN"]), "B", None, 1, None, 1, "{}"))
            eng.db.execute("INSERT INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, "SETTLED", "CONFIRMED_SIMULATION", 9.0, 9.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1, 2, "h", None, None, 0, "[]", 10 ** 12, 1, None))
        PF.build_examples(eng, 10 ** 13)
        self.assertEqual(PF.census(eng.db)["recovered_supplements"], 0)
        self.assertEqual(PF.effective_cells(eng.db, usable[0]), base)

    def test_a_bounded_estimate_is_never_promoted_to_usable_by_reprocessing(self):
        eng, usable, bounded, gave_up = self.population()
        for _ in range(3):
            PF.build_examples(eng, 10 ** 13)
        self.assertEqual(PF.census(eng.db)["usable"], 22)

    def test_migration_2_is_additive_idempotent_and_append_only(self):
        eng, *_ = self.population()
        tables = {r[0] for r in eng.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("leverage_learning_supplements", tables)
        D.migrate(eng.db, 1)                                                            # applying again changes nothing
        trig = {r[0] for r in eng.db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        self.assertTrue({"leverage_learning_supplements_no_update", "leverage_learning_supplements_no_delete"} <= trig)
        self.assertIn("leverage_learning_examples_no_update", trig)                      # migration 2 did not duplicate or disturb the existing triggers


if __name__ == "__main__":
    unittest.main()
