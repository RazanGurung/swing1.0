"""The reasoning layer's operation mode is derived from what happened, and model reliability is counted, never estimated."""
import unittest

import common  # noqa: F401
import reasoning_accountability as RA
import reasoning_models as RM
from reasoning_models import InferenceError
from test_reasoning import Base, GOOD, INSTALLED, answer, packet


class Mode(Base):
    def test_three_models_that_all_answer_is_three_model_deliberation(self):
        did, st = self.go(self.provider())
        m = RA.operation_mode(self.db, did)
        self.assertEqual((m["mode"], m["models_valid"]), (RA.THREE, 3))
        self.assertEqual(m["independent_families"], 2)                          # two Qwen models and one Phi: agreement inside a family is one confirmation
        self.assertIn("one confirmation", m["reason"])

    def test_two_and_one_are_reported_as_such(self):
        two = RM.FakeProvider({k: v for k, v in INSTALLED.items() if k != "qwen3.5:2b"}, lambda m, i, p: answer())
        did, _ = self.go(two)
        m = RA.operation_mode(self.db, did)
        self.assertEqual((m["mode"], m["models_valid"]), (RA.TWO, 2))
        one = RM.FakeProvider({"qwen3.5:4b": "sha-a"}, lambda m, i, p: answer())
        did2, _ = self.go(one, pk=packet(facts=[dict(id="e9", source="s", source_ts_ms=1, available_ts_ms=2, evidence_class="KNOWN_BEFORE_DECISION", quality="GOOD", text="other", contradicts=False)]))
        m2 = RA.operation_mode(self.db, did2)
        self.assertEqual((m2["mode"], m2["models_valid"]), (RA.ONE, 1))

    def test_a_model_that_fails_is_not_counted(self):
        def script(model, i, prompt):
            if model == "phi4-mini:3.8b":
                raise InferenceError("TIMEOUT", "no answer in time")
            return answer()
        did, _ = self.go(self.provider(script))
        m = RA.operation_mode(self.db, did)
        self.assertEqual(m["models_valid"], 2)
        self.assertEqual(m["mode"], RA.TWO)
        self.assertGreater(m["models_attempted"], m["models_valid"])

    def test_every_model_failing_is_deterministic_only_not_a_model_mode(self):
        def script(model, i, prompt):
            raise InferenceError("TIMEOUT", "no answer")
        did, _ = self.go(self.provider(script))
        m = RA.operation_mode(self.db, did)
        self.assertEqual(m["mode"], RA.DETERMINISTIC)
        self.assertEqual(m["models_valid"], 0)
        self.assertIn("none produced a valid assessment", m["reason"])

    def test_resource_pressure_is_a_deferral_not_a_result(self):
        did, st = self.go(self.provider(), sampler=lambda: dict(GOOD, free_mem_mb=200))
        self.assertTrue(st.startswith("DEFERRED"))
        m = RA.operation_mode(self.db, did)
        self.assertEqual(m["mode"], RA.DEFERRED_MODE)
        self.assertFalse(m["complete"])

    def test_no_installed_model_is_unavailable(self):
        did, st = self.go(RM.FakeProvider({}, lambda m, i, p: answer()))
        self.assertEqual(RA.operation_mode(self.db, did)["mode"], RA.UNAVAILABLE)

    def test_an_unknown_deliberation_is_deterministic_only(self):
        self.assertEqual(RA.operation_mode(self.db, "DL-none")["mode"], RA.DETERMINISTIC)


class Accountability(Base):
    def test_reliability_is_counted_per_model_identity(self):
        def script(model, i, prompt):
            if model == "phi4-mini:3.8b":
                raise InferenceError("TIMEOUT", "no answer in time")
            return answer()
        self.go(self.provider(script))
        rows = RA.model_accountability(self.db)
        phi = next(r for r in rows.values() if r["model_id"] == "phi4_mini")
        qwen = next(r for r in rows.values() if r["model_id"] == "qwen35_4b")
        self.assertEqual(phi["valid_assessments"], 0)
        self.assertGreaterEqual(phi["failed"].get("TIMEOUT", 0), 1)
        self.assertEqual(qwen["valid_assessments"], 1)
        self.assertEqual(qwen["valid_output_rate"], 1.0)

    def test_usefulness_is_reported_unavailable_not_estimated(self):
        self.go(self.provider())
        for r in RA.model_accountability(self.db).values():
            self.assertIsNone(r["useful_suggestion_rate"])
            self.assertIsNone(r["replicated_suggestion_rate"])
            self.assertIn("downstream outcomes", r["unavailable_reason"])

    def test_a_changed_digest_is_a_different_model_and_inherits_nothing(self):
        self.go(self.provider())
        p2 = RM.FakeProvider(dict(INSTALLED, **{"qwen3.5:4b": "sha-NEW"}), lambda m, i, p: answer())
        self.go(p2, pk=packet(facts=[dict(id="e9", source="s", source_ts_ms=1, available_ts_ms=2, evidence_class="KNOWN_BEFORE_DECISION", quality="GOOD", text="other", contradicts=False)]))
        ids = [r["model_id"] for r in RA.model_accountability(self.db).values()]
        self.assertEqual(ids.count("qwen35_4b"), 2)

    def test_value_by_mode_is_unavailable_without_downstream_outcomes(self):
        did, _ = self.go(self.provider())
        v = RA.value_by_mode(self.db)
        self.assertFalse(v["value_available"])
        self.assertEqual(v["by_mode"][RA.THREE]["deliberations"], 1)
        self.assertIsNone(v["by_mode"][RA.THREE]["accepted_per_deliberation"])
        self.assertFalse(v["automatic_role_reassignment"])
        v2 = RA.value_by_mode(self.db, {did: dict(accepted=2, replicated=1)})
        self.assertTrue(v2["value_available"])
        self.assertEqual(v2["by_mode"][RA.THREE]["accepted_per_deliberation"], 2.0)

    def test_the_module_only_reads(self):
        self.go(self.provider())
        before = self.db.total_changes
        RA.model_accountability(self.db)
        RA.value_by_mode(self.db)
        RA.operation_mode(self.db, "x")
        self.assertEqual(self.db.total_changes, before)


if __name__ == "__main__":
    unittest.main()
