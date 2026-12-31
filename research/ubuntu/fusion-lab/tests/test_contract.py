"""reasoning-provider-contract-v1: request/response validation, the contract adapter against the existing deliberation runner, the file-spool transport, digest honesty, failure mapping
and the conformance battery. A reference runner stands in for the real infrastructure; no model is ever called."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import common  # noqa: F401
import contract_runner as CRN
import database as D
import reasoning_contract as RC
import reasoning_models as RM
import reasoning_run as RR
from reasoning_providers.spool import SpoolTransport
from test_reasoning import GOOD, INSTALLED, Clock, answer, cfg, packet

LIM = dict(num_ctx=4096, max_output_tokens=384, timeout_s=120, temperature=0, seed=7)


def gen_req(**over):
    body = dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM))
    body.update(over)
    return RC.make_request("generate", body, key="test-key-0001")


class RequestResponse(unittest.TestCase):
    def test_a_valid_request_has_no_problems_and_is_deterministic(self):
        r = gen_req()
        self.assertEqual(RC.validate_request(r), [])
        self.assertEqual(r["request_id"], gen_req()["request_id"])
        self.assertNotEqual(r["request_id"], gen_req(prompt="q")["request_id"])
        self.assertEqual(r["request_id"], RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="test-key-0001", meta=dict(issued_ms=5))["request_id"],
                         "transport metadata is not part of the identity")
        self.assertNotEqual(r["request_id"], gen_req.__wrapped__(key="test-key-0002")["request_id"] if hasattr(gen_req, "__wrapped__") else RC.make_request("generate", dict(model=dict(model="qwen3.5:4b"), system="s", prompt="p", limits=dict(LIM)), key="test-key-0002")["request_id"])

    def test_requests_that_break_the_contract_are_refused(self):
        self.assertTrue(RC.validate_request(dict(gen_req(), contract="other")))
        self.assertTrue(RC.validate_request(gen_req(prompt="")))
        self.assertTrue(RC.validate_request(gen_req(limits=dict(LIM, temperature=0.7))))
        self.assertTrue(RC.validate_request(gen_req(limits=dict(LIM, max_output_tokens=4000))))
        self.assertTrue(RC.validate_request(gen_req(limits=dict(LIM, timeout_s=900))))
        self.assertTrue(RC.validate_request(gen_req(limits={k: v for k, v in LIM.items() if k != "seed"})))
        with self.assertRaises(RC.ContractError):
            RC.make_request("shutdown")

    def ok_resp(self, req, **over):
        r = dict(contract=RC.CONTRACT, request_id=req["request_id"], ok=True, text="{}", truncated=False, input_tokens=3, output_tokens=2, seconds=1.0, peak_mem_mb=10.0, digest="d",
                 request_digest=RC.request_digest(req), runner_id="r")
        r.update(over)
        return r

    def test_responses_must_answer_this_request_and_report_the_weights_used(self):
        req = gen_req()
        self.assertTrue(RC.validate_response(self.ok_resp(req), req)[0])
        self.assertFalse(RC.validate_response(self.ok_resp(req, request_id="other"), req)[0])
        self.assertFalse(RC.validate_response(self.ok_resp(req, digest=None), req)[0])
        self.assertFalse(RC.validate_response(self.ok_resp(req, truncated="no"), req)[0])
        self.assertFalse(RC.validate_response(self.ok_resp(req, output_tokens=-1), req)[0])
        self.assertFalse(RC.validate_response(dict(self.ok_resp(req), contract="v0"), req)[0])
        bad_err = dict(contract=RC.CONTRACT, request_id=req["request_id"], ok=False, error=dict(kind="WHATEVER"))
        self.assertFalse(RC.validate_response(bad_err, req)[0])
        good_err = dict(contract=RC.CONTRACT, request_id=req["request_id"], ok=False, error=dict(kind="TIMEOUT"))
        self.assertTrue(RC.validate_response(good_err, req)[0])


class Adapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = D.migrate(D.open_db(Path(self.tmp.name) / "f.db"), 0)
        self.clock = Clock()
        self.runner = CRN.ReferenceRunner(INSTALLED, lambda m, s, p, lim: dict(text=answer()))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def deliberate(self, runner=None, c=None, transport=None):
        prov = RC.ContractProvider(transport or (runner or self.runner).handle)
        c = c or cfg()
        pk = packet()
        did = RR.open_deliberation(self.db, c, pk, self.clock(), prov)
        return did, RR.run(self.db, did, c, prov, lambda: GOOD, self.clock), prov

    def test_the_existing_deliberation_runs_unchanged_through_the_contract(self):
        did, st, _ = self.deliberate()
        self.assertEqual(st, "COMPLETE")
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=?", (did,)).fetchone()[0], 3)
        gens = [m for m in self.runner.calls if m == "generate"]
        self.assertEqual(len(gens), 3)

    def test_the_identity_digest_comes_from_the_runner_not_from_configuration(self):
        did, st, _ = self.deliberate()
        keys = {r[0] for r in self.db.execute("SELECT model_key FROM brain_assessments WHERE deliberation_id=?", (did,))}
        self.assertEqual(keys, {"qwen35_4b@sha-a", "phi4_mini@sha-b", "qwen35_2b@sha-c"})

    def test_weights_swapped_between_resolution_and_generation_are_refused_not_credited(self):
        class Swapping(CRN.ReferenceRunner):
            """Honest about which weights it used, but lax about the requested digest: the weights change after the identity was resolved."""
            def handle(self, req):
                if req["op"] == "generate":
                    self.installed["qwen3.5:4b"] = "sha-REPLACED"
                    return dict(super().handle(dict(req, model=dict(req["model"], digest=None))), request_digest=RC.request_digest(req))
                return super().handle(req)
        runner = Swapping(INSTALLED, lambda m, s, p, lim: dict(text=answer()))
        did, st, _ = self.deliberate(runner=runner)
        rows = {r["model_key"]: r["status"] for r in self.db.execute("SELECT model_key,status FROM brain_assessments WHERE deliberation_id=?", (did,))}
        self.assertEqual(rows["qwen35_4b@sha-a"], "DIGEST_MISMATCH")                  # recorded as a failure, never as a usable assessment
        self.assertNotIn("qwen35_4b@sha-REPLACED", rows)
        failed = self.db.execute("SELECT status FROM brain_inference_events WHERE deliberation_id=? AND kind='FAILED' AND model_key='qwen35_4b@sha-a'", (did,)).fetchall()
        self.assertTrue(failed and all(r["status"] == "DIGEST_MISMATCH" for r in failed))

    def test_a_replaced_model_between_cycles_is_a_new_identity_with_no_inherited_assessments(self):
        did1, st1, _ = self.deliberate()
        self.runner.installed["qwen3.5:4b"] = "sha-NEW"
        did2, st2, _ = self.deliberate()
        self.assertNotEqual(did1, did2)
        keys2 = {r[0] for r in self.db.execute("SELECT model_key FROM brain_assessments WHERE deliberation_id=?", (did2,))}
        self.assertIn("qwen35_4b@sha-NEW", keys2)
        self.assertNotIn("qwen35_4b@sha-a", keys2)

    def test_a_malformed_or_missing_response_is_a_recorded_failure_never_an_assessment(self):
        for bad in (lambda req: {"nonsense": True}, lambda req: None, lambda req: (_ for _ in ()).throw(RuntimeError("socket closed"))):
            self.tearDown(); self.setUp()
            did, st, _ = self.deliberate(transport=bad)
            self.assertIn(st, ("NO_MODELS", "NO_VALID_ASSESSMENT"))
            self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=?", (did,)).fetchone()[0], 0)

    def test_runner_errors_map_to_the_contract_kinds(self):
        class R(CRN.ReferenceRunner):
            def handle(self, req):
                if req["op"] == "generate":
                    return self._fail(req, "OUT_OF_MEMORY", "killed")
                return super().handle(req)
        did, st, _ = self.deliberate(runner=R(INSTALLED, lambda *a: dict(text="{}")))
        self.assertEqual(st, "NO_VALID_ASSESSMENT")
        kinds = {r[0] for r in self.db.execute("SELECT status FROM brain_inference_events WHERE deliberation_id=? AND kind='FAILED'", (did,))}
        self.assertEqual(kinds, {"OUT_OF_MEMORY"})

    def test_a_missing_model_is_reported_unavailable_not_an_error(self):
        runner = CRN.ReferenceRunner({"qwen3.5:4b": "sha-a"}, lambda *a: dict(text=answer()))
        did, st, _ = self.deliberate(runner=runner)
        self.assertEqual(st, "COMPLETE")
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_assessments WHERE deliberation_id=?", (did,)).fetchone()[0], 1)


class Spool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "spool"
        self.runner = CRN.ReferenceRunner(INSTALLED, lambda m, s, p, lim: dict(text=answer()))

    def tearDown(self):
        self.tmp.cleanup()

    def transport(self, serve=True, ticks=None):
        t = [0.0]

        def clock():
            return t[0]

        def sleep(s):
            t[0] += s if ticks is None else ticks
            if serve:
                self.runner.serve_spool(self.dir)
        return SpoolTransport(self.dir, poll_s=1.0, clock=clock, sleep=sleep)

    def test_a_request_travels_through_files_and_the_answer_comes_back(self):
        prov = RC.ContractProvider(self.transport())
        self.assertEqual(prov.describe("qwen3.5:4b"), dict(available=True, digest="sha-a"))
        self.assertTrue(list((self.dir / "requests").glob("*.json")) and list((self.dir / "responses").glob("*.json")))

    def test_the_whole_deliberation_runs_over_the_spool(self):
        tmp = tempfile.TemporaryDirectory()
        db = D.migrate(D.open_db(Path(tmp.name) / "f.db"), 0)
        prov = RC.ContractProvider(self.transport())
        c, clock = cfg(), Clock()
        did = RR.open_deliberation(db, c, packet(), clock(), prov)
        self.assertEqual(RR.run(db, did, c, prov, lambda: GOOD, clock), "COMPLETE")
        db.close(); tmp.cleanup()

    def test_no_runner_means_a_timeout_failure_not_a_hang(self):
        prov = RC.ContractProvider(self.transport(serve=False))
        with self.assertRaises(RM.InferenceError) as e:
            prov.describe("qwen3.5:4b")
        self.assertEqual(e.exception.kind, "PROVIDER_UNAVAILABLE")

    def test_a_generate_with_no_runner_times_out_after_its_own_deadline_plus_the_wait(self):
        t = self.transport(serve=False)
        with self.assertRaises(RM.InferenceError) as e:
            t(gen_req())
        self.assertEqual(e.exception.kind, "TIMEOUT")

    def test_a_retransmitted_request_is_answered_once(self):
        t = self.transport()
        req = gen_req()
        a, b = t(req), t(req)
        self.assertEqual(a, b)
        self.assertEqual(sum(1 for c in self.runner.calls if c == "generate"), 1)

    def test_the_transport_never_overwrites_an_existing_request(self):
        t = self.transport()
        req = gen_req()
        t(req)
        p = self.dir / "requests" / f"{req['request_id']}.json"
        before = p.read_bytes()
        t(req)
        self.assertEqual(before, p.read_bytes())


class Conformance(unittest.TestCase):
    def test_the_reference_runner_passes_every_check(self):
        r = CRN.ReferenceRunner(INSTALLED, CRN.echo_backend)
        res = RC.conformance(r.handle, "qwen3.5:4b", expect_digest="sha-a")
        self.assertEqual([c["check"] for c in res if not c["passed"]], [], res)
        self.assertEqual(len(res), 12)

    def test_a_lax_but_truthful_runner_is_still_protected_by_the_client_side_digest_check(self):
        class Lax(CRN.ReferenceRunner):
            def handle(self, req):
                if req["op"] == "generate":
                    return dict(super().handle(dict(req, model=dict(req["model"], digest=None))), request_digest=RC.request_digest(req))
                return super().handle(req)
        res = RC.conformance(Lax(INSTALLED, CRN.echo_backend).handle, "qwen3.5:4b")
        self.assertEqual([c["check"] for c in res if not c["passed"]], [])      # the adapter, not the runner, refuses weights the identity was not registered under

    def test_a_runner_that_never_reports_truncation_fails(self):
        class NoTrunc(CRN.ReferenceRunner):
            def handle(self, req):
                r = super().handle(req)
                if r.get("ok") and req["op"] == "generate":
                    r = dict(r, truncated=False)
                return r
        res = RC.conformance(NoTrunc(INSTALLED, CRN.echo_backend).handle, "qwen3.5:4b")
        self.assertIn("truncation_reported", [c["check"] for c in res if not c["passed"]])

    def test_a_runner_that_does_not_unload_fails_release(self):
        class Sticky(CRN.ReferenceRunner):
            def handle(self, req):
                if req["op"] == "release":
                    return dict(self._base(req), released=True)
                return super().handle(req)
        r = Sticky(INSTALLED, CRN.echo_backend)
        res = RC.conformance(r.handle, "qwen3.5:4b")
        # the runner claims released but still lists the model as resident: the check compares against the resident list
        self.assertIn("release_confirmed", [c["check"] for c in res if not c["passed"]])

    def test_an_unreachable_runner_fails_every_check_without_raising(self):
        def dead(req):
            raise ConnectionError("down")
        res = RC.conformance(dead, "qwen3.5:4b")
        self.assertFalse(any(c["passed"] for c in res if c["check"] not in ("empty_prompt_rejected",)))


class Containment(unittest.TestCase):
    LAB = Path(__file__).resolve().parent.parent
    NET = {"socket", "urllib", "http", "requests", "ssl", "asyncio", "subprocess"}

    def imports_and_calls(self, path):
        import ast
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imps, calls = set(), set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imps |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                imps.add((n.module or "").split(".")[0])
            elif isinstance(n, ast.Call):
                f = n.func
                calls.add(f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else "")
        return imps, calls

    def test_the_contract_module_is_pure(self):
        imps, calls = self.imports_and_calls(self.LAB / "reasoning_contract.py")
        self.assertFalse(imps & (self.NET | {"os", "pathlib", "shutil", "tempfile"}), imps)
        self.assertFalse(calls & {"open", "write_text", "write_bytes", "replace", "eval", "exec", "system", "Popen"}, calls)

    def test_the_spool_transport_uses_only_files(self):
        imps, calls = self.imports_and_calls(self.LAB / "reasoning_providers" / "spool.py")
        self.assertFalse(imps & self.NET, imps)
        self.assertFalse(calls & {"eval", "exec", "system", "Popen"}, calls)


if __name__ == "__main__":
    unittest.main()
