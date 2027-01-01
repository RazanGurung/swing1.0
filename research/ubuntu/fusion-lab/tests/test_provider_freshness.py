"""Provider state freshness, inference idempotency, sequential admission and spool integrity (contract v2), against a PERSISTENT spool shared across simulated process restarts. A reference runner
stands in for the isolated Ollama infrastructure; no model is ever called and nothing touches Ubuntu."""
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import common  # noqa: F401
import contract_runner as CRN
import database as D
import reasoning_contract as RC
import reasoning_models as RM
import reasoning_run as RR
from reasoning_providers import spool as SP
from reasoning_providers.spool import SpoolTransport
from test_reasoning import GOOD, INSTALLED, T0, Clock, answer, cfg, packet

LIM = dict(num_ctx=4096, max_output_tokens=384, timeout_s=120, temperature=0, seed=7)


class Rig:
    """One persistent spool directory. `restart()` builds a brand-new transport and provider over the same directory, as a restarted worker would."""

    def __init__(self, tmp, **runner_kw):
        self.dir = Path(tmp) / "spool"
        self.leases = Path(tmp) / "leases"
        self.runner = CRN.ReferenceRunner(INSTALLED, lambda m, s, p, lim: dict(text=answer()), lease_dir=self.leases, **runner_kw)
        self.clock_ms = [int(time.time() * 1000)]

    def transport(self, runner=None, serve=True):
        t = [0.0]
        r = runner or self.runner

        def sleep(s):
            t[0] += 1.0
            self.clock_ms[0] += 1000
            if serve:
                r.serve_spool(self.dir)
        return SpoolTransport(self.dir, poll_s=1.0, clock=lambda: t[0], sleep=sleep)

    def provider(self, runner=None, serve=True, **kw):
        return RC.ContractProvider(self.transport(runner, serve), **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = D.migrate(D.open_db(Path(self.tmp.name) / "f.db"), 0)
        self.clock = Clock()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def rig(self, **kw):
        return Rig(self.tmp.name, **kw)

    def run_delib(self, prov, pk=None, c=None, sampler=lambda: GOOD):
        c = c or cfg()
        pk = pk or packet()
        did = RR.open_deliberation(self.db, c, pk, self.clock(), prov)
        return did, RR.run(self.db, did, c, prov, sampler, self.clock)


class FreshObservations(Base):
    def test_empty_residency_followed_by_a_loaded_model_is_seen(self):
        rig = self.rig()
        self.assertEqual(rig.provider().resident(), [])
        rig.runner.res.append("qwen3.5:4b")                        # something loads it afterwards
        self.assertEqual(rig.provider().resident(), ["qwen3.5:4b"])
        self.assertEqual(rig.provider().resident(), ["qwen3.5:4b"])

    def test_a_loaded_model_followed_by_a_release_is_seen(self):
        rig = self.rig(resident=["qwen3.5:4b"])
        p = rig.provider()
        self.assertEqual(p.resident(), ["qwen3.5:4b"])
        self.assertTrue(p.release(dict(model="qwen3.5:4b")))
        self.assertEqual(p.resident(), [])

    def test_two_consecutive_observations_never_share_an_id_or_an_answer_file(self):
        rig = self.rig()
        p = rig.provider()
        p.resident(); p.resident(); p.describe("qwen3.5:4b"); p.describe("qwen3.5:4b")
        self.assertEqual(len(list((rig.dir / "requests").glob("*.json"))), 4)
        self.assertEqual(len(list((rig.dir / "responses").glob("*.json"))), 4)

    def test_a_restarted_provider_over_an_existing_spool_cannot_reuse_an_old_answer(self):
        rig = self.rig()
        rig.provider().resident()                                  # an old answer is on disk
        rig.runner.res.append("qwen3.5:2b")
        self.assertEqual(rig.provider().resident(), ["qwen3.5:2b"])          # a fresh process observes again

    def test_an_id_generator_that_repeats_still_cannot_reuse_an_old_answer(self):
        now = [1_000_000]
        rig = self.rig(clock=lambda: now[0])
        fixed = lambda: "fixed-observation-id"                      # the worst case: a restarted worker whose id generator repeats
        self.assertEqual(rig.provider(now_ms=lambda: now[0], token=fixed).resident(), [])
        rig.runner.res.append("qwen3.5:4b")
        now[0] += 120_000                                          # the issue time is part of the request identity, so the repeated token is a different request
        self.assertEqual(rig.provider(now_ms=lambda: now[0], token=fixed).resident(), ["qwen3.5:4b"])

    def test_a_runner_that_replays_an_old_observation_under_a_new_id_is_refused(self):
        t = [1_000_000]
        rig = self.rig(clock=lambda: t[0])
        old = {}

        def replaying(req):
            if "resp" not in old:
                old["resp"] = rig.runner.handle(req)
                return old["resp"]
            return dict(old["resp"], request_id=req["request_id"], request_digest=RC.request_digest(req), observation_id=req["observation"]["id"])
        p = RC.ContractProvider(replaying, now_ms=lambda: t[0])
        p.resident()
        t[0] += 90_000
        with self.assertRaises(RM.InferenceError) as e:
            p.resident()
        self.assertIn("stale observation", e.exception.detail)

    def test_an_observation_with_no_timestamp_or_digest_is_not_evidence(self):
        rig = self.rig()
        for strip in ("observed_ms", "request_digest", "observation_id", "runner_id"):
            p = RC.ContractProvider(lambda req, s=strip: {k: v for k, v in rig.runner.handle(req).items() if k != s})
            with self.assertRaises(RM.InferenceError):
                p.resident()

    def test_an_installed_digest_change_invalidates_the_old_approval(self):
        rig = self.rig()
        prov = rig.provider()
        c = cfg()
        did1 = RR.open_deliberation(self.db, c, packet(), self.clock(), prov)
        rig.runner.installed["qwen3.5:4b"] = "sha-CHANGED"          # after the roster approved sha-a
        st = RR.run(self.db, did1, c, prov, lambda: GOOD, self.clock)
        rows = {r["model_key"]: r["status"] for r in self.db.execute("SELECT model_key,status FROM brain_assessments WHERE deliberation_id=?", (did1,))}
        self.assertNotIn("qwen35_4b@sha-a", rows, "nothing is credited to the version that was approved but is no longer installed")
        self.assertIn("qwen35_4b@sha-CHANGED", rows, "the replacement is a separate identity that earns its own record")
        self.assertNotEqual("qwen35_4b@sha-a", "qwen35_4b@sha-CHANGED")


class Idempotency(Base):
    def test_an_identical_retransmission_recovers_the_recorded_result_without_a_second_inference(self):
        rig = self.rig()
        t = rig.transport()
        req = RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="k" * 12)
        a, b = t(req), t(req)
        self.assertEqual(a, b)
        self.assertEqual(rig.runner.generations, 1)
        again = rig.transport()(req)                                 # a restarted worker retransmits
        self.assertEqual(again, a)
        self.assertEqual(rig.runner.generations, 1)

    def test_the_runner_itself_remembers_a_completed_generation_across_a_new_spool_directory_entry(self):
        rig = self.rig()
        req = RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="k" * 12)
        r1 = rig.runner.handle(req)
        r2 = rig.runner.handle(dict(req, meta=dict(issued_ms=1, expires_ms=2)))     # retransmission with different transport metadata
        self.assertEqual(r1, r2)
        self.assertEqual(rig.runner.generations, 1)

    def test_a_new_deliberation_over_identical_text_is_a_new_inference(self):
        rig = self.rig()
        p = rig.provider()
        m = dict(model="qwen3.5:4b", digest="sha-a")
        base = dict(packet_digest="PD", model_key="x", role="investigator", round=1, prompt_version="v1", attempt=1)
        p.generate(m, "s", "same prompt", 4096, 384, 60, identity=dict(base, deliberation_id="DL-1"))
        p.generate(m, "s", "same prompt", 4096, 384, 60, identity=dict(base, deliberation_id="DL-2"))
        self.assertEqual(rig.runner.generations, 2)
        p.generate(m, "s", "same prompt", 4096, 384, 60, identity=dict(base, deliberation_id="DL-2"))
        self.assertEqual(rig.runner.generations, 2, "the same logical inference is not repeated")

    def test_a_worker_that_dies_mid_deliberation_resumes_without_repeating_any_completed_or_executed_inference(self):
        class Die(BaseException):
            pass
        now = [int(time.time() * 1000)]
        rig = self.rig(clock=lambda: now[0])
        n = [0]

        def dies_after_the_second_inference_ran(req):
            r = rig.runner.handle(req)
            if req["op"] == "generate":
                n[0] += 1
                if n[0] == 2:
                    raise Die()                                   # the runner finished the work; the worker died before recording it, leaving the model loaded and leased
            return r
        c = cfg()
        mk = lambda t=dies_after_the_second_inference_ran: RC.ContractProvider(t, now_ms=lambda: now[0])
        did = RR.open_deliberation(self.db, c, packet(), self.clock(), mk())
        with self.assertRaises(Die):
            RR.run(self.db, did, c, mk(), lambda: GOOD, self.clock)
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=?", (did,)).fetchone()[0], 1)
        # an immediate restart must not unload a model that a live lease still protects (it could be another worker's); it defers instead
        st = RR.run(self.db, did, c, mk(rig.runner.handle), lambda: GOOD, self.clock)
        self.assertIn(st, ("DEFERRED_CRITICAL_WORKLOAD", "DEFERRED_ADMISSION"))
        self.assertEqual(rig.runner.generations, 2)
        now[0] += 400_000                                          # the abandoned lease expires; the leftover model is JEV's own and unprotected, so it is released and work resumes
        st = RR.run(self.db, did, c, mk(rig.runner.handle), lambda: GOOD, self.clock)
        self.assertEqual(st, "COMPLETE")
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=?", (did,)).fetchone()[0], 3)
        self.assertEqual(rig.runner.generations, 3, "the completed assessment was not regenerated and the finished-but-unrecorded one was recovered from the runner's record")
        self.assertEqual(rig.runner.res, [])

    def test_an_interrupted_attempt_keeps_its_logical_identity_and_a_finished_one_advances_it(self):
        rig = self.rig()
        c = cfg()
        did = RR.open_deliberation(self.db, c, packet(), self.clock(), rig.provider())
        usable, _ = RM.roster(c, rig.provider())
        m, pk = usable[0], json.loads(self.db.execute("SELECT packet FROM brain_deliberations WHERE deliberation_id=?", (did,)).fetchone()["packet"])
        a0 = RR._identity(self.db, did, pk, m, "investigator", 1, "INDEPENDENT")
        RR._event(self.db, did, "STARTED", 1, m, "investigator", 1, "STARTED")        # crashed: started, never finished
        self.assertEqual(RR._identity(self.db, did, pk, m, "investigator", 1, "INDEPENDENT"), a0)
        RR._event(self.db, did, "FAILED", 2, m, "investigator", 1, "TIMEOUT")
        self.assertEqual(RR._identity(self.db, did, pk, m, "investigator", 1, "INDEPENDENT")["attempt"], 2)


class Admission(Base):
    def test_a_release_that_fails_blocks_the_next_model(self):
        rig = self.rig(release_fails=True)
        did, st = self.run_delib(rig.provider())
        self.assertEqual(st, "RELEASE_NOT_CONFIRMED")
        self.assertEqual(rig.runner.generations, 1)

    def test_an_external_model_already_resident_defers_inference(self):
        rig = self.rig(external=["someone-elses:70b"])
        did, st = self.run_delib(rig.provider())
        self.assertEqual(st, "DEFERRED_CRITICAL_WORKLOAD")
        self.assertEqual(rig.runner.generations, 0)
        self.assertIn("someone-elses:70b", rig.runner.res, "an unrelated workload is never unloaded")

    def test_an_external_model_that_appears_between_the_residency_check_and_admission_is_caught(self):
        rig = self.rig()

        class Race(CRN.ReferenceRunner):
            def handle(self, req):
                r = super().handle(req)
                if req["op"] == "resident" and "intruder:13b" not in self.res:
                    self.res.append("intruder:13b")
                return r
        race = Race(INSTALLED, lambda m, s, p, lim: dict(text=answer()), lease_dir=rig.leases)
        did, st = self.run_delib(rig.provider(runner=race))
        self.assertEqual(st, "DEFERRED_ADMISSION")
        self.assertEqual(race.generations, 0)
        ev = self.db.execute("SELECT detail FROM brain_inference_events WHERE deliberation_id=? AND kind='DEFERRED'", (did,)).fetchone()
        self.assertEqual(ev["detail"], "EXTERNAL_MODEL_RESIDENT")

    def test_two_concurrent_workers_cannot_both_be_admitted(self):
        rig = self.rig()
        other = CRN.ReferenceRunner(INSTALLED, lambda *a: dict(text=answer()), lease_dir=rig.leases)        # a second worker sharing the same exclusive lease
        a = rig.provider().admit(dict(model="qwen3.5:4b", digest="sha-a"), 3000, 60)
        b = rig.provider(runner=other).admit(dict(model="qwen3.5:2b", digest="sha-c"), 2000, 60)
        c = rig.provider(runner=other).admit(dict(model="qwen3.5:4b", digest="sha-a"), 3000, 60)
        self.assertTrue(a["admitted"])
        self.assertEqual((b["admitted"], b["reason"]), (False, "LEASE_HELD"))
        self.assertEqual((c["admitted"], c["reason"]), (False, "LEASE_HELD"))

    def test_an_abandoned_lease_expires_instead_of_blocking_forever(self):
        now = [10_000]
        rig = self.rig(clock=lambda: now[0])
        p = rig.provider(now_ms=lambda: now[0])
        self.assertTrue(p.admit(dict(model="qwen3.5:4b", digest="sha-a"), 3000, 5)["admitted"])      # the worker then dies
        self.assertFalse(p.admit(dict(model="qwen3.5:2b", digest="sha-c"), 2000, 5)["admitted"])
        now[0] += 6_000
        self.assertTrue(p.admit(dict(model="qwen3.5:2b", digest="sha-c"), 2000, 5)["admitted"])

    def test_memory_that_falls_after_admission_is_caught_by_the_final_check(self):
        mem = [6000.0]
        rig = self.rig(memory_mb=lambda: mem[0], require_lease=True)
        p = rig.provider()
        m = dict(model="qwen3.5:4b", digest="sha-a")
        self.assertTrue(p.admit(m, 3000, 60)["admitted"])
        mem[0] = 500.0                                             # something else grabbed the memory
        with self.assertRaises(RM.InferenceError) as e:
            p.generate(m, "s", "p", 4096, 384, 60)
        self.assertEqual(e.exception.kind, "OUT_OF_MEMORY")
        self.assertEqual(rig.runner.generations, 0, "the model was never loaded")

    def test_generation_without_an_admission_lease_is_refused(self):
        rig = self.rig(require_lease=True)
        with self.assertRaises(RM.InferenceError) as e:
            rig.provider().generate(dict(model="qwen3.5:4b", digest="sha-a"), "s", "p", 4096, 384, 60)
        self.assertEqual(e.exception.kind, "NOT_ADMITTED")

    def test_the_whole_deliberation_is_sequential_with_one_model_resident_at_a_time(self):
        rig = self.rig(require_lease=True)
        seen = []
        orig = rig.runner.backend
        rig.runner.backend = lambda m, s, p, lim: (seen.append(list(rig.runner.res)), orig(m, s, p, lim))[1]
        did, st = self.run_delib(rig.provider())
        self.assertEqual(st, "COMPLETE")
        self.assertTrue(all(len(r) <= 1 for r in seen), seen)
        self.assertEqual(rig.runner.res, [])


class SpoolIntegrity(Base):
    def test_a_corrupt_response_is_quarantined_not_believed_and_the_real_answer_still_arrives(self):
        rig = self.rig()
        req = RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="c" * 12)
        t = rig.transport()
        (rig.dir / "responses" / f"{req['request_id']}.json").write_text("{not json", encoding="utf-8")
        r = t(req)
        self.assertTrue(r["ok"])
        self.assertEqual(t.quarantined, 1)
        self.assertTrue(list((rig.dir / "quarantine").glob("*.corrupt")))

    def test_a_response_written_for_a_different_request_is_quarantined(self):
        rig = self.rig()
        req = RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="d" * 12)
        (rig.dir / "responses").mkdir(parents=True, exist_ok=True)
        (rig.dir / "responses" / f"{req['request_id']}.json").write_text(json.dumps(dict(contract=RC.CONTRACT, request_id="someone-else", ok=True)), encoding="utf-8")
        t = rig.transport()
        self.assertTrue(t(req)["ok"])
        self.assertEqual(t.quarantined, 1)
        self.assertTrue(list((rig.dir / "quarantine").glob("*.mismatched")))

    def test_a_response_whose_provenance_does_not_match_the_request_is_a_provider_error(self):
        rig = self.rig()

        def tamper(req):
            return dict(rig.runner.handle(req), request_digest="0" * 32)
        with self.assertRaises(RM.InferenceError) as e:
            RC.ContractProvider(tamper).resident()
        self.assertEqual(e.exception.kind, "PROVIDER_ERROR")

    def test_an_expired_request_is_not_sent_and_the_runner_refuses_one_that_arrives_late(self):
        rig = self.rig()
        req = RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="e" * 12, meta=dict(issued_ms=1, expires_ms=2))
        t = rig.transport()
        with self.assertRaises(RM.InferenceError) as e:
            t(req)
        self.assertEqual(e.exception.kind, "TIMEOUT")
        self.assertEqual(rig.runner.handle(req)["error"]["kind"], "EXPIRED")
        self.assertEqual(rig.runner.generations, 0)
        late = RC.make_request("describe", dict(model=dict(model="qwen3.5:4b")), observation=dict(id="x" * 12, issued_ms=int(time.time() * 1000) - 600_000, ttl_ms=1000))
        self.assertEqual(rig.runner.handle(late)["error"]["kind"], "EXPIRED")

    def test_temporary_files_are_unique_so_concurrent_writers_do_not_collide(self):
        rig = self.rig()
        t = rig.transport()
        p = rig.dir / "requests" / "x.json"
        t._write(p, {"a": 1}); t._write(p, {"a": 2})
        self.assertEqual(json.loads(p.read_text()), {"a": 2})
        self.assertFalse(list((rig.dir / "requests").glob("*.tmp")))

    def test_retention_removes_old_observations_keeps_recent_and_generation_records_longer(self):
        rig = self.rig()
        p = rig.provider()
        p.resident()
        p.generate(dict(model="qwen3.5:4b", digest="sha-a"), "s", "p", 4096, 384, 60)
        n = len(list((rig.dir / "requests").glob("*.json"))) + len(list((rig.dir / "responses").glob("*.json")))
        self.assertEqual(SP.prune(rig.dir, now_s=time.time() + 60), 0, "nothing is old yet")
        removed = SP.prune(rig.dir, now_s=time.time() + 2 * 3600)
        self.assertEqual(removed, 2, "the observation request and response expired; the generation pair is kept for recovery")
        removed2 = SP.prune(rig.dir, now_s=time.time() + 8 * 86400)
        self.assertEqual(removed2, 2)
        self.assertEqual(n, 4)

    def test_retention_is_capped_by_file_count(self):
        rig = self.rig()
        p = rig.provider()
        for _ in range(6):
            p.resident()
        SP.prune(rig.dir, max_files=4)
        self.assertLessEqual(len(list((rig.dir / "requests").glob("*.json"))) + len(list((rig.dir / "responses").glob("*.json"))), 4)


class FailureIndependence(Base):
    def test_when_the_inference_runtime_is_unavailable_the_deliberation_ends_cleanly_and_fusion_keeps_learning(self):
        def down(req):
            raise ConnectionError("ollama is not running")
        prov = RC.ContractProvider(down)
        did, st = self.run_delib(prov)
        self.assertEqual(st, "NO_MODELS")
        import brain_learning as BL
        import brain_synth as S
        db = S.open_world(Path(self.tmp.name) / "learn.db")
        S.populate_rejections(db, slots=30, seed=3)
        out = BL.run(db, "fusion-primary", S.T0 + 10 ** 10, base_margin_usd=100.0)
        db.close()
        self.assertGreater(out["reflection"]["reflected"], 0, "learning needs no model")

    def test_a_worker_that_keeps_dying_cannot_cause_an_endless_retry_loop(self):
        calls = []

        def crashing(req):
            calls.append(req["op"])
            if req["op"] == "generate":
                raise RuntimeError("worker killed")
            return CRN.ReferenceRunner(INSTALLED, lambda *a: dict(text=answer())).handle(req)
        prov = RC.ContractProvider(crashing)
        c = cfg()
        did = RR.open_deliberation(self.db, c, packet(), self.clock(), prov)
        for _ in range(12):
            RR.run(self.db, did, c, prov, lambda: GOOD, self.clock)
        self.assertLessEqual(RR.used_inferences(self.db, did), c["limits"]["max_total_inferences"])
        self.assertLessEqual(calls.count("generate"), c["limits"]["max_total_inferences"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=? AND status IN ('VALID','VALID_WITH_DOWNGRADES')", (did,)).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
